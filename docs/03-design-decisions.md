# Design Decisions

Each entry documents a concrete architectural choice already reflected in Phase 1 (`docker-compose.yml`, `backend/`, `worker/`, `frontend/`). Decisions for ingestion, retrieval, and answering will be added in Phases 2–4.

## 1. Backend Stack: Python 3.12 + FastAPI + SQLAlchemy 2

- **Decision:** Use Python 3.12, FastAPI, SQLAlchemy 2, and Alembic (`backend/app/main.py`, `backend/app/db/models.py`).
- **Alternatives rejected:** Node/Express or Go with a separate Python microservice for PDF/ML work.
- **Why:** PyMuPDF, Tesseract (`pytesseract`), and `sentence-transformers` are Python-native. Keeping API and worker in one Python codebase avoids cross-language serialization and lets `worker/` import `app.db.models` directly.
- **Trade-off:** Python's GIL limits CPU-bound concurrency inside one process; we isolate heavy PDF/OCR/embedding work in the separate `worker` container.
- **What would make me change it:** If API traffic scaled to thousands of concurrent requests per second with strict tail-latency SLAs, we could front or split stateless auth/routing while keeping Python workers.

## 2. Database: PostgreSQL 16 + `pgvector`

- **Decision:** Store relational metadata, full-text `tsvector` (GIN), and `vector(384)` embeddings (HNSW) in a single PostgreSQL 16 database (`pgvector/pgvector:pg16`, defined in `backend/alembic/versions/0001_initial_schema.py`).
- **Alternatives rejected:** Separate vector databases (Qdrant, Chroma, Pinecone) alongside SQLite or Postgres.
- **Why:** Security requires package ACL filtering **inside the retrieval SQL query itself** (`documents.is_current` + `package_id` + `role`). Keeping vectors and ACLs in one table avoids cross-store synchronization bugs and stale permissions.
- **Trade-off:** Postgres HNSW consumes RAM as chunk counts grow into millions, whereas for ~600–5,000 project pages it fits easily in memory.
- **What would make me change it:** Corpus growth past several million chunks where dedicated sharded vector search becomes necessary.

## 3. Background Queue: PostgreSQL `jobs` Table with `FOR UPDATE SKIP LOCKED`

- **Decision:** Poll a PostgreSQL `jobs` table from `worker/worker.py` (`claim_next_job()`) using `.with_for_update(skip_locked=True)`.
- **Alternatives rejected:** Celery + Redis / RabbitMQ.
- **Why:** Eliminates an extra broker container from `docker-compose.yml`, preserves transactional consistency between `documents` and `jobs`, and scales safely across multiple workers without double-claiming rows.
- **Trade-off:** Polling introduces up to `WORKER_POLL_SECONDS` (default 2s) latency before a queued job starts.
- **What would make me change it:** High-throughput sub-second job dispatch across dozens of queues, where `LISTEN/NOTIFY` or Redis Streams would reduce idle polling.

## 4. Password Hashing & Auth: Direct `bcrypt` + HS256 JWT

- **Decision:** Hash passwords directly with `bcrypt` and issue stateless `HS256` JWTs via `PyJWT` (`backend/app/core/security.py`).
- **Alternatives rejected:** `passlib` (deprecated / compatibility issues on modern `bcrypt` 4.x + Python 3.12) and server-side cookie sessions.
- **Why:** Direct `bcrypt` has zero wrapper breakage on Python 3.12; JWTs work cleanly for both `fetch()` calls in React and automated `pytest`/`eval` API clients.
- **Trade-off:** Stateless JWTs remain valid until `exp` even if a user's role changes (mitigated by short expiry `JWT_EXPIRE_MINUTES=480` and loading the current `User` row from DB on every request in `get_current_user()`).
- **What would make me change it:** Requirement for instant token revocation across devices, which would add a token-version column or refresh-token store.

## 5. Frontend Delivery: Multi-Stage Vite Build + Nginx Reverse Proxy

- **Decision:** Build the React + TypeScript bundle with Vite and serve it via Nginx (`frontend/Dockerfile`, `frontend/nginx.conf`), proxying `/api/` and `/health` to `api:8000`.
- **Alternatives rejected:** Running the Vite dev server inside production Compose or serving frontend from a separate origin without proxy.
- **Why:** Same-origin `/api/*` eliminates CORS preflight friction in browsers, `proxy_buffering off` prepares Nginx for SSE streaming in Phase 4, and the static Nginx image is small and reliable.
- **Trade-off:** Requires rebuilding the `web` image after frontend edits in Docker (developers can still run `npm run dev` locally via `frontend/vite.config.ts`).
- **What would make me change it:** Active frontend hot-reload inside Docker during rapid UI iteration, where a dev profile override can mount `frontend/src`.

