# Code Tour

Folder-by-folder walkthrough of the files and functions currently implemented in the repository (Phase 1). This document grows alongside Phases 2–6 and is checked automatically by `scripts/docs_check.py`.

## Repository Root

- `docker-compose.yml` — Orchestrates the four services (`db`, `api`, `worker`, `web`), healthchecks, and shared volumes (`pgdata`, `uploads`).
- `Makefile` — Shortcuts for `up`, `down`, `logs`, `test`, `eval`, and `docs-check`.
- `.env.example` — Lists all required runtime environment variables (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `DATABASE_URL`, `JWT_SECRET`, `EMBED_MODEL`, `PRICE_IN_PER_1K`, `PRICE_OUT_PER_1K`).

## `backend/app/core/`

- `backend/app/core/access.py`: `is_user_active()`, `document_access_filter()`, and `chunk_access_filter()` construct the single SQLAlchemy `WHERE` filter enforcing active status, `is_current`, and `package_id`/`role` visibility.
- `backend/app/core/config.py`: `Settings` and `get_settings()` load typed configuration from `.env` and environment variables once via `@lru_cache`.
- `backend/app/core/security.py`: `hash_password()` and `verify_password()` wrap `bcrypt`; `create_access_token()` and `decode_access_token()` issue and validate `HS256` JWTs with expiration.

## `backend/app/db/`

- `backend/app/db/base.py`: `Base` defines the SQLAlchemy 2 declarative base class.
- `backend/app/db/session.py`: `get_db()` yields a per-request SQLAlchemy `Session` from `SessionLocal` and closes it cleanly.
- `backend/app/db/models.py`: Defines the 12 ORM models (`User`, `Package`, `UserPackage`, `Document`, `Amendment`, `Chunk`, `Job`, `Conversation`, `Message`, `Feedback`, `QueryLog`, `AuditLog`).
- `backend/app/db/seed.py`: `seed_initial_data()` idempotently creates `PKG-1`, `PKG-2`, and the 4 active demo accounts (`admin@demo.test`, `eng1@demo.test`, `eng2@demo.test`, `head@demo.test`) with password `Demo@1234`.
- `backend/alembic/versions/0001_initial_schema.py`, `0002_add_conversations_deleted_at.py`, and `0003_user_mgmt_audit.py`: `upgrade()` enables `vector`, creates all tables/indexes, adds `conversations.deleted_at`, and adds `users` lifecycle columns plus `audit_logs`.

## `backend/app/api/` & `backend/app/main.py`

- `backend/app/api/deps.py`: `get_current_user()` verifies the Bearer JWT, enforces `user.status == "active"`, and blocks `must_change_password` callers from everything except `/api/auth/change-password`; `require_role()` enforces HTTP `403` when a caller lacks an allowed role.
- `backend/app/api/health.py`: `health_check()` serves `GET /health` by running `SELECT 1` against PostgreSQL.
- `backend/app/api/auth.py`: `signup()` (`POST /api/auth/signup`, 5/min IP limit), `login()`, `change_password()`, and `get_me()` handle pending registration, active login, forced password changes, and user profile lookup.
- `backend/app/api/user_helpers.py`: `serialize_user()`, `validate_password_strength()`, and `record_audit()` share validation and audit-log helpers.
- `backend/app/api/admin.py`: `admin_status()`, `list_packages()`, `list_users()`, `create_user()`, `update_user()`, `approve_user()`, and `reset_user_password()` provide admin-only system counts and user lifecycle CRUD.
- `backend/app/api/documents.py`: `upload_document()`, `replace_document()`, `list_visible_documents()`, `list_all_documents_admin()`, `get_document_status()`, and `download_document_pdf()` handle validated PDF uploads, replacements, status checks, and access-gated PDF downloads.
- `backend/app/api/search.py`: `search_documents()` exposes `GET /api/search` for authenticated hybrid search inspection.
- `backend/app/api/chat.py`: `chat_stream()`, `list_conversations()`, `get_conversation()`, `delete_conversation()`, `clear_conversations()`, `submit_feedback()`, `list_feedback_admin()`, and `get_admin_stats()` serve SSE chat (with rate limiting), soft-deletable conversation history, thumbs feedback, and `query_log` metrics.
- `backend/app/main.py`: `create_app()` builds the FastAPI application, configures restricted CORS origins, and mounts routers.

## `backend/app/answering/`

