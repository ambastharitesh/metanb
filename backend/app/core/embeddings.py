"""Voyage AI client for embeddings + reranking.

Anthropic has no embeddings API; Voyage is its recommended partner. We use
voyage-3-large for document/query embeddings and rerank-2.5 to reorder candidates.
"""
from __future__ import annotations

import time
from functools import lru_cache

import voyageai
from voyageai import error as voyage_error

from app.config import settings

# Optional client-side pacing (helps stay under low free-tier rate limits).
# Set to >0 to enforce a minimum gap between embed requests.
_MIN_INTERVAL = 0.0
_last_call = 0.0


def set_min_interval(seconds: float) -> None:
    global _MIN_INTERVAL
    _MIN_INTERVAL = max(0.0, seconds)


@lru_cache
def get_client() -> voyageai.Client:
    if not settings.VOYAGE_API_KEY:
        raise RuntimeError("VOYAGE_API_KEY is not configured.")
    return voyageai.Client(api_key=settings.VOYAGE_API_KEY)


def embed_documents(texts: list[str], *, max_retries: int = 6) -> list[list[float]]:
    """Embed a batch of document chunks (input_type='document')."""
    return _embed(texts, "document", max_retries)


def embed_query(text: str) -> list[float]:
    """Embed a single search query (input_type='query')."""
    return _embed([text], "query", 4)[0]


def _pace() -> None:
    global _last_call
    if _MIN_INTERVAL:
        wait = _MIN_INTERVAL - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
    _last_call = time.time()


def _embed(texts: list[str], input_type: str, max_retries: int) -> list[list[float]]:
    client = get_client()
    delay = 2.0
    for attempt in range(max_retries):
        try:
            _pace()
            resp = client.embed(
                texts,
                model=settings.VOYAGE_EMBED_MODEL,
                input_type=input_type,
                output_dimension=settings.EMBED_DIM,
            )
            return resp.embeddings
        except voyage_error.RateLimitError:
            if attempt == max_retries - 1:
                raise
            time.sleep(max(delay, 20.0))  # rate limits are per-minute; wait it out
            delay *= 2
        except Exception:
            if attempt == max_retries - 1:
                raise
            time.sleep(delay)
            delay *= 2
    return []


def rerank(query: str, documents: list[str], top_n: int) -> list[tuple[int, float]]:
    """Rerank documents against the query. Returns (original_index, score) pairs,
    highest score first."""
    if not documents:
        return []
    client = get_client()
    resp = client.rerank(
        query, documents, model=settings.VOYAGE_RERANK_MODEL, top_k=top_n
    )
    return [(r.index, r.relevance_score) for r in resp.results]
