# Meta Insights — Technical Handover

**Last updated:** 2026-07-02
**Repo root:** `/Users/riteshambastha/projects/metaproject`

## 1. What this project is

A full-stack platform to **visualize, filter, query, and chat with** the `metavideos`
shopper-research dataset (~452k rows in AWS RDS MySQL, DB `clair-meta-db`).

Two capabilities:

- **Explore** — slice the dataset by any categorical column + date range +
  transcription keyword, and see breakdowns/trends.
- **Projects → Chats** — organize analyses into projects (Owner/Editor/Viewer RBAC).
  Each chat locks a filter scope, then users ask natural-language questions. An
  Anthropic-powered engine answers:
  - **Quantitative** (counts, %, trends) → writes guarded SQL, runs read-only,
    streams an answer + chart/table.
  - **Qualitative** (themes, verbatims, "what do shoppers say…") → semantic search
    over embedded transcripts, reranked, answered with inline `[video_id]` citations
    + a Sources panel. **(Code complete; data backfill pending — see §12.)**

## 2. Architecture & stack

```
frontend/  React 18 + Vite + TypeScript, TanStack Query, React Router, Recharts, Axios   (:5173)
backend/   FastAPI + SQLAlchemy 2.0 (pymysql)                                             (:8000)
           ├─ app engine (RW)        → app_* tables
           └─ analytics engine (RO)  → v_metavideos view only (LLM SQL runs here)
LLM        Anthropic — claude-haiku-4-5 (routing/SQL) + claude-sonnet-4-6 (synthesis)
Vectors    Voyage AI (voyage-3-large embed, rerank-2.5) + Qdrant Cloud (managed)
DB         AWS RDS MySQL, clair-meta-db (in-VPC; VPN required for local dev)
Deploy     AWS EC2 (ubuntu@32.184.8.193), in-VPC to RDS
```

The backend uses **two SQLAlchemy engines against the same RDS**
(`backend/app/core/database.py`): a read/write engine for `app_*` tables and a
read-only `AUTOCOMMIT` engine for analytics queries with a session-level
`MAX_EXECUTION_TIME` backstop.

## 3. Data model

**Source of truth:** `metavideos` table (raw). Not written to by this app.

**`v_metavideos`** (`backend/sql/01_create_view.sql`) — read-only normalizing view
(cleans `gender`, collapses `Uncode/Unmarked/''` → `Uncoded` for
findability/organization/variety). All analytics + facets + embeddings read from this
view so values are consistent. **Must be created in the DB by an admin (already done).**

**App tables** (auto-created on backend startup via `Base.metadata.create_all`):

- `app_users`, `app_projects`, `app_project_members`, `app_chats`, `app_messages`
- `app_embed_status` (`backend/app/models/embed_status.py`) — checkpoint table for
  resumable embedding: `video_id (PK)`, `model`, `n_chunks`, `embedded_at`.

**`app_messages`** (`backend/app/models/message.py`) stores audit/repro fields per
assistant turn: `generated_sql`, `result_snapshot` (JSON), `chart_spec` (JSON),
`model_used`, `token_usage` (JSON), `latency_ms`, `error`.

> **Note:** qualitative **Sources are persisted inside `result_snapshot.sources`**
> (no dedicated column) — a deliberate choice to avoid an ALTER migration on the
> existing table.

**Qdrant** collection `metavideos_transcripts` — 1024-dim cosine. One point per
transcript chunk: `id = video_id*1000 + chunk_index`; payload = categorical columns
+ `video_id`, `chunk_index`, `snippet`, `date_ts` (epoch), `date_added`, `video_path`.

Schema knowledge (which columns are categorical/filterable) is centralized in
`backend/app/core/constants.py`.

## 4. Backend module map

