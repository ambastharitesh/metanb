#!/usr/bin/env python3
"""
extract_attributes_batch.py - the same extraction, via the Anthropic Batch API (~50% cost).

Submits pending videos in chunks as message batches, records the batch ids in a
local state file, then polls until each batch ends and persists results into
app_video_extractions (+ app_video_entities). Fully resumable:

- Videos already in app_video_extractions are skipped (use --retry-errors to redo errors).
- Submitted batch ids are saved to state, so a restart re-attaches and keeps polling
  instead of resubmitting (and re-paying).

Run from backend/ with the venv + .env present:
    python -m scripts.extract_attributes_batch --year 2025 --limit 50    # small real test
    python -m scripts.extract_attributes_batch --year 2025               # full backfill
    python -m scripts.extract_attributes_batch --year 2025 --submit-only # just submit, exit
    python -m scripts.extract_attributes_batch --year 2025 --collect-only
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime

from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError

sys.path.insert(0, ".")

from app.config import settings
from app.core.anthropic_client import get_client
from app.core.database import Base, app_engine
from app.models.extraction import VideoEntity, VideoExtraction  # noqa: F401
from app.services import extraction

# Batch API price ($/million tokens) = 50% of standard Haiku 4.5.
B_IN, B_OUT, B_CACHE_R, B_CACHE_W = 0.50, 2.50, 0.05, 0.625

CHUNK = 10000       # videos per batch (well under the 100k / 256MB batch limits)
DB_PAGE = 500
COMMIT_EVERY = 200  # persisted videos per DB transaction while collecting


@event.listens_for(app_engine, "connect")
def _script_session_setup(dbapi_conn, _record):
    with dbapi_conn.cursor() as cur:
        cur.execute("SET SESSION wait_timeout=120")
        cur.execute("SET SESSION innodb_lock_wait_timeout=8")


def _with_db_retry(fn, *, attempts: int = 10):
    delay = 3.0
    for i in range(attempts):
        try:
            return fn()
        except OperationalError as e:
            app_engine.dispose()
            if i == attempts - 1:
                raise
            print(f"  DB retry ({str(e.orig)[:60]}); waiting {delay:.0f}s...", flush=True)
            time.sleep(delay)
            delay = min(delay * 1.6, 30)


def done_video_ids(retry_errors: bool) -> set[int]:
    where = "WHERE status = 'ok'" if retry_errors else ""
    with app_engine.connect() as conn:
        return {r[0] for r in conn.execute(text(f"SELECT video_id FROM app_video_extractions {where}"))}


def fetch_ids(date_from, date_to, limit):
    base = ["transcription IS NOT NULL", "TRIM(transcription) <> ''"]
    params: dict = {}
    if date_from:
        base.append("date_added >= :df"); params["df"] = date_from
    if date_to:
        base.append("date_added < DATE_ADD(:dt, INTERVAL 1 DAY)"); params["dt"] = date_to
    last_id, out = 0, []
    while True:
        where = base + ["video_id > :last_id"]
        sql = (f"SELECT video_id, transcription FROM v_metavideos WHERE {' AND '.join(where)} "
               f"ORDER BY video_id LIMIT {DB_PAGE}")

        def _f(_sql=sql, _last=last_id):
            with app_engine.connect() as conn:
                return [dict(r) for r in conn.execute(text(_sql), dict(params, last_id=_last)).mappings()]

        rows = _with_db_retry(_f)
        if not rows:
            break
        out.extend(rows)
        last_id = rows[-1]["video_id"]
        if limit and len(out) >= limit:
            return out[:limit]
        if len(rows) < DB_PAGE:
            break
    return out


def state_path(scope: str) -> str:
    return os.path.join(".", f".extract_batch_state_{scope}.json")


def load_state(scope: str) -> dict:
    p = state_path(scope)
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f)
    return {"scope": scope, "batches": [], "submitted": []}


def save_state(st: dict):
    p = state_path(st["scope"])
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, p)


def submit_batches(client, st, videos, model):
    submitted = set(st["submitted"])
    todo = [v for v in videos if v["video_id"] not in submitted]
    if not todo:
        return
    print(f"Submitting {len(todo)} videos in chunks of {CHUNK}...")
    for i in range(0, len(todo), CHUNK):
        chunk = todo[i : i + CHUNK]
        requests = [
            {"custom_id": f"v{v['video_id']}",
             "params": extraction.build_params(v["transcription"], model)}
            for v in chunk
        ]
        batch = client.messages.batches.create(requests=requests)
        st["batches"].append({"id": batch.id, "count": len(chunk), "collected": False})
        st["submitted"].extend(v["video_id"] for v in chunk)
        save_state(st)
        print(f"  submitted batch {batch.id} ({len(chunk)} videos)", flush=True)


def collect_batches(client, st, model):
    agg = {"in": 0, "out": 0, "cache_read": 0, "cache_write": 0}
    tot_v = tot_ent = errors = 0

    pending = [b for b in st["batches"] if not b["collected"]]
    while pending:
        for b in pending:
            info = client.messages.batches.retrieve(b["id"])
            status = info.processing_status
            if status != "ended":
                counts = info.request_counts
                print(f"  batch {b['id']}: {status} "
                      f"(done={counts.succeeded + counts.errored}/{b['count']})", flush=True)
                continue

            print(f"  batch {b['id']}: ended — collecting {b['count']} results...", flush=True)
            buf = []

            def _flush(rows):
                nonlocal tot_ent
                if not rows:
                    return

                def _do():
                    nonlocal tot_ent
                    from sqlalchemy.orm import Session
                    with app_engine.begin() as conn:
                        with Session(bind=conn) as s:
                            for vid, data, usage, err in rows:
                                if err:
                                    extraction.record_error(s, vid, model, err)
                                else:
                                    ti = usage["in"] + usage["cache_read"] + usage["cache_write"]
                                    tot_ent += extraction.persist(s, vid, data, model, ti, usage["out"])
                            s.flush()
                _with_db_retry(_do)

            for entry in client.messages.batches.results(b["id"]):
                vid = int(entry.custom_id.lstrip("v"))
                r = entry.result
                if r.type == "succeeded":
                    data, usage = extraction.parse_message(r.message)
                    for k in agg:
                        agg[k] += usage[k]
                    buf.append((vid, data, usage, None))
                    tot_v += 1
                else:
                    # Batch error shape: result.error is an envelope (type="error")
                    # whose .error holds the real {type, message}.
                    env = getattr(r, "error", None)
                    nested = getattr(env, "error", None)
                    etype = getattr(nested, "type", None) or getattr(env, "type", r.type)
                    emsg = getattr(nested, "message", "") or ""
                    buf.append((vid, None, None, f"{etype}: {emsg}".strip()[:2000]))
                    errors += 1
                if len(buf) >= COMMIT_EVERY:
                    _flush(buf); buf = []
            _flush(buf)
            b["collected"] = True
            save_state(st)
            cost = (agg["in"]*B_IN + agg["out"]*B_OUT + agg["cache_read"]*B_CACHE_R
                    + agg["cache_write"]*B_CACHE_W) / 1e6
            print(f"    collected. running: {tot_v} videos, {tot_ent} entities, "
                  f"{errors} errors, ${cost:.2f}", flush=True)

        pending = [b for b in st["batches"] if not b["collected"]]
        if pending:
            time.sleep(args_poll)

    cost = (agg["in"]*B_IN + agg["out"]*B_OUT + agg["cache_read"]*B_CACHE_R
            + agg["cache_write"]*B_CACHE_W) / 1e6
    print("\n=== SUMMARY ===")
    print(f"videos: {tot_v} | entities: {tot_ent} | errors: {errors}")
    print(f"tokens in={agg['in']:,} out={agg['out']:,}")
    print(f"batch spend: ${cost:.2f}")


args_poll = 30


def main():
    global CHUNK, args_poll
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int)
    ap.add_argument("--from", dest="date_from")
    ap.add_argument("--to", dest="date_to")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--chunk", type=int, default=CHUNK)
    ap.add_argument("--poll", type=int, default=30, help="seconds between batch status polls")
    ap.add_argument("--model", default=settings.ANTHROPIC_ROUTER_MODEL)
    ap.add_argument("--retry-errors", action="store_true")
    ap.add_argument("--submit-only", action="store_true")
    ap.add_argument("--collect-only", action="store_true")
    args = ap.parse_args()

    CHUNK = args.chunk
    args_poll = args.poll

    date_from, date_to = args.date_from, args.date_to
    if args.year:
        date_from, date_to = f"{args.year}-01-01", f"{args.year}-12-31"
    scope = f"{date_from}_{date_to}".replace("-", "")

    client = get_client()
    Base.metadata.create_all(app_engine, tables=[VideoExtraction.__table__, VideoEntity.__table__])
    st = load_state(scope)
    print(f"[{datetime.now():%H:%M:%S}] scope={scope} model={args.model} "
          f"existing_batches={len(st['batches'])}")

    if not args.collect_only:
        done = done_video_ids(args.retry_errors)
        videos = fetch_ids(date_from, date_to, args.limit)
        pending = [v for v in videos if v["video_id"] not in done]
        print(f"scope videos: {len(videos)} | already done: {len(videos)-len(pending)} | "
              f"to submit: {len(pending)}")
        submit_batches(client, st, pending, args.model)

    if args.submit_only:
        print("submit-only: exiting. Run again (or --collect-only) to gather results.")
        return

    collect_batches(client, st, args.model)


if __name__ == "__main__":
    main()