- `backend/app/answering/llm.py`: `OpenAICompatibleLLM`, `MockLLMClient`, and `get_llm_client()` handle OpenAI-compatible completions and offline deterministic testing.
- `backend/app/answering/rewriter.py`: `rewrite_query()` and `is_hindi_query()` rewrite follow-ups over the last 4 turns and detect Hindi queries.
- `backend/app/answering/amendments.py`: `resolve_amendments()` implements bidirectional SQL-guarded circular/clause resolution with latest `effective_date` winning.
- `backend/app/answering/prompts.py`: `build_answer_messages()` formats `[P#]` passages with prompt-injection and `NOT_FOUND` rules.
- `backend/app/answering/citations.py`: `validate_and_resolve_citations()` rejects unknown `[P#]` labels, flags uncited sentences, and resolves DB metadata.
- `backend/app/answering/service.py`: `stream_chat_answer()` and `answer_question_sync()` orchestrate the full RAG pipeline and persist `Message` and `QueryLog`.

## `backend/app/retrieval/`

- `backend/app/retrieval/search.py`: `search()` executes SQL-guarded `pgvector` cosine search, PostgreSQL `websearch_to_tsquery` keyword search, Reciprocal Rank Fusion (`k=60`), `as_on` date filtering, and exact clause lookup (`extract_clause_numbers()`).

## `backend/app/ingestion/`

- `backend/app/ingestion/pdf_extractor.py`: `extract_document()` extracts per-page tables (`find_tables()`), text blocks, and 300 DPI Tesseract OCR (`_ocr_page()`) scaled to PDF coordinates.
- `backend/app/ingestion/chunker.py`: `build_chunks()`, `detect_clause_heading()`, and `format_table_chunk()` split prose into 300–500 token chunks without crossing clause headings and keep each table in one `Row:`-formatted chunk.
- `backend/app/ingestion/embedder.py`: `SentenceTransformerEmbedder`, `FakeEmbedder`, and `get_embedder()` provide 384-d unit embeddings.
- `backend/app/ingestion/pipeline.py`: `process_document()` orchestrates extraction, chunking, embedding, and atomic version replacement inside one DB transaction.
- `backend/app/ingestion/loader.py`: `load_manifest_if_needed()` idempotently loads `data/manifest.yaml` sample documents, amendments, and queued jobs on startup.

## `worker/`

- `worker/worker.py`: `claim_next_job()` locks one `queued` job using `SELECT ... FOR UPDATE SKIP LOCKED`; `run_worker_loop()` runs `process_document()` cleanly until `SIGTERM`/`SIGINT`.

## `frontend/src/`

- `frontend/src/main.tsx` and `frontend/src/App.tsx` — Root React shell with login form, role-gated navigation (`Chat`, `Documents`, `Feedback`, `Stats & Cost`), and split-pane PDF viewer.
- `frontend/src/types.ts` and `frontend/src/api.ts` — TypeScript API interfaces and `streamChat()` SSE `ReadableStream` parser.
- `frontend/src/components/ChatPanel.tsx` and `frontend/src/components/MarkdownAnswer.tsx` — Streaming chat UI using `react-markdown` + `remark-gfm` + `remark-math` + `rehype-katex` with inline `[P#]` citation chips, normalized/stream-guarded `$...$` / `$$...$$` equations, horizontally scrollable tables and display formulas, sanitized HTML (`skipHtml`), distinct no-answer/closest-passage styling, `as_on` date picker, and thumbs feedback.
- `frontend/src/components/PdfViewerPane.tsx` — `react-pdf` viewer fetching `/api/documents/{id}/file` as an authenticated `Blob` (with loading spinner, explicit `401` error + Retry button, and scaled highlight overlays), using `frontend/src/pdfWorker.ts` to configure `pdfjs.GlobalWorkerOptions.workerSrc` once.
- `frontend/tests/pdf_viewer.mjs`, `frontend/tests/documents_refresh.mjs`, `frontend/tests/markdown_chat.mjs`, `frontend/tests/chat_delete.mjs`, `frontend/tests/responsive_screenshots.mjs`, `frontend/tests/katex_math.mjs`, and `frontend/tests/user_mgmt.mjs` — Playwright checks verifying PDF viewing, citation highlights, Refresh/polling, Markdown + KaTeX math, conversation delete, 360–1440px responsiveness, and signup/approval/user-management flows.
- `frontend/src/components/DocumentsPanel.tsx` — Document list with `Refresh` spinner/disabled state, `cache: "no-store"` fetching, 3s live auto-polling (`queued`/`processing` -> `ready`/`failed` with `fail_reason`), admin upload form, and replace flow.
- `frontend/src/components/AdminPanels.tsx` and `frontend/src/components/AdminUsersPanel.tsx` — Admin `FeedbackPanel`, `StatsPanel`, and `AdminUsersPanel` (Pending/Active/Disabled tabs, approval, add user, edit, password reset).
- `frontend/nginx.conf` — Serves the built Vite bundle and proxies `/api/` and `/health` to `api:8000`.

## `backend/tests/` & `scripts/`

