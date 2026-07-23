#!/usr/bin/env python3
"""
extract_attributes.py - single-pass LLM extraction of shopper-research attributes.

Reads transcripts from v_metavideos, runs a cheap Haiku extraction per video, and
writes results to app_video_extractions (+ app_video_entities). Resumable and
idempotent: any video already present is skipped (use --retry-errors to redo the
ones that previously failed).

Run from backend/ with the venv + .env present:
    python -m scripts.extract_attributes --year 2025 --limit 15 --dry-run   # validate, no writes
    python -m scripts.extract_attributes --year 2025 --limit 200            # small real run
    python -m scripts.extract_attributes --year 2025                        # full backfill
    python -m scripts.extract_attributes --year 2025 --workers 12
"""
import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError

sys.path.insert(0, ".")

from app.config import settings
from app.core.anthropic_client import get_client
from app.core.database import Base, app_engine
from app.models.extraction import VideoEntity, VideoExtraction  # noqa: F401 (register tables)
from app.services import extraction

# Haiku 4.5 list price ($/million tokens). Batch API is ~50% of this.
PRICE_IN_PER_M = 1.0
PRICE_OUT_PER_M = 5.0
PRICE_CACHE_READ_PER_M = 0.10   # cached input (90% off)
PRICE_CACHE_WRITE_PER_M = 1.25  # 5-min cache write (25% premium)


def usage_cost(u: dict) -> float:
    return (
        u["in"] / 1e6 * PRICE_IN_PER_M
        + u["out"] / 1e6 * PRICE_OUT_PER_M
        + u["cache_read"] / 1e6 * PRICE_CACHE_READ_PER_M
        + u["cache_write"] / 1e6 * PRICE_CACHE_WRITE_PER_M
    )

VIDEO_BATCH = 100  # videos per progress commit
DB_PAGE = 500      # rows per keyset page


@event.listens_for(app_engine, "connect")
def _script_session_setup(dbapi_conn, _record):
    with dbapi_conn.cursor() as cur:
        cur.execute("SET SESSION wait_timeout=60")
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
        rows = conn.execute(text(f"SELECT video_id FROM app_video_extractions {where}")).all()
    return {r[0] for r in rows}


def fetch_videos(date_from, date_to, limit):
    base_where = ["transcription IS NOT NULL", "TRIM(transcription) <> ''"]
    params: dict = {}
    if date_from:
        base_where.append("date_added >= :df")
        params["df"] = date_from
    if date_to:
        base_where.append("date_added < DATE_ADD(:dt, INTERVAL 1 DAY)")
        params["dt"] = date_to

    last_id, yielded = 0, 0
    while True:
        where = base_where + ["video_id > :last_id"]
        sql = (
            f"SELECT video_id, transcription FROM v_metavideos "
            f"WHERE {' AND '.join(where)} ORDER BY video_id LIMIT {DB_PAGE}"
        )

        def _fetch(_sql=sql, _last=last_id):
            with app_engine.connect() as conn:
                return [dict(r) for r in conn.execute(text(_sql), dict(params, last_id=_last)).mappings()]

        rows = _with_db_retry(_fetch)
        if not rows:
            return
        for row in rows:
            yield row
            yielded += 1
            if limit and yielded >= limit:
                return
        last_id = rows[-1]["video_id"]
        if len(rows) < DB_PAGE:
            return


