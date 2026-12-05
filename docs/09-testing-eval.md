# Testing & Evaluation

This document describes the automated test suite and (starting in Phase 6) the 30-question RAG evaluation harness.

## How to Run Tests

With Docker Compose running (or letting Compose spin up `db` automatically):

```bash
docker compose run --rm api pytest -v
```

On POSIX systems with GNU `make` installed:

```bash
make test
make docs-check
```

On Windows PowerShell (without `make`):

```powershell
docker compose run --rm api pytest -v
python scripts/docs_check.py
```

## Phase 1 Automated Tests (`backend/tests/`)

| File | Test Function | What It Proves |
|---|---|---|
| `backend/tests/test_health.py` | `test_health_returns_200` | `GET /health` returns HTTP `200` and `{"status": "ok"}` when PostgreSQL responds to `SELECT 1`. |
| `backend/tests/test_auth.py` | `test_password_hash_and_verify` | `bcrypt` hashing produces a salted digest and verifies valid/invalid passwords. |
| `backend/tests/test_auth.py` | `test_expired_jwt_rejected` | Expired JWTs raise `jwt.ExpiredSignatureError` in `decode_access_token()`. |
| `backend/tests/test_auth.py` | `test_seed_users_can_login_and_fetch_me` | All 4 seed accounts (`admin@demo.test`, `eng1@demo.test`, `eng2@demo.test`, `head@demo.test`) log in with `Demo@1234` and `/api/auth/me` returns their exact role and package list. |
| `backend/tests/test_auth.py` | `test_invalid_password_returns_401` | Incorrect passwords are rejected with HTTP `401`. |
| `backend/tests/test_auth.py` | `test_unauthenticated_me_returns_401` | Protected endpoints reject missing Bearer tokens with HTTP `401`. |
| `backend/tests/test_auth.py` | `test_engineer_and_head_office_forbidden_from_admin_endpoints` | `eng1`, `eng2`, and `head` receive HTTP `403` when calling `/api/admin/status` or `/api/admin/users`. |
| `backend/tests/test_auth.py` | `test_admin_can_access_admin_endpoints` | `admin@demo.test` receives HTTP `200` on `/api/admin/status` and `/api/admin/users`. |

## Phase 2 Ingestion & Access Tests (`backend/tests/test_ingestion.py`)

| Test Function | What It Proves |
|---|---|
| `test_chunker_preserves_table_in_one_chunk_and_extracts_clauses` | Bordered tables stay in 1 chunk with `Cols:` and `Row:` lines, page numbers, and active `clause_no`. |
| `test_chunker_never_crosses_clause_headings_and_keeps_page_numbers` | Clause headings flush buffers cleanly without cross-clause overlap; chunks stay within token bounds. |
| `test_ocr_extracts_text_and_scaled_bboxes_from_scanned_page` | Image-only PDF pages trigger 300 DPI Tesseract OCR and scale bounding boxes into PDF points. |
| `test_upload_corrupt_pdf_marks_failed_with_readable_reason` | Corrupt PDFs transition to `status='failed'` with a readable `fail_reason` and `is_current=False`. |
| `test_upload_non_pdf_rejected_with_400` | Uploads missing the `%PDF-` magic header are rejected at upload time with HTTP `400`. |
| `test_circular_upload_creates_amendment_and_atomic_replace_removes_old_chunks` | Circular uploads create `amendments`; replacement deletes old chunks and flips `is_current`; failed v3 leaves v2 live. |
| `test_pdf_file_endpoint_enforces_package_access` | `eng1` (`PKG-1`) receives `404` when requesting a `PKG-2` PDF file, while `eng2` receives `200`. |

## Phase 3 Retrieval & Access-Control Tests (`backend/tests/test_retrieval.py`)

| Test Function | What It Proves |
|---|---|
| `test_extract_clause_numbers` | Dotted clause references (`13.3`, `4.12.3`) are extracted cleanly from natural questions. |
| `test_access_filter_blocks_pkg2_on_all_three_paths` | `eng1` (`PKG-1`) sees zero `PKG-2` chunks across vector, keyword, and exact-clause paths; `eng2` sees `PKG-2` only; `head` and dual-package engineers see permitted scopes. |
| `test_exact_clause_lookup_placed_first_and_as_on_date_filters` | Exact clause hits are placed first and `as_on` excludes documents effective after that date inside SQL `WHERE`. |
| `test_eval_questions_recall_at_5_and_zero_leaks` | Real `BAAI/bge-small-en-v1.5` hybrid search on `eval/questions.yaml` achieves **95.7% recall@5 (22/23)** (>= 90% target) with **0 package leaks**. |

