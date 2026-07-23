"""Structured (non-LLM) access to v_metavideos via the read-only analytics engine.

All SQL here is built by us from validated column allowlists and bound parameters,
so it is safe regardless of the SQL guard used on the LLM path.
"""
from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.constants import (
    ALLOWED_COLUMNS,
    CATEGORICAL_COLUMNS,
    LIST_COLUMNS,
    TIME_BUCKETS,
)
from app.core.sql_guard import ALLOWED_RELATION
from app.schemas.query import AggregateRequest, QueryRequest


def _check_column(col: str) -> str:
    if col not in ALLOWED_COLUMNS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown column: {col}")
    return col


def _where_clause(filter_spec: dict, params: dict) -> str:
    spec = filter_spec or {}
    where = []

    date_range = spec.get("date_range") or {}
    if date_range.get("from"):
        where.append("date_added >= :date_from")
        params["date_from"] = date_range["from"]
    if date_range.get("to"):
        where.append("date_added < DATE_ADD(:date_to, INTERVAL 1 DAY)")
        params["date_to"] = date_range["to"]

    for i, (column, values) in enumerate((spec.get("filters") or {}).items()):
        _check_column(column)
        if not values:
            continue
        keys = []
        for j, v in enumerate(values):
            key = f"f_{i}_{j}"
            params[key] = v
            keys.append(f":{key}")
        where.append(f"`{column}` IN ({', '.join(keys)})")

    keyword = (spec.get("keyword") or "").strip()
    if keyword:
        where.append("MATCH(transcription) AGAINST (:kw IN NATURAL LANGUAGE MODE)")
        params["kw"] = keyword

    return " AND ".join(where) if where else "1=1"


# fielding_name is near-unique per row, so it is not a useful filter facet and is
# expensive to GROUP BY; exclude it from facets.
FACET_COLUMNS = [c for c in CATEGORICAL_COLUMNS if c != "fielding_name"]

# Three-tier facet cache (facets change slowly):
#   1. process memory (fastest),
#   2. app_facet_cache DB row (survives restarts -> instant first New-chat dialog),
#   3. cold GROUP BY compute (~15s) only when nothing is cached anywhere.
# A stale snapshot is served immediately while a background refresh runs, so the
# user never waits on a recompute after the first ever build.
import threading
import time as _time

_FACET_CACHE: dict = {"data": None, "ts": 0.0}
_FACET_TTL_SECONDS = 6 * 3600
_FACET_REFRESHING = {"on": False}


def _compute_facets(db: Session, cols: list[str]) -> dict:
    facets: dict = {}
    for col in cols:
        _check_column(col)
        try:
            rows = db.execute(
                text(
                    f"SELECT `{col}` AS value, COUNT(*) AS cnt "
                    f"FROM {ALLOWED_RELATION} "
                    f"WHERE `{col}` IS NOT NULL AND `{col}` <> '' "
                    f"GROUP BY `{col}` ORDER BY cnt DESC LIMIT 200"
                )
            ).all()
            facets[col] = [{"value": r.value, "count": r.cnt} for r in rows]
        except Exception:
            # Skip a column that is too slow (e.g. no index) rather than failing all.
            db.rollback()
            facets[col] = []
    return facets


def _load_persisted() -> tuple[dict, float] | None:
    """Return (facets, updated_at_epoch) from app_facet_cache, or None."""
    from app.core.database import AppSession
    from app.models import FacetCache

    app_db = AppSession()
    try:
        row = app_db.get(FacetCache, 1)
        if row is None or not row.data:
            return None
        ts = row.updated_at.timestamp() if row.updated_at else 0.0
        return row.data, ts
    except Exception:  # noqa: BLE001 - persistence is best-effort
        return None
    finally:
        app_db.close()


def _save_persisted(facets: dict) -> None:
    from datetime import datetime

    from app.core.database import AppSession
    from app.models import FacetCache

    app_db = AppSession()
    try:
        row = app_db.get(FacetCache, 1)
        if row is None:
            app_db.add(FacetCache(id=1, data=facets, updated_at=datetime.utcnow()))
        else:
            row.data = facets
            row.updated_at = datetime.utcnow()
        app_db.commit()
    except Exception:  # noqa: BLE001
        app_db.rollback()
    finally:
        app_db.close()


