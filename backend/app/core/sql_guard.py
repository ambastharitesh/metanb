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

    # Every relation referenced must be the allowed view or the injected CTE.
    for match in _FROM_JOIN.finditer(cleaned):
        rel = match.group(1).lower()
        if rel not in (ALLOWED_RELATION, FILTERED_CTE):
            raise SQLGuardError(
                f"Query may only reference '{ALLOWED_RELATION}', got '{rel}'."
            )

    return cleaned


def _quote(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("\\", "\\\\").replace("'", "''") + "'"


def build_scope_cte(filter_spec: dict | None) -> str:
    """Build a CTE that pre-filters v_metavideos by the chat's locked filters."""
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
    return f"WITH {FILTERED_CTE} AS (SELECT * FROM {ALLOWED_RELATION} WHERE {clause})"


def wrap_with_scope(
    sql: str, filter_spec: dict | None, max_rows: int, timeout_ms: int | None = None
) -> str:
    """Validate generated SQL, rewrite it to read from the scoped CTE, add a
    MAX_EXECUTION_TIME hint + LIMIT."""
    cleaned = validate(sql)

    # Point the generated query at the locked, pre-filtered CTE instead of the raw view.
    rewritten = re.sub(
        rf"\b{ALLOWED_RELATION}\b", FILTERED_CTE, cleaned, flags=re.IGNORECASE
    )
    cte = build_scope_cte(filter_spec)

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
