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
from app.core.sql_guard import (
    ALLOWED_RELATION,
    ENTITIES_RELATION,
    EXTRACTIONS_RELATION,
    SQLGuardError,
    wrap_with_scope,
)
from app.services import extraction, qualitative

MAX_TOOL_CALLS = 4

# Retrieval-depth presets for qualitative (transcript) questions. Only the
# `search_transcripts` path and the synthesis model/length scale with mode;
# quantitative SQL always scans the full matching set regardless of mode.
DEFAULT_MODE = "medium"
_MODE_PRESETS: dict[str, dict] = {
    "light": {"top_k": 40, "top_n": 8, "per_video": 2, "max_tokens": 1024, "deep": False},
    "medium": {"top_k": 120, "top_n": 20, "per_video": 3, "max_tokens": 1024, "deep": False},
    "deep": {"top_k": 300, "top_n": 40, "per_video": 3, "max_tokens": 1800, "deep": True},
}


def _preset(mode: str | None) -> dict:
    return _MODE_PRESETS.get((mode or DEFAULT_MODE).lower(), _MODE_PRESETS[DEFAULT_MODE])

_RUN_SQL_TOOL = {
    "name": "run_sql",
    "description": (
        "Execute a read-only MySQL SELECT and return rows. Use this to compute counts, "
        "breakdowns, percentages and trends. You may query v_metavideos (one row per "
        "video) and the 2025 attribute views v_video_entities / v_video_extractions "
        "(structured facts pre-extracted from transcripts — see the system prompt). "
        "Write standard MySQL. Only SELECT is permitted. The user's locked filters are "
        "applied automatically to every relation, so do not add them yourself."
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
    drivers = ", ".join(extraction.DRIVERS)
    barriers = ", ".join(extraction.BARRIERS)
    criteria = ", ".join(extraction.CRITERIA)
    emotions = ", ".join(extraction.EMOTIONS)
    return (
        "You are a data analyst for a shopper-research video database.\n"
        f"There is a view `{ALLOWED_RELATION}` with one row per shopper video.\n"
        f"Categorical columns: {cols}.\n"
        "Other columns: video_id (int), date_added (datetime), video_path (text), "
        "transcription (long text).\n"
        "Sentiment-style columns (findability, organization, variety) hold values like "
        "'Positive'/'Negative'/'Neutral'/'Uncoded'.\n\n"
        "STRUCTURED ATTRIBUTES — extracted from transcripts, available for videos added "
        "in 2025 ONLY. Each video is one person, so COUNT(DISTINCT video_id) = number of "
        "people. Filters apply to these views automatically.\n"
        f"- `{ENTITIES_RELATION}`(video_id, attr_type, value, role): multi-valued mentions, "
        "one row per mention.\n"
        "    attr_type is one of: brand, product, retailer, price, flavor, promotion, "
        "occasion, purchase_driver, purchase_barrier, decision_criterion, "
        "attribute_valued, emotion.\n"
        "    For brand/product/retailer, `value` is a free-text name — match "
        "case-insensitively (e.g. LOWER(value) LIKE '%coke%'), and be aware near-duplicates "
        "exist. For these controlled types, `value` uses a fixed vocabulary:\n"
        f"      purchase_driver: {drivers}\n"
        f"      purchase_barrier: {barriers}\n"
        f"      decision_criterion: {criteria}\n"
        f"      emotion: {emotions}\n"
        "    `role` (brand/product only): purchased | considered | rejected | "
        "currently_owned | competitor | mentioned.\n"
        f"- `{EXTRACTIONS_RELATION}`(video_id, purchase_outcome, purchase_type, "
        "brand_loyalty, label_choice, overall_sentiment, price_sensitivity, "
        "health_consciousness, shopping_mission, store_zone, new_product_interest): "
        "one row per video, single-valued classifications.\n\n"
        "Pick the right tool:\n"
        "- run_sql over the ATTRIBUTE VIEWS for exhaustive, countable questions about what "
        "shoppers mention or how they behave across ALL matching videos — e.g. 'top brands "
        "mentioned (one per person)', 'how many rejected brand X', 'share choosing private "
        "label', 'most common purchase barriers', 'sentiment breakdown'. These are EXACT "
        "over the full filtered set; prefer them over transcript search for such questions.\n"
        "- run_sql over v_metavideos for counts/breakdowns/trends on the structured "
        "metadata columns.\n"
        "- search_transcripts for open-ended QUALITATIVE questions (verbatim quotes, nuanced "
        "themes/reasons not captured by the attributes above). It reads actual transcript "
        "text but only samples a subset, so do NOT use it to count things exhaustively.\n"
        "You may combine tools. If the chat's date scope falls outside 2025, tell the user "
        "attribute coverage is limited to 2025.\n\n"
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


_MAX_SUGGESTIONS = 3


def _suggest_followups(client, question: str, filter_spec: dict, answer: str) -> list[str]:
    """Propose a few short follow-up questions the user is likely to ask next.

    Best-effort and cheap (runs on the router model): any failure returns [] so it
    never blocks or breaks the answer. Suggestions stay within the chat's locked
    filter scope, so clicking one is just another scoped question.
    """
    if not answer.strip():
        return []
    prompt = (
        f"Based on the analyst exchange below, propose {_MAX_SUGGESTIONS} short "
        "follow-up questions the user is most likely to ask next about THIS data slice.\n"
        "Rules:\n"
        "- Each is a self-contained question, max ~10 words.\n"
        "- Stay within the same locked filter scope; never suggest changing filters.\n"
        "- Make them concrete and varied (mix quantitative and qualitative when useful).\n"
        "- No numbering, no preamble.\n"
        'Return ONLY a JSON array of strings, e.g. ["...", "...", "..."].\n\n'
        f"Filter scope: {json.dumps(filter_spec)}\n"
        f"Question: {question}\n"
        f"Answer: {answer[:1500]}\n"
    )
    try:
        resp = client.messages.create(
            model=settings.ANTHROPIC_ROUTER_MODEL,
            max_tokens=256,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = "".join(b.text for b in resp.content if b.type == "text").strip()
        # Tolerate code fences / stray prose around the JSON array.
        start, end = raw.find("["), raw.rfind("]")
        if start == -1 or end == -1:
            return []
        items = json.loads(raw[start : end + 1])
        cleaned = [str(s).strip() for s in items if str(s).strip()]
        return cleaned[:_MAX_SUGGESTIONS]
    except Exception:  # noqa: BLE001 - suggestions are optional
        return []


def answer_stream(
    analytics_db: Session, filter_spec: dict, question: str, mode: str = DEFAULT_MODE
) -> Iterator[dict]:
    """Yield SSE event dicts. Terminal event is {'type': 'final', ...}.

    `mode` (light|medium|deep) controls qualitative retrieval breadth and the
    synthesis model; it has no effect on quantitative SQL answers.
    """
    started = time.time()
    preset = _preset(mode)
    client = get_client()
    system = _schema_prompt(filter_spec)
    messages: list[dict] = [{"role": "user", "content": question}]

    last_result: dict | None = None
    executed_sql: str | None = None
    sql_error: str | None = None
    sources: list[dict] = []
    searched = False  # a transcript search was attempted (may have 0 hits)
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
                searched = True
                yield {"type": "status", "text": "Searching transcripts..."}
                try:
                    hits = qualitative.search_transcripts(
                        filter_spec,
                        query,
                        top_k=preset["top_k"],
                        top_n=preset["top_n"],
                        per_video_cap=preset["per_video"],
                    )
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
        "- If the material shows no matching data, state plainly that there are no matching "
        "videos for the current filter scope. This is an automated pipeline: all available "
        "data is already provided, so NEVER ask the user to supply data or results."
    )
    synth_user = f"Question: {question}\n\nFilter scope: {json.dumps(filter_spec)}\n"
    if data_for_synth:
        synth_user += f"\nSQL results (JSON): {json.dumps(data_for_synth[:200], default=str)}\n"
    elif executed_sql:
        # The query ran fine but matched nothing -- make that explicit so the model
        # reports "no matching videos" instead of asking the user for data.
        synth_user += (
            "\nThe SQL query executed successfully but returned 0 rows: no records match "
            "this question within the locked filter scope.\n"
        )
    if searched and not sources:
        synth_user += (
            "\nThe transcript search returned no relevant excerpts for this filter scope.\n"
        )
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

    # Deep mode synthesizes with the stronger model (Opus), falling back to the
    # default synth model if the deep model isn't configured.
    synth_model = (
        (settings.ANTHROPIC_DEEP_SYNTH_MODEL or settings.ANTHROPIC_SYNTH_MODEL)
        if preset["deep"]
        else settings.ANTHROPIC_SYNTH_MODEL
    )

    answer_parts: list[str] = []
    with client.messages.stream(
        model=synth_model,
        max_tokens=preset["max_tokens"],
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

    # Propose next-step questions once we have a real answer (skip failed queries).
    suggestions: list[str] = []
    if content and not (sql_error and last_result is None):
        suggestions = _suggest_followups(client, question, filter_spec, content)
    if suggestions:
        yield {"type": "suggestions", "suggestions": suggestions}

    result_snapshot: dict | None = last_result
    extra: dict = {}
    if sources:
        extra["sources"] = sources
    if suggestions:
        extra["suggestions"] = suggestions
    if extra:
        result_snapshot = {**(last_result or {}), **extra}

    yield {
        "type": "final",
        "content": content,
        "generated_sql": executed_sql,
        "result_snapshot": result_snapshot,
        "chart_spec": chart,
        "model_used": f"{settings.ANTHROPIC_ROUTER_MODEL}+{synth_model} ({mode})",
        "token_usage": {"input": input_tokens, "output": output_tokens},
        "latency_ms": int((time.time() - started) * 1000),
        "error": sql_error,
    }


# ---------------------------------------------------------------------------
# Challenge & Defend
# ---------------------------------------------------------------------------

def _reverify_sql(analytics_db: Session, generated_sql: str | None) -> list[dict] | None:
    """Re-run the answer's stored (already scoped) SQL to get current figures.

    Used to ground a defense/judgement in fresh numbers. Best-effort: any failure
    returns None and we fall back to the snapshot rows.
    """
    if not generated_sql:
        return None
    try:
        rows = analytics_db.execute(text(generated_sql)).mappings().all()
        return [dict(r) for r in rows]
    except Exception:  # noqa: BLE001
        return None


def _objection_text(objection: dict) -> str:
    verdict = objection.get("verdict", "disagree")
    reasons = objection.get("reasons") or []
    note = (objection.get("note") or "").strip()
    parts = [f"Verdict: {verdict}"]
    if reasons:
        parts.append("Reasons: " + "; ".join(str(r) for r in reasons))
    if note:
        parts.append(f"Note: {note}")
    return "\n".join(parts)


def _evidence_block(evidence: dict, verify_rows: list[dict] | None) -> str:
    """Serialize the answer's evidence for the judge/defense prompts."""
    out = [f"Prior answer:\n{(evidence.get('content') or '').strip()[:2500]}"]
    sql = evidence.get("generated_sql")
    if sql:
        out.append(f"\nSQL that produced the numbers:\n{sql}")
    snap = evidence.get("result_snapshot") or {}
    rows = verify_rows if verify_rows is not None else (snap.get("rows") or [])
    if rows:
        label = "Re-run SQL results (current)" if verify_rows is not None else "SQL results"
        out.append(f"\n{label} (JSON): {json.dumps(rows[:200], default=str)}")
    sources = snap.get("sources") or []
    if sources:
        excerpts = [
            {
                "video_id": s.get("video_id"),
                "retailer": s.get("retailer"),
                "category": s.get("category"),
                "date_added": s.get("date_added"),
                "excerpt": (s.get("snippet") or "")[:900],
            }
            for s in sources
        ]
        out.append(f"\nCited transcript excerpts (JSON): {json.dumps(excerpts, default=str)}")
    return "\n".join(out)


def _judge_objection(client, question: str, evidence_str: str, objection_str: str) -> dict:
    """Decide honestly whether the objection reveals a real error.

    Returns {"stance": "defend"|"concede", "rationale": str}. Defaults to defend
    on any parsing trouble (we then still let the defense text concede if warranted).
    """
    prompt = (
        "You are an impartial reviewer of a shopper-research analysis. A user disputes "
        "the answer below. Decide HONESTLY, using only the evidence, whether their "
        "objection reveals a genuine error or material gap in the answer.\n"
        "- Choose \"concede\" if the objection is correct and the answer should be "
        "revised (wrong number, misread data, unsupported claim, missed nuance).\n"
        "- Choose \"defend\" if the evidence actually supports the answer and the "
        "objection is mistaken or merely a preference.\n"
        "Return ONLY JSON: {\"stance\": \"defend\"|\"concede\", \"rationale\": \"one sentence\"}.\n\n"
        f"Original question: {question}\n\n{evidence_str}\n\nUser objection:\n{objection_str}\n"
    )
    try:
        resp = client.messages.create(
            model=settings.ANTHROPIC_ROUTER_MODEL,
            max_tokens=256,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = "".join(b.text for b in resp.content if b.type == "text").strip()
        start, end = raw.find("{"), raw.rfind("}")
        obj = json.loads(raw[start : end + 1]) if start != -1 and end != -1 else {}
        stance = str(obj.get("stance", "defend")).lower().strip()
        if stance not in ("defend", "concede"):
            stance = "defend"
        return {"stance": stance, "rationale": str(obj.get("rationale", "")).strip()}
    except Exception:  # noqa: BLE001
        return {"stance": "defend", "rationale": ""}


def challenge_stream(
    analytics_db: Session,
    filter_spec: dict,
    question: str,
    evidence: dict,
    objection: dict,
    mode: str = DEFAULT_MODE,
) -> Iterator[dict]:
    """Handle a user's dispute of an answer: judge it, then defend or concede+correct.

    Yields SSE-style event dicts. A leading {'type':'stance', ...} tells the caller
    whether this turn is a "defense" (kind=defense) or a re-computed "correction"
    (kind=correction). Terminal event is {'type':'final', ...}.
    """
    started = time.time()
    preset = _preset(mode)
    client = get_client()

    yield {"type": "status", "text": "Weighing your objection against the evidence..."}
    verify_rows = _reverify_sql(analytics_db, evidence.get("generated_sql"))
    evidence_str = _evidence_block(evidence, verify_rows)
    objection_str = _objection_text(objection)
    verdict = _judge_objection(client, question, evidence_str, objection_str)
    stance = verdict["stance"]
    yield {"type": "stance", "stance": stance, "rationale": verdict.get("rationale", "")}

    # Concede: re-run the full pipeline with the critique folded into the question so
    # the corrected answer actually addresses it (re-querying SQL / transcripts as needed).
    if stance == "concede":
        yield {"type": "status", "text": "You're right — re-checking and correcting..."}
        augmented = (
            f"{question}\n\n[Reviewer correction to address] The prior answer was disputed:\n"
            f"{objection_str}\n"
            "Produce a corrected, self-contained answer that fixes this. Briefly note what "
            "changed versus the earlier answer."
        )
        for event in answer_stream(analytics_db, filter_spec, augmented, mode):
            if event.get("type") == "final":
                event = {**event, "stance": "concede"}
            yield event
        return

    # Defend: argue the original conclusion strictly from the evidence, concisely and
    # directly addressing the specific objection. Stay honest — concede in-text if the
    # evidence doesn't actually hold up.
    yield {"type": "status", "text": "Standing by the answer — laying out the evidence..."}
    synth_model = (
        (settings.ANTHROPIC_DEEP_SYNTH_MODEL or settings.ANTHROPIC_SYNTH_MODEL)
        if preset["deep"]
        else settings.ANTHROPIC_SYNTH_MODEL
    )
    defend_system = (
        "You are defending a prior shopper-research analysis to a skeptical analyst. Be "
        "direct and concise — no throat-clearing, no apologies. Use ONLY the evidence "
        "provided.\n"
        "Structure your reply:\n"
        "1. Restate the claim in one line.\n"
        "2. The concrete evidence for it — cite exact figures from the SQL results and "
        "quote transcript excerpts as [video_id].\n"
        "3. Directly address the user's specific objection and why the evidence still holds.\n"
        "4. Note any genuine caveat or limitation.\n"
        "If the evidence does NOT actually support the claim, say so plainly and correct it "
        "rather than defending — honesty over winning. Never invent data or quotes."
    )
    defend_user = (
        f"Original question: {question}\n\nFilter scope: {json.dumps(filter_spec)}\n\n"
        f"{evidence_str}\n\nThe user's objection:\n{objection_str}\n"
    )

    parts: list[str] = []
    input_tokens = output_tokens = 0
    with client.messages.stream(
        model=synth_model,
        max_tokens=preset["max_tokens"],
        system=defend_system,
        messages=[{"role": "user", "content": defend_user}],
    ) as stream:
        for chunk in stream.text_stream:
            parts.append(chunk)
            yield {"type": "token", "text": chunk}
        final = stream.get_final_message()
        input_tokens += final.usage.input_tokens
        output_tokens += final.usage.output_tokens

    content = "".join(parts)
    # Re-surface the same receipts (numbers + sources) alongside the defense.
    snap = evidence.get("result_snapshot") or {}
    defense_snapshot: dict = {}
    if verify_rows is not None:
        defense_snapshot["columns"] = list(verify_rows[0].keys()) if verify_rows else []
        defense_snapshot["rows"] = verify_rows
    elif snap.get("rows"):
        defense_snapshot["columns"] = snap.get("columns", [])
        defense_snapshot["rows"] = snap.get("rows")
    if snap.get("sources"):
        defense_snapshot["sources"] = snap["sources"]
        yield {"type": "sources", "sources": snap["sources"]}
    if defense_snapshot.get("rows"):
        yield {
            "type": "result",
            "columns": defense_snapshot.get("columns", []),
            "chart": evidence.get("chart_spec"),
        }

    yield {
        "type": "final",
        "stance": "defend",
        "content": content,
        "generated_sql": evidence.get("generated_sql"),
        "result_snapshot": defense_snapshot or None,
        "chart_spec": evidence.get("chart_spec"),
        "model_used": f"{settings.ANTHROPIC_ROUTER_MODEL}+{synth_model} (defend/{mode})",
        "token_usage": {"input": input_tokens, "output": output_tokens},
        "latency_ms": int((time.time() - started) * 1000),
        "error": None,
    }