def _refresh_facets_async() -> None:
    """Recompute the full facet index in the background and persist it."""
    if _FACET_REFRESHING["on"]:
        return
    _FACET_REFRESHING["on"] = True

    def run():
        from app.core.database import AnalyticsSession

        adb = AnalyticsSession()
        try:
            data = _compute_facets(adb, FACET_COLUMNS)
            _FACET_CACHE["data"] = data
            _FACET_CACHE["ts"] = _time.time()
            _save_persisted(data)
        except Exception:  # noqa: BLE001
            pass
        finally:
            adb.close()
            _FACET_REFRESHING["on"] = False

    threading.Thread(target=run, daemon=True).start()


def get_facets(db: Session, columns: list[str] | None = None) -> dict:
    # Ad-hoc column subsets bypass the cache entirely.
    if columns is not None:
        return _compute_facets(db, columns)

    now = _time.time()

    # 1) In-memory: serve immediately; refresh in the background if stale.
    if _FACET_CACHE["data"] is not None:
        if now - _FACET_CACHE["ts"] >= _FACET_TTL_SECONDS:
            _refresh_facets_async()
        return _FACET_CACHE["data"]

    # 2) Persisted snapshot: instant after a restart, even if slightly stale.
    snap = _load_persisted()
    if snap is not None:
        data, updated_ts = snap
        _FACET_CACHE["data"] = data
        _FACET_CACHE["ts"] = updated_ts
        if now - updated_ts >= _FACET_TTL_SECONDS:
            _refresh_facets_async()
        return data

    # 3) Nothing cached anywhere (first ever build): compute synchronously + persist.
    facets = _compute_facets(db, FACET_COLUMNS)
    _FACET_CACHE["data"] = facets
    _FACET_CACHE["ts"] = now
    _save_persisted(facets)
    return facets


def count_videos(db: Session, filter_spec: dict) -> int | None:
    """Total rows matching the filter spec. Returns None if the query fails
    (e.g. a keyword filter before the FULLTEXT index exists)."""
    params: dict = {}
    where = _where_clause(filter_spec, params)
    try:
        return db.execute(
            text(f"SELECT COUNT(*) FROM {ALLOWED_RELATION} WHERE {where}"), params
        ).scalar_one()
    except Exception:
        db.rollback()
        return None


def query_videos(db: Session, req: QueryRequest) -> dict:
    params: dict = {}
    where = _where_clause(req.filter_spec.model_dump(by_alias=True), params)

    order_col = _check_column(req.order_by)
    order_dir = "ASC" if req.order_dir.lower() == "asc" else "DESC"
    limit = max(1, min(req.limit, 200))
    offset = max(0, req.offset)

    cols = ", ".join(f"`{c}`" for c in LIST_COLUMNS)
    total = db.execute(
        text(f"SELECT COUNT(*) FROM {ALLOWED_RELATION} WHERE {where}"), params
    ).scalar_one()

    rows = db.execute(
        text(
            f"SELECT {cols} FROM {ALLOWED_RELATION} WHERE {where} "
            f"ORDER BY `{order_col}` {order_dir} LIMIT :limit OFFSET :offset"
        ),
        {**params, "limit": limit, "offset": offset},
    ).mappings().all()

    return {
        "items": [dict(r) for r in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def aggregate(db: Session, req: AggregateRequest) -> dict:
    if not req.group_by and not req.time_bucket:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Provide group_by or time_bucket.")

    params: dict = {}
    where = _where_clause(req.filter_spec.model_dump(by_alias=True), params)

    select_parts: list[str] = []
    group_parts: list[str] = []
    dimensions: list[str] = []

    if req.time_bucket:
        if req.time_bucket not in TIME_BUCKETS:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid time_bucket.")
        fmt = TIME_BUCKETS[req.time_bucket]
        select_parts.append(f"DATE_FORMAT(date_added, '{fmt}') AS bucket")
        group_parts.append("bucket")
        dimensions.append("bucket")

    for col in req.group_by:
        _check_column(col)
        select_parts.append(f"`{col}` AS `{col}`")
        group_parts.append(f"`{col}`")
        dimensions.append(col)

    select_parts.append("COUNT(*) AS count")
    limit = max(1, min(req.limit, 500))

    sql = (
        f"SELECT {', '.join(select_parts)} FROM {ALLOWED_RELATION} "
        f"WHERE {where} GROUP BY {', '.join(group_parts)} "
        f"ORDER BY count DESC LIMIT :limit"
    )
    rows = db.execute(text(sql), {**params, "limit": limit}).mappings().all()
    data = [dict(r) for r in rows]

    if req.metric == "percent":
        total = sum(r["count"] for r in data) or 1
        for r in data:
            r["percent"] = round(r["count"] * 100.0 / total, 2)

    return {"dimensions": dimensions, "metric": req.metric, "data": data}
