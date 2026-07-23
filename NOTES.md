# Review Notes (parked findings)

Running scratchpad of things we noticed but deferred. Review later.

## Hybrid search (SQL + transcripts) — status

- **In place, working.** The chat router (Claude) has two tools: `run_sql`
  (structured/quantitative) and `search_transcripts` (semantic/qualitative via
  Voyage embeddings + Qdrant). For a single question it can call **both** and the
  synthesis step blends the numbers and the cited transcript excerpts into one
  answer. See `backend/app/services/chat_engine.py` (`_SEARCH_TOOL`, `_SQL_TOOL`,
  `answer_stream`) and `backend/app/services/qualitative.py`.
- Transcript coverage is currently **2026 only** (backfill scope). Qualitative
  answers outside 2026 will have thin/no retrieval until we embed more years.
- Both tools honor the chat's locked `filter_spec` (SQL scope CTE + Qdrant filter),
  so hybrid answers stay inside the selected scope.

## To review later

- **Emoji rendering** — fixed by converting `app_*` tables to `utf8mb4` and adding
  `?charset=utf8mb4` to the DB URLs. Keep an eye out for any remaining `?`
  artifacts in older rows written before the conversion.
- **Answer cache invalidation** — the deterministic answer cache
  (`app_answer_cache`) never expires; it pins an answer to (filters + question),
  not to the underlying data. If the dataset changes materially we may want a way
  to invalidate/refresh (e.g. a "regenerate" action or clearing the table).
- Consider extending transcript embeddings beyond 2026 for full hybrid coverage.
