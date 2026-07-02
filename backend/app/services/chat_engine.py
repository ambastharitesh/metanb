"""Phase-1 quantitative chat engine.

Flow:
1. A SQL-generating model (cheap) is given the schema + the chat's locked filters and
   a `run_sql` tool. It writes SELECT SQL against v_metavideos.
2. Each generated query is validated + scope-wrapped by sql_guard and executed on the
   read-only analytics engine. Results are fed back to the model (tool loop, capped).
3. A synthesis model (stronger) turns the question + data into a streamed answer.
4. A chart spec is inferred from the result shape.

The engine yields event dicts; the endpoint serialises them as SSE and persists the
final assistant message.
"""
from __future__ import annotations

import json
import time
from collections.abc import Iterator

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.core.anthropic_client import get_client
from app.core.constants import CATEGORICAL_COLUMNS
from app.core.sql_guard import ALLOWED_RELATION, SQLGuardError, wrap_with_scope
from app.services import qualitative

MAX_TOOL_CALLS = 4

_RUN_SQL_TOOL = {
    "name": "run_sql",
    "description": (
        "Execute a read-only MySQL SELECT against the v_metavideos view and return rows. "
        "Use this to compute counts, breakdowns, percentages and trends. "
        "Write standard MySQL. Only SELECT is permitted. The user's locked filters are "
        "applied automatically, so do not add them yourself."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "sql": {"type": "string", "description": "A single MySQL SELECT statement."}
        },
        "required": ["sql"],
    },
}

_SEARCH_TOOL = {
    "name": "search_transcripts",
    "description": (
        "Semantic search over shopper video transcripts within the user's locked filter "
        "scope. Use this for QUALITATIVE questions: what shoppers say, feel or want, their "
        "reasons, recurring themes, objections, or verbatim quotes. Returns the most "
        "relevant transcript excerpts, each with its video_id and metadata. Filters are "
        "applied automatically."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "A natural-language description of the information need.",
            }
        },
        "required": ["query"],
    },
}


def _schema_prompt(filter_spec: dict) -> str:
    cols = ", ".join(CATEGORICAL_COLUMNS)
    return (
        "You are a data analyst for a shopper-research video database.\n"
        f"There is a single view `{ALLOWED_RELATION}` with one row per shopper video.\n"
        f"Categorical columns: {cols}.\n"
        "Other columns: video_id (int), date_added (datetime), video_path (text), "
        "transcription (long text).\n"
        "Sentiment-style columns (findability, organization, variety) hold values like "
        "'Positive'/'Negative'/'Neutral'/'Uncoded'.\n\n"
        "Pick the right tool:\n"
        "- run_sql for QUANTITATIVE questions (counts, percentages, breakdowns, trends "
        "over date_added).\n"
        "- search_transcripts for QUALITATIVE questions (what shoppers say/feel/want, "
        "themes, reasons, quotes). It reads the actual transcript text.\n"
        "You may use both if a question has quantitative and qualitative parts.\n\n"
        f"The user's locked filter scope (already applied automatically) is:\n"
        f"{json.dumps(filter_spec)}\n"
    )


def _run_sql(analytics_db: Session, sql: str, filter_spec: dict) -> dict:
    scoped = wrap_with_scope(
        sql, filter_spec, settings.MAX_RESULT_ROWS, settings.QUERY_TIMEOUT_SECONDS * 1000
    )
    rows = analytics_db.execute(text(scoped)).mappings().all()
    data = [dict(r) for r in rows]
    columns = list(data[0].keys()) if data else []
    return {"sql": scoped, "columns": columns, "rows": data}


def infer_chart(columns: list[str], rows: list[dict]) -> dict | None:
    if not rows or not columns:
        return None
    numeric = [c for c in columns if all(isinstance(r.get(c), (int, float)) for r in rows)]
    dims = [c for c in columns if c not in numeric]
    if not numeric:
        return None
    value = "percent" if "percent" in numeric else numeric[0]

    if len(rows) == 1 and not dims:
        return {"type": "stat", "value_key": value}
    if not dims:
        return None
    x = dims[0]
    if x in ("bucket", "date_added") or "date" in x:
        return {"type": "line", "x": x, "y": value}
    if len(dims) >= 2:
        return {"type": "grouped_bar", "x": dims[0], "series": dims[1], "y": value}
    return {"type": "bar", "x": x, "y": value}


