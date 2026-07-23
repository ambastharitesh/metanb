"""Qualitative retrieval over transcript chunks.

embed query -> Qdrant filtered vector search (over-fetch) -> Voyage rerank ->
top chunks with metadata, for the chat engine to synthesize a cited answer.
"""
from __future__ import annotations

from app.config import settings
from app.core import embeddings, vector_store

# Fields surfaced to the model + the UI for each retrieved chunk.
_META_FIELDS = [
    "video_id",
    "snippet",
    "client_name",
    "project_name",
    "category",
    "retailer",
    "country",
    "fielding_type",
    "date_added",
    "video_path",
]


def search_transcripts(
    filter_spec: dict | None,
    query: str,
    top_k: int | None = None,
    top_n: int | None = None,
    per_video_cap: int | None = None,
) -> list[dict]:
    query_vec = embeddings.embed_query(query)
    candidates = vector_store.search(
        query_vec, filter_spec, top_k or settings.EMBED_TOP_K
    )
    if not candidates:
        return []

    final_n = top_n or settings.RERANK_TOP_N
    docs = [c.get("snippet", "") for c in candidates]
    # With a per-video cap we rerank the whole candidate set and then trim, so the
    # kept excerpts still span up to `final_n` chunks after capping any one video.
    rerank_n = min(len(docs), len(docs) if per_video_cap else final_n)
    ranked = embeddings.rerank(query, docs, rerank_n)

    results: list[dict] = []
    per_video: dict = {}
    for idx, score in ranked:
        c = candidates[idx]
        vid = c.get("video_id")
        if per_video_cap and per_video.get(vid, 0) >= per_video_cap:
            continue
        per_video[vid] = per_video.get(vid, 0) + 1
        item = {k: c.get(k) for k in _META_FIELDS}
        item["rerank_score"] = round(float(score), 4)
        results.append(item)
        if len(results) >= final_n:
            break
    return results
