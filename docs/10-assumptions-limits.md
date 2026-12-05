# Assumptions, Limitations & Security Measures

This file logs design assumptions, current system limitations, and implemented security controls.

## Build & Design Assumptions

1. **Frontend host port (`5173`):** `docker-compose.yml` publishes `web` on `localhost:5173` (Nginx serving the built Vite bundle and proxying `/api/` and `/health` to `api:8000`), matching Vite's standard port.
2. **Compose defaults for clean clones:** `docker-compose.yml` provides local-development fallback values for `DATABASE_URL`, `JWT_SECRET`, and Postgres credentials so `docker compose up` succeeds immediately from a clean clone without manually copying `.env.example` to `.env`. Production deployments must override `JWT_SECRET` and DB credentials via `.env`.
3. **Windows host without GNU `make`:** `Makefile` is provided for Linux/macOS/Git-Bash environments; on Windows PowerShell without `make`, equivalent `docker compose run --rm api pytest -v` and `python scripts/docs_check.py` commands are documented in `README.md` and `docs/09-testing-eval.md`.
4. **Auto-migration and seeding on API boot:** `backend/Dockerfile` runs `alembic upgrade head && python -m app.db.seed` before launching `uvicorn`, ensuring `db` tables and the 4 seed accounts exist automatically on `docker compose up`. `worker` waits for `api` health so it never polls before migrations finish.
5. **Phase 1 worker behavior:** If a job was manually queued before ingestion handlers were attached, `worker/worker.py` marks invalid jobs `failed` with a clear message rather than dropping them silently.
6. **Full core schema in initial migration:** All 11 initial tables are created in `0001_initial_schema.py` (with `0002_conv_deleted_at.py` and `0003_user_mgmt_audit.py` adding conversation soft delete and user lifecycle/audit columns) so `worker` and `admin/status` run against the real schema from the start.

7. **Replacement failure leaves previous version live:** When an admin uploads version N+1 of a document and indexing fails (e.g., corrupt PDF), version N remains `is_current=True` with its chunks intact, while version N+1 records `status='failed'` and a readable `fail_reason`.
8. **Circular replacement carries over amendment targets:** If a `circular` is replaced without specifying new `target_doc_group_id`/`target_clause` form fields, `replace_document()` copies the prior version's `Amendment` target mapping onto the new version with the updated `effective_date`.
9. **OCR trigger threshold (`< 15` chars):** Pages yielding fewer than 15 non-whitespace digital characters (from prose + tables) are rendered at 300 DPI and passed to Tesseract OCR.
10. **Token estimation:** `count_tokens()` counts regex word/punctuation tokens deterministically without requiring a model-specific tokenizer download at chunking time.
11. **Sample dataset corpus:** Until live project PDFs are loaded, `scripts/generate_sample_data.py` generates 25 domain-authentic sample PDFs matching all project document categories (contract conditions, technical specs with clauses, quality manual tables, 6 amending circulars, 8 sets of package-scoped/global minutes, and 2 image-only scanned pages). Real PDFs can be swapped in by replacing `data/sample_pdfs/` and editing `data/manifest.yaml` only.

12. **Follow-up retrieval context before Phase 4 LLM rewrite:** In Phase 3 unit testing (`test_eval_questions_recall_at_5_and_zero_leaks`), follow-up questions prepend the prior turn directly; Phase 4 replaces this with LLM-based standalone query rewriting.
13. **Exact clause matching pattern:** `extract_clause_numbers()` matches dotted clause identifiers (`\d+(\.\d+)+`, such as `13.3` or `4.12.3`); single-level integers (like `"section 4"`) use hybrid vector + full-text search so general numbers like `"14 days"` do not falsely trigger exact clause lookup.

14. **Offline MockLLM fallback when `LLM_API_KEY` is unset/placeholder:** When `LLM_API_KEY` is empty or `"your-api-key-here"`, `get_llm_client()` returns `MockLLMClient` so local development, unit tests, and CI run offline without crashing; plugging a real key switches seamlessly to `OpenAICompatibleLLM`.
15. **Process-local chat rate limiter:** `_enforce_chat_rate_limit()` uses an in-memory per-user sliding window (`30 req/min`); multi-replica production deployments would swap this to Redis.

