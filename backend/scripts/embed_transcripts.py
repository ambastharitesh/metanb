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
from datetime import datetime

from qdrant_client import models as qm
from sqlalchemy import text

# Allow running as a module from backend/.
sys.path.insert(0, ".")

from app.config import settings
from app.core import embeddings, vector_store
from app.core.constants import CATEGORICAL_COLUMNS
from app.core.database import Base, app_engine
from app.core.vector_store import point_id
from app.models.embed_status import EmbedStatus  # noqa: F401 (registers table)

CHUNK_SIZE = 1800       # chars (~450 tokens)
CHUNK_OVERLAP = 250
EMBED_BATCH = 128       # chunks per Voyage embed call (overridable via --embed-batch)
VIDEO_BATCH = 200       # videos processed before committing progress
MAX_CHUNKS = vector_store.CHUNKS_PER_VIDEO - 1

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


def fetch_videos(date_from: str | None, date_to: str | None, limit: int | None):
    cols = ", ".join(f"`{c}`" for c in PAYLOAD_COLS)
    where = ["transcription IS NOT NULL", "TRIM(transcription) <> ''"]
    params: dict = {}
    if date_from:
        where.append("date_added >= :df")
        params["df"] = date_from
    if date_to:
        where.append("date_added < DATE_ADD(:dt, INTERVAL 1 DAY)")
        params["dt"] = date_to
    sql = (
        f"SELECT video_id, date_added, transcription, {cols} "
        f"FROM v_metavideos WHERE {' AND '.join(where)} ORDER BY video_id"
    )
    if limit:
        sql += f" LIMIT {int(limit)}"
    with app_engine.connect().execution_options(stream_results=True) as conn:
        for row in conn.execute(text(sql), params).mappings():
            yield dict(row)


def mark_done(rows: list[dict]):
    with app_engine.begin() as conn:
        for r in rows:
            conn.execute(
                text(
                    "REPLACE INTO app_embed_status (video_id, model, n_chunks, embedded_at) "
                    "VALUES (:vid, :model, :n, NOW())"
                ),
                {"vid": r["video_id"], "model": settings.VOYAGE_EMBED_MODEL, "n": r["n_chunks"]},
            )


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