| Path | Responsibility |
|---|---|
| `app/config.py` | Env-driven settings (DB, JWT, Anthropic, Voyage, Qdrant, guard limits) |
| `app/core/database.py` | Two engines + session deps + analytics backstop timeout |
| `app/core/security.py` | bcrypt hashing (72-byte safe) + JWT create/decode |
| `app/core/sql_guard.py` | **Critical**: validates + scope-wraps LLM SQL |
| `app/core/constants.py` | Column/schema knowledge for the view |
| `app/core/anthropic_client.py` | Lazy Anthropic client |
| `app/core/embeddings.py` | Voyage embed + rerank, retry/backoff, rate-limit pacing |
| `app/core/vector_store.py` | Qdrant client, collection provisioning, `build_qdrant_filter` |
| `app/services/auth_service.py` | Register/authenticate |
| `app/services/project_service.py` | Project CRUD + members + RBAC |
| `app/services/chat_service.py` | Chat CRUD + message history |
| `app/services/video_service.py` | Facets (cached, fault-tolerant), query, aggregate, count |
| `app/services/chat_engine.py` | **Core**: tool loop (run_sql + search_transcripts), SSE stream, synthesis |
| `app/services/qualitative.py` | `search_transcripts`: embed → Qdrant filtered search → rerank |
| `app/api/v1/endpoints/*` | auth, projects, videos, chats, health |
| `scripts/embed_transcripts.py` | Resumable chunk→embed→upsert backfill CLI |

## 5. Security model (defense in depth for LLM SQL)

`sql_guard.py` enforces, on every LLM-generated query:

1. Single statement, `SELECT`/`WITH` only, forbidden-keyword regex (no DML/DDL).
2. May only reference `v_metavideos` (or the injected CTE).
3. **Scope wrapping**: rewrites the query to read from a `scoped_videos` CTE that
   pre-applies the chat's locked filters (date range, categorical `IN (...)`, keyword
   `MATCH…AGAINST`), so a chat can never read outside its scope.
4. `MAX_EXECUTION_TIME` optimizer hint (15s for LLM SQL) + hard `LIMIT` (1000 rows).

Qualitative search mirrors the same scope via `vector_store.build_qdrant_filter`
(date range → `date_ts` range; categorical → `MatchAny`), so vector search is also
scope-locked.

Auth: JWT (HS256, 12h expiry), bcrypt passwords. RBAC roles: owner/editor/viewer;
asking questions requires editor+.

## 6. Chat engine flow (`chat_engine.py`)

1. Router model (haiku) sees the schema + locked filters + two tools: `run_sql`,
   `search_transcripts`. It picks one or both (tool loop capped at `MAX_TOOL_CALLS=4`).
2. `run_sql` → guarded + scoped + executed on analytics engine; rows fed back.
3. `search_transcripts` → `qualitative.search_transcripts` (embed query → Qdrant
   filtered top-K=50 → Voyage rerank top-N=12); excerpts fed back.
4. Synthesis model (sonnet) streams the final answer, citing numbers and `[video_id]`
   for transcript claims.
5. SSE event types: `status`, `sql`, `result`, `sources`, `token`, `final`, `saved`,
   `error`. The endpoint (`endpoints/chats.py`) serializes them and persists the
   assistant message.

## 7. Embedding pipeline (`scripts/embed_transcripts.py`)

- Reads `v_metavideos` for a date scope, skips videos already in `app_embed_status`
  (**resumable/idempotent**).
- Chunks transcripts (~1800 chars ≈ 450 tokens, 250 overlap), batch-embeds via Voyage,
  upserts to Qdrant, records checkpoint.
- Flags: `--year`, `--from/--to`, `--limit`, `--recreate`, `--embed-batch`, `--rpm`
  (rate-limit pacing).
- Run from `backend/` with venv + `.env`:
  `python -m scripts.embed_transcripts --year 2026`.

## 8. Frontend module map