## 6. Embedding Model: `BAAI/bge-small-en-v1.5` Baked at Build Time

- **Decision:** Embed chunks and queries into 384-dimensional unit vectors using `BAAI/bge-small-en-v1.5` via `sentence-transformers` (`backend/app/ingestion/embedder.py`), downloaded into `/opt/hf_cache` during `docker compose build`.
- **Alternatives rejected:** External embedding API calls (OpenAI/Gemini) or larger 1024-d models downloaded at container runtime.
- **Why:** Baking the 384-d model makes ingestion and retrieval offline-capable after build, eliminates external embedding API latency/cost, and avoids runtime HuggingFace download failures on startup.
- **Trade-off:** Increases Docker image size (~1 GB with CPU PyTorch), mitigated by using CPU-only PyTorch wheels (`download.pytorch.org/whl/cpu`) and `FakeEmbedder` for millisecond unit tests.
- **What would make me change it:** Multilingual Hindi embeddings (`bge-m3`) if native Hindi retrieval (without LLM query translation) became mandatory.

## 7. Chunking Strategy: Clause-Boundary Flush + Single-Chunk `Row:` Tables

- **Decision:** Target 300–500 tokens with 50-token overlap within a clause, flush immediately without overlap at any clause heading (`^\d+(\.\d+)+`), and serialize each table into one `Chunk` with `Cols:` and `Row: col=val` lines (`backend/app/ingestion/chunker.py`).
- **Alternatives rejected:** Fixed 500-character sliding windows across headings and splitting large tables mid-row.
- **Why:** Road contracts and specs organize rules strictly by numbered clauses (`4.12.3`). Mixing two clauses in one chunk confuses citation and amendment resolution; splitting tables loses column headers on subsequent chunks.
- **Trade-off:** Very short clauses produce smaller chunks, which is desirable for exact clause lookup and precise PDF highlighting.
- **What would make me change it:** Multi-page 200-row schedules that exceed LLM context, where Variant B (`parent_chunk_id` per-row child chunks) splits rows cleanly.

## 8. Document Replacement Strategy: Index-Before-Swap Atomic Transaction

- **Decision:** Upload version N+1 as `status='queued', is_current=False`; only after extraction, chunking, and embedding succeed does `process_document()` (`backend/app/ingestion/pipeline.py`) delete old chunks, flip old `is_current=False`, insert new chunks, and set new `is_current=True` in one transaction.
- **Alternatives rejected:** Deleting old chunks immediately at upload time or keeping multiple `is_current=True` versions.
- **Why:** If a corrupt PDF fails during indexing, the previous valid version remains live with zero downtime; once the swap commits, old text is physically gone from `chunks`.
- **Trade-off:** Requires enough disk space to temporarily store both PDF versions on disk.
- **What would make me change it:** Legal/audit requirements to search historical document versions directly via `as_on_date`, where soft-archiving chunks with `valid_from/valid_to` would replace physical deletion.

## 9. Retrieval Strategy: Hybrid RRF (`k=60`) + Exact Clause Fast-Path

- **Decision:** Combine `pgvector` cosine distance and PostgreSQL `websearch_to_tsquery` via Reciprocal Rank Fusion (`k=60`), and prepend exact `clause_no` matches (`backend/app/retrieval/search.py`).
- **Alternatives rejected:** Pure dense vector search, or linear weighted sum of raw cosine similarity and `ts_rank_cd`.
- **Why:** Raw cosine similarity (`[0, 1]`) and `ts_rank_cd` (unbounded) live on incompatible scales; RRF blends ranks cleanly without calibration magic numbers. Exact clause lookup guarantees `clause 13.3` always surfaces first even when dense embeddings dilute numbers.
- **Trade-off:** Pure RRF rank-1 from vector search always yields `1/61 ≈ 0.0164`, so the no-answer confidence gate must inspect `best_vector_sim` alongside keyword/clause hits rather than RRF score alone.
- **What would make me change it:** Adding a local cross-encoder reranker if a very large corpus (>50,000 chunks) produced ambiguous top-20 candidates.

## 10. Access Filter Placement: Inside SQL `WHERE` of Every Query

