"""Guard for LLM-generated SQL.

Defense in depth:
1. The analytics MySQL user can only SELECT from v_metavideos (enforced by GRANTs).
2. This guard statically validates the SQL: single statement, SELECT/WITH only,
   no DML/DDL keywords, references only the allowed view.
3. Locked chat filters are always applied by wrapping the generated query against a
   pre-filtered subquery, so a chat can never read outside its scope.
4. A hard LIMIT and a session MAX_EXECUTION_TIME cap result size and runtime.
"""
from __future__ import annotations

import re

import sqlparse

ALLOWED_RELATION = "v_metavideos"
FILTERED_CTE = "scoped_videos"

# Structured-attribute views (2025 extraction). These are curated, PII-free views
# the analytics user may read; queries against them are auto-scoped to the chat's
# filtered videos via the scoped CTEs below (join on video_id).
ENTITIES_RELATION = "v_video_entities"
EXTRACTIONS_RELATION = "v_video_extractions"
SCOPED_ENTITIES = "scoped_entities"
SCOPED_EXTRACTIONS = "scoped_extractions"

_ALLOWED_RELATIONS = {
    ALLOWED_RELATION,
    FILTERED_CTE,
    ENTITIES_RELATION,
    EXTRACTIONS_RELATION,
    SCOPED_ENTITIES,
    SCOPED_EXTRACTIONS,
}

_FORBIDDEN = re.compile(
    r"\b("
    r"insert|update|delete|drop|alter|create|truncate|replace|grant|revoke|"
    r"merge|call|exec|execute|set|use|load|outfile|dumpfile|into\s+outfile|"
    r"lock|unlock|rename|prepare|deallocate|handler"
    r")\b",
    re.IGNORECASE,
)

# Identifiers that look like table references but are not the allowed view/CTE.
_FROM_JOIN = re.compile(r"\b(?:from|join)\s+`?([A-Za-z_][\w$]*)`?", re.IGNORECASE)


class SQLGuardError(ValueError):
    """Raised when generated SQL fails validation."""


def _strip_comments(sql: str) -> str:
    return sqlparse.format(sql, strip_comments=True).strip()


def validate(sql: str) -> str:
    """Validate generated SQL, returning the cleaned single statement.

    Raises SQLGuardError on any violation.
    """
    cleaned = _strip_comments(sql).rstrip(";").strip()
    if not cleaned:
        raise SQLGuardError("Empty query.")

    statements = [s for s in sqlparse.parse(cleaned) if str(s).strip()]
    if len(statements) != 1:
        raise SQLGuardError("Only a single statement is allowed.")

    first = statements[0].token_first(skip_cm=True)
    if first is None or first.normalized.upper() not in ("SELECT", "WITH"):
        raise SQLGuardError("Only SELECT/WITH queries are allowed.")

    if _FORBIDDEN.search(cleaned):
        raise SQLGuardError("Query contains a forbidden keyword.")

    if ";" in cleaned:
        raise SQLGuardError("Multiple statements are not allowed.")

    # Every relation referenced must be an allowed view or an injected scoped CTE.
    for match in _FROM_JOIN.finditer(cleaned):
        rel = match.group(1).lower()
        if rel not in _ALLOWED_RELATIONS:
            allowed = f"{ALLOWED_RELATION}, {ENTITIES_RELATION}, {EXTRACTIONS_RELATION}"
            raise SQLGuardError(
                f"Query may only reference {allowed}; got '{rel}'."
            )

    return cleaned


