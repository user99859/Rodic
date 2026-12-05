# Operations Runbook

Common local startup and runtime issues with exact fixes.

## 1. Port Clash (`5432`, `8000`, or `5173` Already in Use)

- **Symptom:** `Bind for 0.0.0.0:5432 failed: port is already allocated`.
- **Cause:** A local PostgreSQL instance, dev server, or another Docker stack is already listening on that port.
- **Fix:** Stop the conflicting local service or stop leftover containers with `docker compose down`, then re-run `docker compose up -d`.

## 2. `api` Fails Startup Migration (`alembic upgrade head`)

- **Symptom:** `api` exits with `could not connect to server` or `type "vector" does not exist`.
- **Cause:** Either `db` is using a non-pgvector Postgres image or a stale volume exists without the extension.
- **Fix:** Confirm `docker-compose.yml` uses `pgvector/pgvector:pg16`. To reset a corrupted local dev volume, run `docker compose down -v` and `docker compose up -d --build`.

## 3. Login Returns `401 Invalid email or password` for Seed Users

- **Symptom:** Logging in as `admin@demo.test` with `Demo@1234` fails.
- **Cause:** Typo in email/password, or the seed script did not complete.
- **Fix:** Re-run the idempotent seed manually:
  ```bash
  docker compose exec api python -m app.db.seed
  ```

## 4. Token Rejected (`401 Invalid or expired token`)

- **Symptom:** Previously issued JWT fails after container restart.
- **Cause:** `JWT_SECRET` changed between runs, or `JWT_EXPIRE_MINUTES` elapsed.
- **Fix:** Ensure `JWT_SECRET` is stable in `.env` and log in again at `POST /api/auth/login`.

## 5. `make` Command Not Found on Windows

- **Symptom:** PowerShell prints `make : The term 'make' is not recognized`.
- **Cause:** Windows does not ship GNU `make` by default.
- **Fix:** Run the underlying commands directly:
  ```powershell
  docker compose run --rm api pytest -v
  python scripts/docs_check.py
  ```

## 6. OCR Missing or Failing on Scanned Pages

- **Symptom:** Scanned pages stay empty or fail with `tesseract is not installed or it's not in your PATH`.
- **Cause:** Running backend code outside Docker on a host without Tesseract binary installed.
- **Fix:** Run inside Docker (`api`/`worker` images install `tesseract-ocr` via `apt-get`), or install Tesseract on your host and add it to `PATH`.

## 7. Slow Embeddings or HuggingFace Download Timeout

- **Symptom:** Worker hangs on startup trying to download `BAAI/bge-small-en-v1.5`.
- **Cause:** `HF_HOME` is pointing to an empty directory without the pre-baked model.
- **Fix:** Ensure `HF_HOME=/opt/hf_cache` (set in `backend/Dockerfile` and `worker/Dockerfile`), or set `EMBEDDER_MODE=fake` only during offline unit tests.

## 8. PDF Viewer Shows `"Setting up fake worker failed"` / MIME Type Error

- **Symptom:** Opening a PDF shows `Could not load PDF: Setting up fake worker failed: "Failed to fetch dynamically imported module: .../pdf.worker.min-*.mjs"` and browser console logs `Expected a JavaScript-or-Wasm module script but the server responded with a MIME type of "application/octet-stream"`.
- **Cause:** `nginx:1.27-alpine`'s default `/etc/nginx/mime.types` omits `.mjs`, causing Nginx to serve `pdf.worker.min-*.mjs` as `application/octet-stream`, which browsers reject for ES module Workers. Also, passing unauthenticated or raw URLs without blob error handling can mask `401` errors.
- **Fix:**
  1. In `frontend/nginx.conf`, serve `\.mjs$` explicitly with `application/javascript`.
  2. Configure `pdfjs.GlobalWorkerOptions.workerSrc` once in `frontend/src/pdfWorker.ts` using `new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).toString()` (with a single `pdfjs-dist` version matching `react-pdf`).
  3. Fetch `/api/documents/{id}/file` with the JWT as a `Blob` in `frontend/src/components/PdfViewerPane.tsx` so `401` displays a clear session error with a `Retry` button.

## Self-check

1. Which command resets a broken local Postgres volume cleanly?
2. How do you re-run the seed script manually inside the running `api` container?
3. Why would an old JWT start returning `401` right after changing `.env`?
4. What two things can cause `Bind for 0.0.0.0:5432 failed`?
5. What PowerShell commands replace `make test` and `make docs-check` on Windows?

Hands-on exercises:

1. **Inspect live service logs:** Run `docker compose logs --tail=30 api worker db`.
   *Expected result:* `db` reports ready to accept connections, `api` shows Uvicorn running on `0.0.0.0:8000`, and `worker` logs `Worker started (poll interval: 2.0s)`.
2. **Simulate idempotent re-seeding:** Run `docker compose exec api python -m app.db.seed` twice in a row.
   *Expected result:* Both runs exit with code `0` and create no duplicate users or packages.
