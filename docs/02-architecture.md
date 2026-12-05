# Architecture

**RodicRAG** runs as four Docker Compose services sharing one PostgreSQL 16 database (`pgvector`) and one shared uploads volume.

## Service Topology

```mermaid
flowchart LR
    Browser["Browser (User / Admin)"] -->|HTTP :5173| Web["web (Nginx + React/Vite)"]
    Web -->|/health, /api/*| Api["api (FastAPI + Uvicorn :8000)"]
    Api -->|SQLAlchemy 2 + pgvector| Db[("db (PostgreSQL 16 + pgvector :5432)")]
    Worker["worker (Python Job Poller)"] -->|FOR UPDATE SKIP LOCKED| Db
    Api -.->|shared volume| Uploads[("uploads/")]
    Worker -.->|shared volume| Uploads
```

- **`db` (`pgvector/pgvector:pg16`):** Stores users, packages, document metadata, amendments, chunks (with `tsvector` + `vector(384)`), background jobs, conversations, feedback, and query logs.
- **`api` (`backend/Dockerfile`):** Runs Alembic migrations (`alembic upgrade head`) and idempotent seeding (`app.db.seed`) on startup, then serves FastAPI on port `8000`.
- **`worker` (`worker/Dockerfile`):** Reuses backend config/models and polls the `jobs` table via `claim_next_job()` using `SELECT ... FOR UPDATE SKIP LOCKED`.
- **`web` (`frontend/Dockerfile`):** Multi-stage Node build + Nginx serving the React/TypeScript app on port `5173` and proxying `/api/*` and `/health` to `api:8000` with `proxy_buffering off` for upcoming SSE streams.

## Traced Flow (a): Upload -> Indexing -> Ready

1. Admin submits a PDF and metadata (`doc_type`, `issue_date`, `effective_date`, `package_code`, and optional circular target fields) to `POST /api/documents/upload` or `POST /api/documents/{doc_group_id}/replace`.
2. `backend/app/api/documents.py` (`upload_document()` / `replace_document()`) verifies `require_role("admin")`, calls `_save_validated_pdf()` to enforce `.pdf` extension, size `<= 50 MB`, and `%PDF-` magic bytes, then inserts a `Document` (`status="queued"`, `is_current=False`), optional `Amendment`, and `Job` (`status="queued"`).
3. `worker/worker.py` (`claim_next_job()`) claims one queued job with `SELECT ... FOR UPDATE SKIP LOCKED` and calls `process_document()` in `backend/app/ingestion/pipeline.py`.
4. `extract_document()` in `backend/app/ingestion/pdf_extractor.py` extracts tables (`page.find_tables()`), digital text blocks, and runs 300 DPI Tesseract OCR (`_ocr_page()`) on scanned pages, scaling word boxes to PDF points.
5. `build_chunks()` in `backend/app/ingestion/chunker.py` keeps each table in one `Row:`-formatted chunk and splits prose into 300–500 token chunks with 50-token overlap while never crossing clause headings.
6. `SentenceTransformerEmbedder.embed_texts()` encodes chunks using `BAAI/bge-small-en-v1.5` (384 dims).
7. Inside one atomic transaction, `process_document()` deletes any prior active version's chunks for the same `doc_group_id`, sets old `is_current=False`, inserts new `Chunk` rows (`is_current=True`), and marks `document.status="ready"` (`is_current=True`) and `job.status="done"`.

## Traced Flow (b): Question -> Cited SSE Answer

1. User sends `POST /api/chat` (`question`, optional `conversation_id`, optional `as_on_date`).
2. `backend/app/api/chat.py` (`chat_stream()`) checks `_enforce_chat_rate_limit()` and verifies conversation ownership (`Conversation.user_id == current_user.id`), then streams `stream_chat_answer()` (`backend/app/answering/service.py`).
3. `rewrite_query()` in `backend/app/answering/rewriter.py` rewrites follow-ups using the last 4 turns (or translates Hindi queries to English).
4. `search()` in `backend/app/retrieval/search.py` runs SQL-guarded vector + full-text RRF (`k=60`) + exact clause lookup (`chunk_access_filter()`).
5. `resolve_amendments()` in `backend/app/answering/amendments.py` pulls in active circulars (latest `effective_date` wins) or original clauses and marks superseded passages.
6. If `_is_below_threshold()` triggers or the LLM emits `NOT_FOUND`, the service emits `"I could not find this in the documents."` with closest access-filtered passages.
7. Otherwise `OpenAICompatibleLLM` (or `MockLLMClient` when no key is set) streams tokens over SSE, filtering invalid `[P#]` brackets in real time; `validate_and_resolve_citations()` resolves `[P#]` labels from DB metadata, persists `Message` + `QueryLog`, and emits `event: citations` and `event: done`.

## Phase 1 Traced Flow: Login & Role-Checked Endpoint

1. User submits email and password in `frontend/src/App.tsx` (`handleLogin`), which sends `POST /api/auth/login` through Nginx to `api`.
2. `backend/app/api/auth.py` (`login()`) looks up `User` by normalized email and calls `verify_password()` in `backend/app/core/security.py` using `bcrypt`.
3. On success, `create_access_token()` signs an `HS256` JWT containing `sub`, `email`, `role`, `iat`, and `exp`.
4. Subsequent requests (such as `GET /api/admin/status`) pass `Authorization: Bearer <token>`.
5. `backend/app/api/deps.py` (`get_current_user()`) decodes the JWT via `decode_access_token()`, loads the `User`, and `require_role("admin")` rejects non-admin callers with `403 Forbidden`.
6. When authorized, `backend/app/api/admin.py` (`admin_status()`) queries PostgreSQL counts and returns JSON.

> [!NOTE]
> Frontend chat, citation PDF highlight viewer, and admin dashboards are built in Phase 5.

## Self-check

1. Why does the `worker` service wait for `api` to become healthy in `docker-compose.yml`?
2. Why does `frontend/nginx.conf` set `proxy_buffering off` on `/api/`?
3. Which function signs the JWT at login, and which dependency validates it on protected routes?
4. How does `api` ensure database tables and seed users exist without manual commands on `docker compose up`?
5. Why do `api` and `worker` share a named Docker volume (`uploads`)?

Hands-on exercises:

1. **Inspect running containers:** Run `docker compose ps` after `docker compose up -d --build`.
   *Expected result:* All 4 services (`db`, `api`, `worker`, `web`) show status `Up` (with `db` and `api` `healthy`).
2. **Trace `/health` from outside the container:** Call `curl http://localhost:5173/health` (through Nginx) and `curl http://localhost:8000/health` (directly to FastAPI).
   *Expected result:* Both return HTTP `200` and `{"status":"ok"}`.