def _quote(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("\\", "\\\\").replace("'", "''") + "'"


def build_scope_cte(
    filter_spec: dict | None,
    *,
    entities: bool = False,
    extractions: bool = False,
) -> str:
    """Build the WITH clause that pre-filters v_metavideos by the chat's locked
    filters. Optionally add scoped_entities / scoped_extractions CTEs (joined to
    the filtered videos on video_id) so attribute queries stay inside scope."""
    where: list[str] = []
    spec = filter_spec or {}

    date_range = spec.get("date_range") or {}
    if date_range.get("from"):
        where.append(f"date_added >= {_quote(date_range['from'])}")
    if date_range.get("to"):
        where.append(f"date_added < DATE_ADD({_quote(date_range['to'])}, INTERVAL 1 DAY)")

    for column, values in (spec.get("filters") or {}).items():
        if not re.fullmatch(r"[A-Za-z_][\w]*", column):
            raise SQLGuardError(f"Invalid filter column: {column}")
        if not isinstance(values, list) or not values:
            continue
        rendered = ", ".join(_quote(v) for v in values)
        where.append(f"`{column}` IN ({rendered})")

    keyword = (spec.get("keyword") or "").strip()
    if keyword:
        where.append(f"MATCH(transcription) AGAINST ({_quote(keyword)} IN NATURAL LANGUAGE MODE)")

    clause = " AND ".join(where) if where else "1=1"
    ctes = [f"{FILTERED_CTE} AS (SELECT * FROM {ALLOWED_RELATION} WHERE {clause})"]
    if entities or extractions:
        # A lightweight id-only scope for the attribute joins. Avoids dragging the huge
        # `transcription` column (from SELECT * in scoped_videos) into the join/materialize
        # path. scoped_videos stays available but MySQL won't materialize it if unused.
        ctes.append(f"scoped_ids AS (SELECT video_id FROM {ALLOWED_RELATION} WHERE {clause})")
    if entities:
        ctes.append(
            f"{SCOPED_ENTITIES} AS (SELECT e.video_id, e.attr_type, e.value, e.role "
            f"FROM {ENTITIES_RELATION} e JOIN scoped_ids s ON e.video_id = s.video_id)"
        )
    if extractions:
        ctes.append(
            f"{SCOPED_EXTRACTIONS} AS (SELECT x.* FROM {EXTRACTIONS_RELATION} x "
            f"JOIN scoped_ids s ON x.video_id = s.video_id)"
        )
    return "WITH " + ", ".join(ctes)


def wrap_with_scope(
    sql: str, filter_spec: dict | None, max_rows: int, timeout_ms: int | None = None
) -> str:
    """Validate generated SQL, rewrite it to read from the scoped CTE, add a
    MAX_EXECUTION_TIME hint + LIMIT."""
    cleaned = validate(sql)

    # Detect attribute-view usage so we only add (and pay for) those CTEs when needed.
    uses_entities = re.search(rf"\b{ENTITIES_RELATION}\b", cleaned, re.IGNORECASE) is not None
    uses_extractions = re.search(rf"\b{EXTRACTIONS_RELATION}\b", cleaned, re.IGNORECASE) is not None

    # Point the generated query at the locked, pre-filtered CTEs instead of the raw
    # views. Attribute views map to their scoped variants so scope is always enforced.
    rewritten = re.sub(rf"\b{ALLOWED_RELATION}\b", FILTERED_CTE, cleaned, flags=re.IGNORECASE)
    rewritten = re.sub(rf"\b{ENTITIES_RELATION}\b", SCOPED_ENTITIES, rewritten, flags=re.IGNORECASE)
    rewritten = re.sub(
        rf"\b{EXTRACTIONS_RELATION}\b", SCOPED_EXTRACTIONS, rewritten, flags=re.IGNORECASE
    )
    cte = build_scope_cte(filter_spec, entities=uses_entities, extractions=uses_extractions)

    # If the model already used WITH, merge by stripping its leading WITH keyword.
    if re.match(r"^\s*with\b", rewritten, re.IGNORECASE):
        rewritten = re.sub(r"^\s*with\b", ",", rewritten, count=1, flags=re.IGNORECASE)
        combined = f"{cte} {rewritten}"
    else:
        # Inject a per-statement execution-time cap into the outer SELECT.
        if timeout_ms:
            rewritten = re.sub(
                r"^\s*select\b",
                f"SELECT /*+ MAX_EXECUTION_TIME({timeout_ms}) */",
                rewritten,
                count=1,
                flags=re.IGNORECASE,
            )
        combined = f"{cte} {rewritten}"

    if not re.search(r"\blimit\b", combined, re.IGNORECASE):
        combined = f"{combined} LIMIT {max_rows}"
    return combined