def answer_stream(analytics_db: Session, filter_spec: dict, question: str) -> Iterator[dict]:
    """Yield SSE event dicts. Terminal event is {'type': 'final', ...}."""
    started = time.time()
    client = get_client()
    system = _schema_prompt(filter_spec)
    messages: list[dict] = [{"role": "user", "content": question}]

    last_result: dict | None = None
    executed_sql: str | None = None
    sql_error: str | None = None
    sources: list[dict] = []
    input_tokens = output_tokens = 0

    yield {"type": "status", "text": "Analyzing your question..."}

    for _ in range(MAX_TOOL_CALLS):
        resp = client.messages.create(
            model=settings.ANTHROPIC_ROUTER_MODEL,
            max_tokens=1024,
            system=system,
            tools=[_RUN_SQL_TOOL, _SEARCH_TOOL],
            messages=messages,
        )
        input_tokens += resp.usage.input_tokens
        output_tokens += resp.usage.output_tokens

        if resp.stop_reason != "tool_use":
            # No (more) tools needed; model answered directly (e.g. a greeting).
            direct = "".join(b.text for b in resp.content if b.type == "text")
            if last_result is None and not sources and direct:
                yield {"type": "token", "text": direct}
                yield {
                    "type": "final",
                    "content": direct,
                    "generated_sql": None,
                    "result_snapshot": None,
                    "chart_spec": None,
                    "model_used": settings.ANTHROPIC_ROUTER_MODEL,
                    "token_usage": {"input": input_tokens, "output": output_tokens},
                    "latency_ms": int((time.time() - started) * 1000),
                    "error": None,
                }
                return
            break

        messages.append({"role": "assistant", "content": resp.content})
        tool_results = []
        for block in resp.content:
            if block.type != "tool_use":
                continue

            if block.name == "search_transcripts":
                query = block.input.get("query", "")
                yield {"type": "status", "text": "Searching transcripts..."}
                try:
                    hits = qualitative.search_transcripts(filter_spec, query)
                    sources = hits
                    # Compact view for the model (cite by video_id).
                    compact = [
                        {
                            "video_id": h.get("video_id"),
                            "client_name": h.get("client_name"),
                            "category": h.get("category"),
                            "retailer": h.get("retailer"),
                            "date_added": h.get("date_added"),
                            "excerpt": (h.get("snippet") or "")[:700],
                        }
                        for h in hits
                    ]
                    payload = json.dumps(compact, default=str)
                except Exception as e:  # noqa: BLE001 - surface to the model
                    payload = json.dumps({"error": f"transcript search failed: {e}"})
                tool_results.append(
                    {"type": "tool_result", "tool_use_id": block.id, "content": payload}
                )
                continue

            # default: run_sql
            sql = block.input.get("sql", "")
            yield {"type": "status", "text": "Querying the database..."}
            try:
                result = _run_sql(analytics_db, sql, filter_spec)
                executed_sql = result["sql"]
                last_result = result
                sql_error = None
                yield {"type": "sql", "sql": executed_sql}
                payload = json.dumps(result["rows"][:200], default=str)
            except SQLGuardError as e:
                sql_error = f"Rejected query: {e}"
                payload = json.dumps({"error": sql_error})
            except Exception as e:  # noqa: BLE001 - surface DB errors to the model
                sql_error = str(e)
                payload = json.dumps({"error": sql_error})
            tool_results.append(
                {"type": "tool_result", "tool_use_id": block.id, "content": payload}
            )
        messages.append({"role": "user", "content": tool_results})

    # Synthesis: stream a natural-language answer grounded in the gathered material.
    yield {"type": "status", "text": "Writing the answer..."}
    data_for_synth = (last_result or {}).get("rows", [])

    synth_system = (
        "You are a precise shopper-research analyst. Answer the user's question using ONLY "
        "the material provided (SQL results and/or transcript excerpts). Be concise and "
        "note the filter scope if relevant.\n"
        "- For numbers, cite the concrete figures from the SQL results.\n"
        "- When you draw on transcript excerpts, cite the source video inline as [video_id] "
        "and ground every qualitative claim in the excerpts; do not invent quotes.\n"
        "- If nothing relevant was found, say so plainly."
    )
    synth_user = f"Question: {question}\n\nFilter scope: {json.dumps(filter_spec)}\n"
    if data_for_synth:
        synth_user += f"\nSQL results (JSON): {json.dumps(data_for_synth[:200], default=str)}\n"
    if sources:
        excerpts = [
            {
                "video_id": s.get("video_id"),
                "client_name": s.get("client_name"),
                "category": s.get("category"),
                "retailer": s.get("retailer"),
                "date_added": s.get("date_added"),
                "excerpt": (s.get("snippet") or "")[:900],
            }
            for s in sources
        ]
        synth_user += f"\nTranscript excerpts (JSON): {json.dumps(excerpts, default=str)}\n"
    if sql_error and last_result is None:
        synth_user += f"\nNote: the query failed with: {sql_error}\n"

    answer_parts: list[str] = []
    with client.messages.stream(
        model=settings.ANTHROPIC_SYNTH_MODEL,
        max_tokens=1024,
        system=synth_system,
        messages=[{"role": "user", "content": synth_user}],
    ) as stream:
        for chunk in stream.text_stream:
            answer_parts.append(chunk)
            yield {"type": "token", "text": chunk}
        final = stream.get_final_message()
        input_tokens += final.usage.input_tokens
        output_tokens += final.usage.output_tokens

    content = "".join(answer_parts)
    chart = infer_chart(
        (last_result or {}).get("columns", []), (last_result or {}).get("rows", [])
    )
    if last_result:
        yield {"type": "result", "columns": last_result["columns"], "chart": chart}
    if sources:
        yield {"type": "sources", "sources": sources}

    result_snapshot: dict | None = last_result
    if sources:
        result_snapshot = {**(last_result or {}), "sources": sources}

    yield {
        "type": "final",
        "content": content,
        "generated_sql": executed_sql,
        "result_snapshot": result_snapshot,
        "chart_spec": chart,
        "model_used": f"{settings.ANTHROPIC_ROUTER_MODEL}+{settings.ANTHROPIC_SYNTH_MODEL}",
        "token_usage": {"input": input_tokens, "output": output_tokens},
        "latency_ms": int((time.time() - started) * 1000),
        "error": sql_error,
    }
