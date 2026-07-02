"""Qdrant Cloud vector store for transcript chunks.

Each point = one transcript chunk:
  id      -> video_id * 1000 + chunk_index
  vector  -> voyage-3-large embedding (EMBED_DIM)
  payload -> { video_id, chunk_index, snippet, date_ts (epoch s),
              date_added (iso), + categorical filter columns }

build_qdrant_filter mirrors the locked-filter scoping in sql_guard.build_scope_cte
so qualitative search only ever sees the chat's scope.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from functools import lru_cache

from qdrant_client import QdrantClient
from qdrant_client import models as qm

from app.config import settings
from app.core.constants import CATEGORICAL_COLUMNS

CHUNKS_PER_VIDEO = 1000  # id-space reserved per video


@lru_cache
def get_client() -> QdrantClient:
    if not settings.QDRANT_URL or not settings.QDRANT_API_KEY:
        raise RuntimeError("QDRANT_URL / QDRANT_API_KEY are not configured.")
    return QdrantClient(
        url=settings.QDRANT_URL, api_key=settings.QDRANT_API_KEY, timeout=30
    )


def point_id(video_id: int, chunk_index: int) -> int:
    return video_id * CHUNKS_PER_VIDEO + chunk_index


def ensure_collection() -> None:
    client = get_client()
    if client.collection_exists(settings.QDRANT_COLLECTION):
        return
    client.create_collection(
        collection_name=settings.QDRANT_COLLECTION,
        vectors_config=qm.VectorParams(
            size=settings.EMBED_DIM, distance=qm.Distance.COSINE
        ),
    )
    # Payload indexes that speed up filtering.
    for col in CATEGORICAL_COLUMNS:
        client.create_payload_index(
            settings.QDRANT_COLLECTION, field_name=col, field_schema=qm.PayloadSchemaType.KEYWORD
        )
    client.create_payload_index(
        settings.QDRANT_COLLECTION, field_name="date_ts", field_schema=qm.PayloadSchemaType.INTEGER
    )
    client.create_payload_index(
        settings.QDRANT_COLLECTION, field_name="video_id", field_schema=qm.PayloadSchemaType.INTEGER
    )


def upsert_points(points: list[qm.PointStruct]) -> None:
    client = get_client()
    client.upsert(collection_name=settings.QDRANT_COLLECTION, points=points, wait=True)


def _epoch(date_str: str) -> int:
    return int(datetime.strptime(date_str, "%Y-%m-%d").timestamp())


def build_qdrant_filter(filter_spec: dict | None) -> qm.Filter | None:
    """Translate the chat's locked filter_spec into a Qdrant filter."""
    spec = filter_spec or {}
    must: list[qm.FieldCondition] = []

    date_range = spec.get("date_range") or {}
    rng = {}
    if date_range.get("from"):
        rng["gte"] = _epoch(date_range["from"])
    if date_range.get("to"):
        # inclusive end-of-day: < next day
        rng["lt"] = int(
            (datetime.strptime(date_range["to"], "%Y-%m-%d") + timedelta(days=1)).timestamp()
        )
    if rng:
        must.append(qm.FieldCondition(key="date_ts", range=qm.Range(**rng)))

    for column, values in (spec.get("filters") or {}).items():
        if column not in CATEGORICAL_COLUMNS:
            continue
        if not values:
            continue
        must.append(qm.FieldCondition(key=column, match=qm.MatchAny(any=list(values))))

    return qm.Filter(must=must) if must else None


def search(query_vector: list[float], filter_spec: dict | None, limit: int) -> list[dict]:
    client = get_client()
    hits = client.query_points(
        collection_name=settings.QDRANT_COLLECTION,
        query=query_vector,
        query_filter=build_qdrant_filter(filter_spec),
        limit=limit,
        with_payload=True,
    ).points
    return [{"score": h.score, **(h.payload or {})} for h in hits]
