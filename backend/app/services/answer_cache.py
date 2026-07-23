"""Deterministic per-(filters, question) answer cache.

If the same question is asked again on the same locked filter scope, we replay
the exact answer stored the first time rather than re-running the LLM pipeline.
This guarantees identical output for repeat asks (and makes them instant).

Note: entries never expire. The answer is pinned to the question+filters, not to
the underlying data, so if the dataset changes the cached answer is intentionally
kept stable. Clear app_answer_cache manually if a fresh answer is desired.
"""

from __future__ import annotations

import hashlib
import json

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models import AnswerCache


def _canonicalize(value):
    """Recursively normalize a filter_spec so equivalent scopes hash the same.

    Dict keys are sorted by json.dumps; here we also sort list values (multi-select
    filters are sets, so ['NBA','NFL'] and ['NFL','NBA'] are the same scope) and
    drop empty/None entries that carry no filtering meaning.
    """
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            cv = _canonicalize(v)
            if cv in (None, {}, []):
                continue
            out[k] = cv
        return out
    if isinstance(value, list):
        return sorted((_canonicalize(v) for v in value), key=lambda x: json.dumps(x, sort_keys=True, default=str))
    return value


def make_key(filter_spec: dict | None, question: str, mode: str = "medium") -> str:
    """Stable key for a (filter scope, question, mode) triple.

    The filter_spec is canonicalized (sorted keys + sorted list values, empties
    dropped) so semantically identical scopes collide, and the question is
    trimmed, lowercased and whitespace-collapsed so trivial typing differences
    map to the same answer. `mode` is part of the key so light/medium/deep answers
    to the same question don't overwrite or replay each other.
    """
    canonical = json.dumps(
        _canonicalize(filter_spec or {}), sort_keys=True, separators=(",", ":"), default=str
    )
    normalized_q = " ".join((question or "").strip().lower().split())
    normalized_mode = (mode or "medium").strip().lower()
    raw = f"{canonical}\x00{normalized_mode}\x00{normalized_q}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def get(db: Session, key: str) -> dict | None:
    """Return the cached answer payload for a key, or None on a miss."""
    row = db.get(AnswerCache, key)
    if row is None:
        return None
    db.execute(
        update(AnswerCache)
        .where(AnswerCache.cache_key == key)
        .values(hit_count=AnswerCache.hit_count + 1)
    )
    db.commit()
    return {
        "content": row.content,
        "generated_sql": row.generated_sql,
        "result_snapshot": row.result_snapshot,
        "chart_spec": row.chart_spec,
        "model_used": row.model_used,
    }


def delete(db: Session, key: str | None) -> None:
    """Drop a cached answer so a disputed answer isn't replayed to anyone.

    Best-effort: a fresh ask of the same question then regenerates a new answer.
    """
    if not key:
        return
    row = db.get(AnswerCache, key)
    if row is not None:
        db.delete(row)
        db.commit()


def put(
    db: Session,
    key: str,
    question: str,
    filter_spec: dict | None,
    payload: dict,
) -> None:
    """Store an answer. No-op if the key already exists (first answer wins)."""
    if db.get(AnswerCache, key) is not None:
        return
    db.add(
        AnswerCache(
            cache_key=key,
            question=question,
            filter_spec=filter_spec or {},
            content=payload.get("content", "") or "",
            generated_sql=payload.get("generated_sql"),
            result_snapshot=payload.get("result_snapshot"),
            chart_spec=payload.get("chart_spec"),
            model_used=payload.get("model_used"),
        )
    )
    db.commit()