def extract_with_retry(client, transcript, model, attempts=5):
    """Call the LLM with backoff on rate limits / transient API errors."""
    import anthropic

    delay = 2.0
    for i in range(attempts):
        try:
            return extraction.extract_one(client, transcript, model)
        except (anthropic.RateLimitError, anthropic.APIStatusError, anthropic.APITimeoutError,
                anthropic.APIConnectionError) as e:
            if i == attempts - 1:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 30)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int)
    ap.add_argument("--from", dest="date_from")
    ap.add_argument("--to", dest="date_to")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--workers", type=int, default=8, help="concurrent LLM calls")
    ap.add_argument("--dry-run", action="store_true", help="extract + print, no DB writes")
    ap.add_argument("--retry-errors", action="store_true", help="redo videos that errored")
    ap.add_argument("--model", default=settings.ANTHROPIC_ROUTER_MODEL)
    args = ap.parse_args()

    date_from, date_to = args.date_from, args.date_to
    if args.year:
        date_from, date_to = f"{args.year}-01-01", f"{args.year}-12-31"

    client = get_client()

    if not args.dry_run:
        Base.metadata.create_all(
            app_engine, tables=[VideoExtraction.__table__, VideoEntity.__table__]
        )

    done = set() if args.dry_run else done_video_ids(args.retry_errors)
    print(f"Model: {args.model} | version: {extraction.EXTRACT_VERSION}")
    print(f"Scope: {date_from or 'ALL'} .. {date_to or 'ALL'} | workers: {args.workers}")
    print(f"Already extracted: {len(done)} videos"
          + (" (will redo errors)" if args.retry_errors else ""))
    if args.dry_run:
        print("*** DRY RUN — no database writes ***")

    tot_v = tot_ent = errors = skipped = 0
    agg = {"in": 0, "out": 0, "cache_read": 0, "cache_write": 0}
    started = time.time()

    def handle_batch(videos):
        nonlocal tot_v, tot_ent, errors
        results = {}
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {
                ex.submit(extract_with_retry, client, v["transcription"], args.model): v
                for v in videos
            }
            for fut in futs:
                vid = futs[fut]["video_id"]
                try:
                    data, usage = fut.result()
                    results[vid] = (data, usage, None)
                except Exception as e:  # noqa: BLE001
                    results[vid] = (None, None, str(e))

        ent_count = 0

        def _persist():
            nonlocal ent_count
            ent_count = 0
            with app_engine.begin() as conn:
                from sqlalchemy.orm import Session

                with Session(bind=conn) as s:
                    for vid, (data, usage, err) in results.items():
                        if err:
                            extraction.record_error(s, vid, args.model, err)
                        else:
                            ti = usage["in"] + usage["cache_read"] + usage["cache_write"]
                            ent_count += extraction.persist(s, vid, data, args.model, ti, usage["out"])
                    s.flush()

        if not args.dry_run:
            _with_db_retry(_persist)

        for vid, (data, usage, err) in results.items():
            if err:
                errors += 1
                print(f"  ! {vid} error: {err[:80]}")
            else:
                for k in agg:
                    agg[k] += usage[k]
        tot_v += sum(1 for _, (_, _, e) in results.items() if not e)
        tot_ent += ent_count

        if args.dry_run:
            _print_samples(results)

        elapsed = time.time() - started
        rate = tot_v / elapsed * 60 if elapsed else 0
        print(
            f"  done {tot_v} videos | {tot_ent} entities | errors {errors} | "
            f"in={agg['in']:,} out={agg['out']:,} cache_r={agg['cache_read']:,} "
            f"cache_w={agg['cache_write']:,} | ${usage_cost(agg):.2f} | {rate:.0f}/min",
            flush=True,
        )

    buffer = []
    for v in fetch_videos(date_from, date_to, args.limit):
        if v["video_id"] in done:
            skipped += 1
            continue
        buffer.append(v)
        if len(buffer) >= VIDEO_BATCH:
            handle_batch(buffer)
            buffer = []
    if buffer:
        handle_batch(buffer)

    total_cost = usage_cost(agg)
    print("\n=== SUMMARY ===")
    print(f"videos extracted: {tot_v} | entities: {tot_ent} | errors: {errors} | skipped: {skipped}")
    print(f"tokens: in={agg['in']:,} out={agg['out']:,} "
          f"cache_read={agg['cache_read']:,} cache_write={agg['cache_write']:,}")
    print(f"spend (standard, this run): ${total_cost:.2f}")
    if tot_v:
        per = total_cost / tot_v
        print(f"per-video: ${per:.5f}")
        print(f"projected for 93,747 videos: ${per*93747:.0f} standard "
              f"(~${per*93747/2:.0f} on the batch API)")


def _print_samples(results, n=5):
    shown = 0
    for vid, (data, usage, err) in results.items():
        if err or data is None:
            continue
        print("\n" + "=" * 80)
        print(f"VIDEO #{vid}  ({usage})")
        print(json.dumps(data, ensure_ascii=False, indent=2)[:2200])
        shown += 1
        if shown >= n:
            break


if __name__ == "__main__":
    main()