## Threshold Selection

Measured on the 30-question `eval/questions.yaml` corpus with `BAAI/bge-small-en-v1.5`:
- **Answerable questions:** `best_vector_sim` ranged from `0.756` to `0.899`.
- **Unanswerable (`no-answer`) questions:** `best_vector_sim` ranged from `0.602` to `0.628` with zero keyword/clause overlap (`rrf <= 0.0164`).
- Setting `no_answer_sim_threshold = 0.66` (when no exact clause matched) cleanly separates out-of-domain questions before calling the LLM, while the LLM `NOT_FOUND` sentinel handles near-domain restricted queries.

## Phase 4 Answering, Amendment & Panel Scenario Tests (`backend/tests/test_answering.py`)

| Test Function | What It Proves |
|---|---|
| `test_amendment_before_after_effective_date_latest_wins_and_circular_pulls_original` | Before effective date original is `ACTIVE`; two circulars pick latest `effective_date`; circular retrieved first pulls original clause. |
| `test_citation_validator_rejects_fabricated_p9_and_flags_uncited` | Unknown `[P9]` markers are stripped and recorded; uncited sentences are flagged with `[citation missing]`. |
| `test_followup_rewrite_and_for_dbm` | `"and for DBM?"` rewrites over prior WMM turn into a standalone DBM query; Hindi Devanagari detection works. |
| `test_hindi_question_translates_and_answers_in_hindi` | Hindi Devanagari query translates to English for retrieval and returns a cited Hindi answer. |
| `test_no_answer_returns_refusal_and_closest_passages` | Both pre-LLM similarity cutoff and `NOT_FOUND` sentinel return `"I could not find this in the documents."` + closest passages. |
| `test_five_panel_scenarios_and_replace_isolation` | All 5 panel scenarios (circular, restricted `PKG-2`, no-answer, scanned page, table) plus v1->v2 replacement pass cleanly. |
| `test_sse_chat_endpoints_feedback_and_admin_stats` | `POST /api/chat` emits `token`, `citations`, `done` SSE events; conversation ACL returns `404` across users; feedback and `/api/admin/stats` work. |

## Phase 6 End-to-End Evaluation (`eval/run_eval.py`)

Run `make eval` (or `docker compose run --rm api python -m eval.run_eval`) against `eval/questions.yaml` (30 questions across 8 categories):

| Metric | Score | Target | Status |
|---|---|---|---|
| Recall@5 | 23/23 (100.0%) | >= 90.0% | PASS |
| Citation Hit Rate | 23/23 (100.0%) | >= 80.0% | PASS |
| No-Answer Refusal Accuracy | 7/7 (100.0%) | 100.0% | PASS |
| Package Access Leaks | 0 | 0 | PASS |

| Category | Questions | Recall@5 | Citation Hits | Refusal Hits | Leaks |
|---|---|---|---|---|---|
| circular | 5 | 5/5 | 5/5 | — | 0 |
| restricted | 3 | — | — | 3/3 | 0 |
| no-answer | 4 | — | — | 4/4 | 0 |
| scanned | 2 | 2/2 | 2/2 | — | 0 |
| table | 4 | 4/4 | 4/4 | — | 0 |
| clause | 4 | 4/4 | 4/4 | — | 0 |
| follow-up | 3 | 3/3 | 3/3 | — | 0 |
| plain | 5 | 5/5 | 5/5 | — | 0 |

## Self-check

1. Which command runs all 29 pytest tests and which command runs the 30-question evaluation?
2. Why was `no_answer_sim_threshold` set to `0.66`?
3. What HTTP status code must `/api/admin/status` return for `eng1@demo.test` vs `admin@demo.test`?
4. How does `eval/run_eval.py` keep the database clean after running all 30 questions?
5. What four target metrics must pass for `eval/run_eval.py` to exit with code `0`?

Hands-on exercises:

1. **Run the full test and eval suite:** Execute `docker compose run --rm api pytest -v` and `docker compose run --rm api python -m eval.run_eval`.
   *Expected result:* All 29 pytest cases pass and all 4 evaluation targets (`100.0%` recall@5, `100.0%` citation hit, `100.0%` refusal accuracy, `0` leaks) pass.
2. **Test a stricter `top_k`:** Change `top_k=5` to `top_k=3` in `eval/run_eval.py` temporarily and compare Recall@3 vs Recall@5.
   *Expected result:* You observe the exact recall difference across categories and restore `top_k=5`.