| Path | Responsibility |
|---|---|
| `src/lib/api.ts` | Axios + JWT + 401 redirect |
| `src/lib/auth.tsx` | Auth context |
| `src/lib/stream.ts` | SSE parser for chat |
| `src/lib/types.ts` | Shared types (incl. `Source`, `ResultSnapshot`) |
| `src/components/FilterPanel.tsx` | Multi-select filters + debounced live video count |
| `src/components/MultiSelect.tsx` | Searchable multi-select dropdown |
| `src/components/ResultView.tsx` | Recharts chart + CSV-export table |
| `src/pages/Login/Projects/ProjectView/ChatView/Explore` | Pages |

`ChatView.tsx` renders streaming tokens, chart/table, a collapsible **Sources** panel,
and a "View SQL" disclosure.

## 9. API surface (prefix `/api/v1`)

- `GET /health`
- `POST /auth/register`, `POST /auth/login`, `GET /auth/me`
- `GET/POST /projects`, `PATCH/DELETE /projects/{id}`, members CRUD under
  `/projects/{id}/members`
- `GET /videos/facets`, `POST /videos/count`, `POST /videos/query`,
  `POST /videos/aggregate`
- Chats: `GET/POST /projects/{id}/chats`, `GET/PATCH/DELETE /chats/{id}`,
  `GET /chats/{id}/messages`, `POST /chats/{id}/messages` (SSE stream)

## 10. Environment & secrets

Config via `backend/.env` (template: `.env.example`). Keys: `DB_*`, `APP_DB_*`,
`ANALYTICS_DB_*`, `JWT_SECRET`, `ANTHROPIC_*`, `VOYAGE_*`, `QDRANT_*`, guard limits,
`CORS_ORIGINS`.

> ⚠️ **Security action for handover:** Real secrets currently live in `backend/.env`
> (DB password, JWT secret, Anthropic key, Voyage key, Qdrant key) and were shared over
> chat. **Rotate all of these before/at handover.** `.env` is gitignored, so confirm it
> was never committed. DB currently runs as `prodnailbiter` (broad privileges) for both
> roles — see §13.

## 11. Setup & run

**Local (needs VPN for RDS):**

```bash
cd backend && python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt          # includes voyageai, qdrant-client
uvicorn app.main:app --reload --port 8000
# frontend
cd frontend && npm install && npm run dev   # :5173, proxies /api → :8000
```

The app auto-creates `app_*` tables on first boot. Health check: `GET /api/v1/health`.

## 12. Status

### Completed & verified

- DB connectivity; `v_metavideos` normalized view created in RDS.
- Auth (JWT + bcrypt), projects + members + RBAC, chats CRUD.
- **Quantitative chat**: SQL guard, scope wrapping, timeouts/limits, SSE streaming,
  chart inference, persistence.
- Explore/facets/query/aggregate/count endpoints; facet caching + fault tolerance.
- Frontend: login, projects, project view, **multi-select filters + live count**,
  explore, chat with streaming/charts/tables/SQL disclosure.
- **Phase 2 qualitative — all code complete and smoke-tested end-to-end:** embeddings
  client, Qdrant vector store + scope filter translation, `app_embed_status`, resumable
  embed script, qualitative service, chat-engine tool integration, SSE `sources` event
  + persistence, frontend Sources panel.
- Live validation done: Qdrant collection provisioned (1024-dim, green); Voyage embed +
  rerank confirmed; **4 sample 2026 videos (21 chunks) embedded**; retrieval returned
  correct reranked, cited chunks.

### In progress / half-done

- **2026 transcript backfill** — only a 4-video validation sample is embedded. The full
  run is written and ready but **not executed**, blocked by Voyage rate limits (see
  §13). This is the single biggest "finish this" item.

### Pending / not started

1. **Full 2026 backfill** (~43k transcripts, ~100k chunks, ~50M tokens) — run on EC2
   after Voyage limits are lifted. Est. within Voyage's 200M free-token grant (≈$0),
   <~1 hr with standard limits.
