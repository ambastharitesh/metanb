# Meta Insights

A platform to visualize, query, and chat with the `metavideos` shopper-research dataset.

- **Explore**: slice the full dataset by any column + date range + transcription keyword, and visualize breakdowns/trends.
- **Projects → Chats**: organize analyses into projects (with Owner/Editor/Viewer members). Each chat locks a data-filter scope, then you ask questions in natural language. An Anthropic-powered engine handles both:
  - **Quantitative** — writes guarded SQL, runs it read-only, and streams an answer with an inline chart/table.
  - **Qualitative** — semantic search over embedded transcripts (Voyage + Qdrant), reranked and answered with inline `[video_id]` citations and a Sources panel.

## Architecture

```
frontend/   React + Vite + TS, TanStack Query, Recharts   (port 5173)
backend/    FastAPI + SQLAlchemy                            (port 8000)
            ├─ app_rw user        → app_* tables (users, projects, chats, messages)
            └─ analytics_ro user  → v_metavideos view only (LLM SQL runs here)
```

Both the app tables and the read-only video view live in the same RDS database
(`clair-meta-db`). The LLM-generated SQL is constrained three ways: a restricted DB
user, a static SQL guard (`SELECT`-only, single statement, `v_metavideos` only), and
automatic wrapping in the chat's locked filter scope + a row limit.

## Setup

### 1. Database (run once, as an admin user on the RDS instance)

```bash
mysql -h <host> -u <admin> -p clair-meta-db < backend/sql/01_create_view.sql
mysql -h <host> -u <admin> -p clair-meta-db < backend/sql/02_create_users.sql   # edit passwords first
mysql -h <host> -u <admin> -p clair-meta-db < backend/sql/03_indexes.sql        # optional, recommended
```

### 2. Backend

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill in DB users/passwords + ANTHROPIC_API_KEY
uvicorn app.main:app --reload --port 8000
```

The app auto-creates the `app_*` tables on first boot. Health check: `GET /api/v1/health`.

### 3. Frontend

```bash
cd frontend
npm install
npm run dev      # http://localhost:5173 (proxies /api → :8000)
```

## Qualitative search (Phase 2)

Transcript embeddings power qualitative chat. Configure `VOYAGE_*` / `QDRANT_*` in
`.env`, then backfill a date scope (resumable, idempotent):

```bash
cd backend && source .venv/bin/activate
python -m scripts.embed_transcripts --year 2026
```

**Implemented and validated end-to-end.** The full 2026 backfill still needs to be run
on EC2 once Voyage rate limits are lifted — see `HANDOVER.pdf` (§12–§14) for status and
the exact runbook.

## Notes

- Must run where the RDS instance is reachable (the target EC2 in-VPC, or via VPN locally).
- See `HANDOVER.pdf` for a full technical handover: architecture, module map, status
  (done / in-progress / pending), known issues, and the backfill runbook.
