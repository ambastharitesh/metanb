#!/usr/bin/env python3
"""
embed_transcripts.py - chunk + embed transcripts into Qdrant.

Resumable and idempotent: tracks completed videos in app_embed_status and skips them.
Reads from v_metavideos (normalized values match the app's facets/filters).

Run from the backend/ dir with the venv + .env present:
    python -m scripts.embed_transcripts --year 2026
    python -m scripts.embed_transcripts --from 2026-01-01 --to 2026-12-31
    python -m scripts.embed_transcripts --year 2026 --limit 200   # quick test
    python -m scripts.embed_transcripts --recreate ...            # drop+recreate collection
"""
import argparse
import sys
import time
from datetime import datetime

from qdrant_client import models as qm
from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError

# Allow running as a module from backend/.
sys.path.insert(0, ".")

from app.config import settings
from app.core import embeddings, vector_store
from app.core.constants import CATEGORICAL_COLUMNS
from app.core.database import Base, app_engine
from app.core.vector_store import point_id
from app.models.embed_status import EmbedStatus  # noqa: F401 (registers table)


@event.listens_for(app_engine, "connect")
def _script_session_setup(dbapi_conn, _record):
    """Backfill-only session tuning (this process, not the API).

    Short wait_timeout means that if a VPN blip abandons a session mid-write, the
    server reaps it (and releases its row locks) within ~60s, so our retry can
    then succeed instead of deadlocking against our own orphaned transaction.
    A short lock-wait makes contention fail fast so the retry loop cycles quickly."""
    with dbapi_conn.cursor() as cur:
        cur.execute("SET SESSION wait_timeout=60")
        cur.execute("SET SESSION innodb_lock_wait_timeout=8")

CHUNK_SIZE = 1800       # chars (~450 tokens)
CHUNK_OVERLAP = 250
EMBED_BATCH = 128       # chunks per Voyage embed call (overridable via --embed-batch)
VIDEO_BATCH = 100       # videos processed before committing progress
MAX_CHUNKS = vector_store.CHUNKS_PER_VIDEO - 1


def _with_db_retry(fn, *, attempts: int = 10):
    """Run a DB operation, reconnecting on transient drops (2013/2006) and lock
    waits (1205) common over VPN. Disposes stale pooled connections between
    attempts. Total backoff (~180s) outlasts the 60s session reap so an orphaned
    lock from a dropped write clears before we give up."""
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

PAYLOAD_COLS = CATEGORICAL_COLUMNS + ["video_path"]


def chunk_text(t: str) -> list[str]:
    t = (t or "").strip()
    if not t:
        return []
    if len(t) <= CHUNK_SIZE:
        return [t]
    chunks, start = [], 0
    while start < len(t) and len(chunks) < MAX_CHUNKS:
        end = start + CHUNK_SIZE
        chunks.append(t[start:end])
        if end >= len(t):
            break
        start = end - CHUNK_OVERLAP
    return chunks


def done_video_ids() -> set[int]:
    with app_engine.connect() as conn:
        rows = conn.execute(text("SELECT video_id FROM app_embed_status")).all()
    return {r[0] for r in rows}


DB_PAGE = 500  # rows fetched per short-lived query (keyset pagination)