- **Decision:** Every vector, keyword, exact-clause, and file-download query applies `chunk_access_filter()` or `document_access_filter()` (`backend/app/core/access.py`) inside SQL `WHERE` (`backend/app/retrieval/search.py`, `backend/app/api/documents.py`).
- **Alternatives rejected:** Filtering top-K results in Python after retrieval, or hiding restricted citations in the UI.
- **Why:** Post-filtering lets restricted passages consume top-K slots (degrading recall for permitted docs) and violates zero-leak defense in depth.
- **Trade-off:** Requires keeping `package_id` and `is_current` synchronized on both `documents` and `chunks` inside atomic ingestion transactions.
- **What would make me change it:** Per-section ACLs within a single PDF, which would move `package_id` granularity strictly to `chunks` / `sections`.

## 11. Amendment Resolution: Bidirectional Lookup with `SUPERSEDED` Tagging

- **Decision:** Keep original clauses and circulars in `chunks` linked via `amendments`, and resolve active amendments at query time in `resolve_amendments()` (`backend/app/answering/amendments.py`) filtered by `effective_date <= (as_on or today)`.
- **Alternatives rejected:** Overwriting the original specification chunk text in place when a circular is uploaded.
- **Why:** Overwriting destroys `as_on_date` historical queries (Variant C), breaks the requirement to cite *both* the original clause and the circular while explaining what changed, and makes retracting/replacing a circular error-prone.
- **Trade-off:** Retrieval must run a quick secondary lookup on `amendments` and inject extra context tokens into the prompt.
- **What would make me change it:** Thousands of cascading multi-hop amendments per clause, where pre-materialized effective-date chains would save query-time joins.

## 12. Citation Validation: Label-Only LLM Output (`[P#]`) Resolved from Database

- **Decision:** Prompt the LLM with passage IDs `[P1]..[Pn]` and require `[P#]` markers; `validate_and_resolve_citations()` (`backend/app/answering/citations.py`) strips unknown markers (`[P9]`), flags uncited sentences, and populates `title`, `page`, and `bboxes` solely from database records.
- **Alternatives rejected:** Letting the LLM write `[Contract Conditions, p. 12]` free-text citations.
- **Why:** Free-text citations frequently hallucinate page numbers and lack bounding-box coordinates needed for 1-click PDF highlighting.
- **Trade-off:** Strict sentence flagging may append `[citation missing]` if an LLM writes a transition sentence without a `[P#]` marker.
- **What would make me change it:** Fine-tuned citation models returning structured JSON spans with character offsets.

## 13. Account Provisioning: Open Signup vs Admin Approval

- **Decision:** Require explicit admin approval for self-signup (`role='engineer'`, `status='pending'`), ignore client-supplied `role`/`packages` on signup, allow admin direct user creation with `must_change_password=True`, verify `status='active'` on every request in `get_current_user()`, and log all transitions in `audit_logs`.
- **Alternatives rejected:** Immediate open signup with instant `active` status (or letting users pick their package at signup), or checking user status only at `/login`.
- **Why:** Road contract documents and package meeting minutes are commercially sensitive; open signup would leak `"all"` documents to unvetted signups, and login-only status checks would let a disabled user's 8-hour JWT keep working until expiry.
- **Trade-off:** Adds one SQL `users` lookup per authenticated request (already needed by `get_current_user()`) and an admin approval step before new engineers can log in.
- **What would make me change it:** Enterprise SSO (OIDC/SAML) where an identity provider already assigns verified roles and package claims.

## Self-check

1. Why did we reject a separate vector database like Qdrant or Chroma?
2. Why did we use `bcrypt` directly instead of `passlib`?
3. How does `get_current_user()` mitigate stale permissions in stateless JWTs?
4. What would make us switch away from polling `jobs` every 2 seconds?
5. Why does `worker/` live inside the same Python dependency tree as `backend/`?

Hands-on exercises:

1. **Test `SKIP LOCKED` semantics conceptually:** Look at `claim_next_job()` in `worker/worker.py` and trace what happens if two worker containers run that query at the exact same millisecond.
   *Expected result:* Worker 1 locks row 1; Worker 2 skips row 1 immediately (`skip_locked=True`) and locks row 2 (or returns `None` if no other queued job exists).
2. **Inspect `JWT_EXPIRE_MINUTES`:** Change `JWT_EXPIRE_MINUTES` in a test or inspect `create_access_token()` in `backend/app/core/security.py` to see how expiration is encoded.
   *Expected result:* `exp` is set to `datetime.now(UTC) + timedelta(minutes=settings.jwt_expire_minutes)`.