2. **Multi-year backfill** (remaining ~400k rows) — later phase.
3. **Restricted DB users** — `app_rw` / `analytics_ro` (`sql/02_create_users.sql`) were
   never created; app runs as `prodnailbiter` for both. Create them and switch `.env`
   for least-privilege (a `TODO(security)` is in `.env`).
4. **Indexes** (`sql/03_indexes.sql`, incl. FULLTEXT on `transcription` for keyword
   filter) — verify these were applied in RDS; facet perf is currently mitigated by
   caching + excluding high-cardinality `fielding_name`.
5. **Nightly incremental embedding** — no cron/scheduler set up yet (script supports it
   via date args + resumability).
6. **Production deployment** — currently dev servers only. No process manager
   (systemd/pm2/gunicorn), no built/served frontend, no HTTPS/reverse proxy on EC2.
7. **Automated tests** — none.

## 13. Known issues, gotchas & tech debt

- **Voyage free tier = 3 req/min, 10K tokens/min** without a payment method. This is
  what blocks the backfill; a normal 128-chunk batch exceeds 10K tokens/request. Fix:
  add a payment method (200M free tokens still apply). Interim workaround:
  `--rpm 3 --embed-batch 6` (very slow).
- **bcrypt 72-byte truncation** — passwords are truncated to 72 bytes (`security.py`)
  due to the passlib/bcrypt incompatibility that was resolved by using `bcrypt` directly.
- **Sources persisted inside `result_snapshot.sources`** — if you later add a dedicated
  column, migrate old messages accordingly.
- **`app_*` schema managed by `create_all`, not migrations** — no Alembic. Adding/
  altering columns on existing tables requires a manual `ALTER` (create_all won't
  alter). Consider adding Alembic.
- **Anthropic model aliases** — pinned to `claude-haiku-4-5-20251001` /
  `claude-sonnet-4-6`; older aliases 404'd. Verify availability on the account.
- **SQL guard is regex/sqlparse-based**, not a full parser — it's intentionally
  conservative (single-statement, allowlisted relation). Review before loosening.
- RDS is **only reachable in-VPC or via VPN**; all local runs need the VPN up.

## 14. Full 2026 backfill runbook (EC2)

After a Voyage payment method is added (limits lift a few minutes later):

```bash
# 1. From the local folder holding clair-meta-key.pem:
scp -i clair-meta-key.pem -r \
  /Users/riteshambastha/projects/metaproject/backend \
  ubuntu@32.184.8.193:~/metaproject-backend

# 2. On EC2:
ssh -i clair-meta-key.pem ubuntu@32.184.8.193
cd ~/metaproject-backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

# 3. Sanity check (20 videos):
python -m scripts.embed_transcripts --year 2026 --limit 20

# 4. Full run (survives disconnect; resumable):
nohup python -m scripts.embed_transcripts --year 2026 > embed_2026.log 2>&1 &
tail -f embed_2026.log
```

No VPN needed on EC2 (RDS resolves to a private IP in-VPC). Rerun the same command to
resume after any interruption. Qualitative questions work in-app immediately as chunks
land in Qdrant (no backend restart needed).

## 15. Handover checklist for the new developer

1. Get VPN access + `clair-meta-key.pem` for EC2
   (`ssh -i clair-meta-key.pem ubuntu@32.184.8.193`).
2. **Rotate all secrets** in `.env` (DB, JWT, Anthropic, Voyage, Qdrant).
3. Confirm access to: RDS admin, Anthropic org, Voyage dashboard (add payment method),
   Qdrant Cloud console.
4. Run the **2026 backfill** on EC2 (§14). Verify counts + spot-check retrieval in-app.
5. Create restricted DB users + apply indexes; switch `.env` off `prodnailbiter`.
6. Plan production hardening: process manager, built frontend, HTTPS, incremental
   embedding cron, tests, Alembic.