def fetch_videos(date_from: str | None, date_to: str | None, limit: int | None):
    """Yield videos using keyset pagination on video_id.

    Each page is a short, self-contained query on its own connection, so the DB
    connection is never held open across the slow embedding/upsert work (which
    previously caused 'Lost connection to MySQL server' on long runs)."""
    cols = ", ".join(f"`{c}`" for c in PAYLOAD_COLS)
    base_where = ["transcription IS NOT NULL", "TRIM(transcription) <> ''"]
    params: dict = {}
    if date_from:
        base_where.append("date_added >= :df")
        params["df"] = date_from
    if date_to:
        base_where.append("date_added < DATE_ADD(:dt, INTERVAL 1 DAY)")
        params["dt"] = date_to

    last_id = 0
    yielded = 0
    while True:
        where = base_where + ["video_id > :last_id"]
        sql = (
            f"SELECT video_id, date_added, transcription, {cols} "
            f"FROM v_metavideos WHERE {' AND '.join(where)} "
            f"ORDER BY video_id LIMIT {DB_PAGE}"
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


def mark_done(rows: list[dict]):
    # One executemany REPLACE (single round-trip) instead of N per-row statements.
    payload = [
        {"vid": r["video_id"], "model": settings.VOYAGE_EMBED_MODEL, "n": r["n_chunks"]}
        for r in rows
    ]

    def _do():
        with app_engine.begin() as conn:
            conn.execute(
                text(
                    "REPLACE INTO app_embed_status (video_id, model, n_chunks, embedded_at) "
                    "VALUES (:vid, :model, :n, NOW())"
                ),
                payload,
            )

    _with_db_retry(_do)


def process_batch(videos: list[dict]) -> int:
    """Embed + upsert all chunks for a batch of videos. Returns chunk count."""
    chunk_texts: list[str] = []
    chunk_meta: list[dict] = []  # parallel to chunk_texts

    for v in videos:
        chunks = chunk_text(v["transcription"])
        v["n_chunks"] = len(chunks)
        date_added = v["date_added"]
        date_ts = int(date_added.timestamp()) if isinstance(date_added, datetime) else None
        for idx, ch in enumerate(chunks):
            payload = {c: v.get(c) for c in PAYLOAD_COLS}
            payload.update(
                {
                    "video_id": v["video_id"],
                    "chunk_index": idx,
                    "snippet": ch,
                    "date_ts": date_ts,
                    "date_added": str(date_added),
                }
            )
            chunk_texts.append(ch)
            chunk_meta.append(payload)

    if not chunk_texts:
        return 0

    points: list[qm.PointStruct] = []
    for i in range(0, len(chunk_texts), EMBED_BATCH):
        batch = chunk_texts[i : i + EMBED_BATCH]
        vectors = embeddings.embed_documents(batch)
        for j, vec in enumerate(vectors):
            meta = chunk_meta[i + j]
            points.append(
                qm.PointStruct(
                    id=point_id(meta["video_id"], meta["chunk_index"]),
                    vector=vec,
                    payload=meta,
                )
            )
    vector_store.upsert_points(points)
    return len(points)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int)
    ap.add_argument("--from", dest="date_from")
    ap.add_argument("--to", dest="date_to")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--recreate", action="store_true", help="drop + recreate the collection")
    ap.add_argument("--embed-batch", type=int, help="chunks per embed call (default 128)")
    ap.add_argument("--rpm", type=int, help="cap embed requests/min (free tier = 3)")
    args = ap.parse_args()

    global EMBED_BATCH
    if args.embed_batch:
        EMBED_BATCH = args.embed_batch
    if args.rpm:
        embeddings.set_min_interval(60.0 / args.rpm)

    date_from, date_to = args.date_from, args.date_to
    if args.year:
        date_from, date_to = f"{args.year}-01-01", f"{args.year}-12-31"

    if args.recreate:
        from app.core.vector_store import get_client

        client = get_client()
        if client.collection_exists(settings.QDRANT_COLLECTION):
            client.delete_collection(settings.QDRANT_COLLECTION)
            print(f"Dropped collection {settings.QDRANT_COLLECTION}")
    vector_store.ensure_collection()
    print(f"Collection ready: {settings.QDRANT_COLLECTION} (dim={settings.EMBED_DIM})")

    Base.metadata.create_all(app_engine, tables=[EmbedStatus.__table__])

    done = done_video_ids()
    print(f"Already embedded: {len(done)} videos")
    print(f"Scope: {date_from or 'ALL'} .. {date_to or 'ALL'}")

    buffer: list[dict] = []
    total_videos = total_chunks = skipped = 0

    def flush():
        nonlocal total_videos, total_chunks
        if not buffer:
            return
        n = process_batch(buffer)
        mark_done(buffer)
        total_videos += len(buffer)
        total_chunks += n
        print(f"  embedded {total_videos} videos / {total_chunks} chunks", flush=True)
        buffer.clear()

    for v in fetch_videos(date_from, date_to, args.limit):
        if v["video_id"] in done:
            skipped += 1
            continue
        buffer.append(v)
        if len(buffer) >= VIDEO_BATCH:
            flush()
    flush()

    print(f"\nDONE. embedded {total_videos} videos, {total_chunks} chunks, skipped {skipped}.")


if __name__ == "__main__":
    main()