- `backend/tests/conftest.py`: `ensure_seeded_db()` and `client()` provide seeded PostgreSQL state and a FastAPI `TestClient`.
- `backend/tests/test_health.py`: `test_health_returns_200()` verifies `/health`.
- `backend/tests/test_auth.py`: `test_seed_users_can_login_and_fetch_me()`, `test_engineer_and_head_office_forbidden_from_admin_endpoints()`, `test_signup_pending_ignores_role_and_packages_and_enforces_access_after_approval()`, `test_disabled_user_jwt_rejected_and_engineer_forbidden_from_admin_users()`, and `test_last_active_admin_cannot_be_disabled_or_demoted_and_signup_rate_limit()` verify login, RBAC, signup/approval, JWT revocation, forced password changes, and audit logs.
- `backend/tests/test_ingestion.py`: `test_chunker_preserves_table_in_one_chunk_and_extracts_clauses()`, `test_ocr_extracts_text_and_scaled_bboxes_from_scanned_page()`, `test_upload_corrupt_pdf_marks_failed_with_readable_reason()`, `test_circular_upload_creates_amendment_and_atomic_replace_removes_old_chunks()`, and `test_pdf_file_endpoint_enforces_package_access()` verify Phase 2 ingestion rules.
- `backend/tests/test_retrieval.py`: `test_access_filter_blocks_pkg2_on_all_three_paths()`, `test_exact_clause_lookup_placed_first_and_as_on_date_filters()`, and `test_eval_questions_recall_at_5_and_zero_leaks()` verify SQL access control and `recall@5 >= 90%`.
- `backend/tests/test_answering.py`: `test_amendment_before_after_effective_date_latest_wins_and_circular_pulls_original()`, `test_citation_validator_rejects_fabricated_p9_and_flags_uncited()`, `test_followup_rewrite_and_for_dbm()`, `test_hindi_question_translates_and_answers_in_hindi()`, `test_no_answer_returns_refusal_and_closest_passages()`, `test_five_panel_scenarios_and_replace_isolation()`, `test_sse_chat_endpoints_feedback_and_admin_stats()`, and `test_conversation_soft_delete_and_admin_retention()` verify all Phase 4 rules and soft delete.
- `eval/questions.yaml` — 30-question evaluation dataset across all 8 required categories.
- `eval/run_eval.py`: `run_evaluation()` runs all 30 questions end-to-end and prints the markdown metrics table.
- `scripts/generate_sample_data.py`: `generate_all()` builds the 25 fictional road-project PDFs under `data/sample_pdfs/` and writes `data/manifest.yaml`.
- `scripts/docs_check.py`: `check_docs()` verifies doc word limits, `Self-check` sections, and that every path/symbol cited here exists.

## Call Paths for the 5 Panel Scenarios

1. **Circular-amended clause:** `chat_stream()` -> `stream_chat_answer()` -> `search()` (exact clause `4.12.3`) -> `resolve_amendments()` (pulls `grp-circ-02`, marks `grp-spec-01` `SUPERSEDED`) -> `validate_and_resolve_citations()`.
2. **Restricted minutes (`eng1` asks `PKG-2`):** `stream_chat_answer()` -> `search()` (`chunk_access_filter` excludes `PKG-2` in SQL `WHERE`) -> pre-LLM gate or `NOT_FOUND` -> LLM never sees `PKG-2` text.
3. **No-answer question:** `stream_chat_answer()` -> `search()` -> `_is_below_threshold()` (or LLM `NOT_FOUND`) -> returns refusal + access-filtered `closest_passages`.
4. **Scanned OCR page:** `stream_chat_answer()` -> `search()` matches OCR-indexed chunk from `grp-scan-01` page 2 -> `validate_and_resolve_citations()` resolves `page=2` and scaled OCR `bboxes`.
5. **Table question:** `stream_chat_answer()` -> `search()` matches `Row:`-formatted `Quality Manual` table chunk -> `validate_and_resolve_citations()` cites table page and `bbox`.

## Self-check

1. Which function in `backend/app/api/deps.py` rejects engineers from admin routes?
2. Which file configures the Nginx proxy from port `5173` to FastAPI port `8000`?
3. What SQLAlchemy query method in `worker/worker.py` prevents two workers from claiming the same job?
4. How does `scripts/docs_check.py` verify that `docs/08-code-tour.md` stays accurate?
5. Where is the `pgvector` HNSW index defined?

Hands-on exercises:

1. **Run the documentation checker:** Execute `python scripts/docs_check.py`.
   *Expected result:* Prints `docs-check PASSED` with exit code `0`.
2. **Test the checker's safety net:** Temporarily reference a nonexistent backend module path in a scratch copy or inspect `PATH_PATTERN` in `scripts/docs_check.py` to see what triggers failure.
   *Expected result:* `check_docs()` reports the missing path and returns exit code `1`.
