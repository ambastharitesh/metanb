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
) -> list[dict]:
    query_vec = embeddings.embed_query(query)
    candidates = vector_store.search(
        query_vec, filter_spec, top_k or settings.EMBED_TOP_K
    )
    if not candidates:
        return []

    docs = [c.get("snippet", "") for c in candidates]
    ranked = embeddings.rerank(query, docs, top_n or settings.RERANK_TOP_N)

    results: list[dict] = []
    for idx, score in ranked:
        c = candidates[idx]
        item = {k: c.get(k) for k in _META_FIELDS}
        item["rerank_score"] = round(float(score), 4)
        results.append(item)
    return results