16. **Live upload status polling (3s interval):** `DocumentsPanel.tsx` polls `/api/admin/documents` every 3 seconds whenever any document has status `queued` or `processing`, and stops polling automatically once all documents settle to `ready` or `failed`.
17. **Local PDF.js worker bundling:** `PdfViewerPane.tsx` imports `pdf.worker.min.mjs?url` directly from `pdfjs-dist` so PDF rendering and citation highlighting work completely offline without external CDN calls.
18. **Conversation soft delete (`conversations.deleted_at`):** `DELETE /api/conversations/{id}` and `DELETE /api/conversations` set `deleted_at = now()` instead of hard-deleting `conversations` rows while keeping admin `feedback` and `query_log` audit views intact.
19. **Approval-based user signup (`users.status`):** Self-signup (`POST /api/auth/signup`) creates `role='engineer'`, `status='pending'`, and ignores any submitted `role`/`packages` fields so external actors cannot self-grant project access. Accounts stay blocked (`403` `"Your account is waiting for admin approval."` on login; `401` on JWT checks; `WHERE false` in `document_access_filter()`/`chunk_access_filter()`/`search()`) until an admin explicitly approves them with a role and packages. Admins can also provision active accounts directly with `must_change_password=True` and audit every lifecycle transition in `audit_logs`.

## Security Measures (Phases 1–5)

- **Password hashing:** Salted `bcrypt` via `hash_password()` / `verify_password()` (`backend/app/core/security.py`); password hashes are never returned in `UserOut`.
- **JWT expiry & validation:** `HS256` tokens include `iat` and `exp` (`JWT_EXPIRE_MINUTES=480`); `get_current_user()` verifies signature, expiry, and live user existence in PostgreSQL.
- **Role-based access control:** `require_role("admin")` enforces HTTP `403` for `engineer` and `head_office` accounts on admin routes, upload, and replace endpoints.
- **Upload & path validation:** `POST /api/documents/upload` and `replace` enforce `.pdf` extension, `<= 50 MB` limit, `%PDF-` magic header in the first 1024 bytes, sanitized filenames, and resolved path containment inside `UPLOAD_DIR`.
- **PDF download ACL:** `GET /api/documents/{id}/file` applies `document_access_filter()` and returns `404` on restricted documents without revealing their existence.
- **SQL-level retrieval ACL:** `chunk_access_filter()` (`backend/app/core/access.py`) runs inside the SQL `WHERE` clause of every vector, keyword, and exact-clause query in `search()` (`backend/app/retrieval/search.py`); no code path filters restricted chunks post-retrieval.
- **Prompt-injection guard & grounded citations:** `<passages>` are explicitly marked untrusted data; `validate_and_resolve_citations()` strips fabricated `[P#]` labels and resolves all document/page/bbox metadata from PostgreSQL.
- **Conversation & feedback isolation:** `/api/conversations`, `/api/conversations/{id}` (`GET` and `DELETE`), and `/api/messages/{id}/feedback` filter strictly by `Conversation.user_id == current_user.id` and `Conversation.deleted_at IS NULL`, returning `404` otherwise.
- **Active-account & temporary-password enforcement:** `get_current_user()` checks `user.status == 'active'` on every request (`401` otherwise, immediately revoking disabled users' JWTs), blocks `must_change_password=True` users from every route except `POST /api/auth/change-password` (`403`), and guards the last active admin against self-disable or demotion (`400`).
- **Signup abuse & enumeration protection:** `POST /api/auth/signup` enforces 5 requests/minute per IP (`429`), password complexity (`>= 8` chars, letter + digit), and a generic `400` error on duplicate case-insensitive emails.
- **Chat rate limit:** `POST /api/chat` enforces 30 requests/minute per user (`429 Too Many Requests`).
- **Restricted CORS:** `CORSMiddleware` restricts origins to `CORS_ORIGINS` (default `http://localhost:5173,http://localhost:3000`).
- **No secrets in repo:** `.gitignore` excludes `.env`; `.env.example` contains placeholders only.

## Known Limitations (Final Deliverable)

- **Process-local rate limiting:** `_enforce_chat_rate_limit()` stores per-user timestamps in memory; horizontal API scaling requires moving the sliding window to Redis.
- **Hindi translation dependency:** `rewrite_query()` relies on the configured OpenAI-compatible LLM (`LLM_API_KEY`) to translate Devanagari queries into English; offline `MockLLMClient` handles English follow-ups deterministically.
- **Full-corpus historical replace:** Replacing a document deletes old chunks to guarantee zero old-version leaks; historical `as_on_date` queries operate across active documents and `amendments` effective dates.

## Self-check

1. Why does `docker-compose.yml` include fallback environment values instead of requiring a manual `.env` copy first?
2. How does approval-based signup prevent newly registered users from reading project documents before verification?
3. Why does `worker` depend on `api` being healthy in addition to `db`?
4. How does `backend/app/api/auth.py` ensure password hashes never leak in login responses?
5. Which security measures are deferred to Phases 2 and 4 because their endpoints do not exist yet?

Hands-on exercises:

1. **Check `.env` exclusion from Git:** Run `git status --ignored` after creating a test `.env` file.
   *Expected result:* `.env` appears under ignored files and is never staged by `git add`.
2. **Verify CORS headers on `/health`:** Send an `OPTIONS` or `GET` request with `Origin: http://evil.example` vs `Origin: http://localhost:5173`.
   *Expected result:* Only `http://localhost:5173` receives `Access-Control-Allow-Origin`.
