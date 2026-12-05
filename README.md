# RodicRAG — Project Document Assistant (RAG Chatbot)

A Retrieval-Augmented Generation (RAG) chatbot that answers road-construction engineers' questions **strictly from project PDFs** (contract conditions, technical specifications, quality manuals, amending circulars, and package-scoped meeting minutes). Every answer cites `[document, page]` with 1-click PDF bounding-box highlighting, enforces the **latest amended rule**, and guarantees **zero leakage** across contract packages.

## Quick Start (One Command)

```bash
cp .env.example .env   # optional; sensible local defaults work out of the box
docker compose up -d --build
```

On startup, `api` automatically applies Alembic migrations, seeds demo users/packages, and loads the 25 sample PDFs from `data/manifest.yaml`; `worker` indexes all PDFs (including 300 DPI OCR on scanned pages) using the pre-baked `BAAI/bge-small-en-v1.5` embedding model.

| Service | Port | Purpose |
|---|---|---|
| `web` | `http://localhost:5173` | React + TypeScript + `react-pdf` UI behind Nginx |
| `api` | `http://localhost:8000` | FastAPI REST + SSE streaming (`/health`, `/api/*`) |
| `worker` | — | Background PDF/OCR/embedding poller (`FOR UPDATE SKIP LOCKED`) |
| `db` | `localhost:5432` | PostgreSQL 16 + `pgvector` (vectors, `tsvector`, ACLs) |

### Single-container demo deployment

For a Render demo without shared file storage, set `RUN_INLINE_WORKER=true` on the API service. The API starts the queue worker in the same container so both processes can access `/app/uploads`; do not also deploy a separate worker service in this mode. Free instances use ephemeral storage, so uploaded PDFs are not durable across restarts.

## Seed Users (Password: `Demo@1234`)

All 4 starter accounts are seeded as `active` (`must_change_password=false`) by `backend/app/db/seed.py`. New users can also request access via **Create account** on the login page (`status=pending` until an admin approves their role/packages under **Admin -> Users**), or an admin can add users directly with a temporary password forced to change at first login.

| Email | Role | Status | Assigned Packages |
|---|---|---|---|
| `admin@demo.test` | `admin` | `active` | All (documents, feedback, stats, user approvals & management) |
| `eng1@demo.test` | `engineer` | `active` | `PKG-1` + `all` documents only |
| `eng2@demo.test` | `engineer` | `active` | `PKG-2` + `all` documents only |
| `head@demo.test` | `head_office` | `active` | All packages |

## LLM Configuration

Default model: **`gemini-3.5-flash-lite`** (configured in `.env.example` via `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`). When `LLM_API_KEY` is unset or left as the placeholder, the backend uses `MockLLMClient` so local development and automated tests run cleanly offline.
For Gemini 3.5 and newer models, the client omits the deprecated `temperature` parameter. Provider error messages are returned in chat when a request is rejected.

To plug in a **Gemini free-tier key**:
```env
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_API_KEY=<your-gemini-api-key>
LLM_MODEL=gemini-3.5-flash-lite
```

To use a **local Ollama model**:
```env
LLM_BASE_URL=http://host.docker.internal:11434/v1
LLM_API_KEY=ollama
LLM_MODEL=llama3.1:8b
```

## Architecture & Data Model

- **Architecture (`docs/02-architecture.md`):** Nginx (`web`) proxies `/api/*` with `proxy_buffering off` to FastAPI (`api`). Uploads queue into PostgreSQL `jobs` and are processed by `worker` using `PyMuPDF` + `Tesseract` + `BAAI/bge-small-en-v1.5`. Chat queries rewrite follow-ups, run SQL-guarded hybrid retrieval (`pgvector` cosine + `websearch_to_tsquery` + exact clause lookup), resolve active circular amendments, validate `[P#]` citations against DB rows, and stream SSE events (`token`, `citations`, `done`).
- **Data Model (`docs/04-data-model.md`):** 12 PostgreSQL tables (`users`, `packages`, `user_packages`, `documents`, `amendments`, `chunks`, `jobs`, `conversations`, `messages`, `feedback`, `query_log`, `audit_logs`), with `chunks.tsv` (GIN index) and `chunks.embedding vector(384)` (HNSW index).
- **Why This Stack (`docs/03-design-decisions.md`):** Keeping `pgvector` and package ACLs in one PostgreSQL database enforces `package_id` and `is_current` inside SQL `WHERE` across every search path; a Postgres `jobs` table eliminates Redis/Celery overhead; baking `BAAI/bge-small-en-v1.5` avoids runtime model downloads.
- **Assumptions & Security (`docs/10-assumptions-limits.md`):** Salted `bcrypt` passwords, expiring HS256 JWTs, PDF magic-byte + size validation, SQL-level access filters, prompt-injection data fencing, and 30 req/min chat rate limiting.

## Tests, Evaluation & Documentation

```bash
# POSIX (with GNU make)
make test
make eval
make docs-check

# Windows PowerShell (or any Docker host without make)
docker compose run --rm api pytest -v
docker compose run --rm api python -m eval.run_eval
python scripts/docs_check.py
```

- **Evaluation results (`docs/09-testing-eval.md`):** **100.0% Recall@5 (23/23)**, **100.0% Citation Hit Rate (23/23)**, **100.0% No-Answer Refusal (7/7)**, **0 Leaks** across the 30-question `eval/questions.yaml` suite.
- **Technical Documentation (`docs/`):** See [`docs/02-architecture.md`](docs/02-architecture.md), [`docs/04-data-model.md`](docs/04-data-model.md), [`docs/08-code-tour.md`](docs/08-code-tour.md), and [`docs/16-runbook.md`](docs/16-runbook.md).
