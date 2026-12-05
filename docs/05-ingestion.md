# Ingestion Pipeline

The ingestion pipeline converts uploaded PDFs into searchable text and table chunks with page numbers, clause metadata, bounding boxes, and 384-dimensional vector embeddings.

## End-to-End Job Flow

1. **Upload (`POST /api/documents/upload` or `/api/documents/{doc_group_id}/replace`):**
   `backend/app/api/documents.py` checks `.pdf` extension, file size (`<= 50 MB`), and `%PDF-` magic bytes, saves the file under `UPLOAD_DIR`, inserts a `Document` row (`status='queued'`, `is_current=False`), creates an `Amendment` row for circulars, and enqueues a `Job` row (`status='queued'`).
2. **Worker Claim (`worker/worker.py`):**
   `claim_next_job()` locks one queued job with `SELECT ... FOR UPDATE SKIP LOCKED`, marks it `processing`, increments `attempts`, and calls `process_document()` in `backend/app/ingestion/pipeline.py`.
3. **Extraction (`backend/app/ingestion/pdf_extractor.py`):**
   `extract_document()` opens the PDF with PyMuPDF (`fitz`) and loops over 1-based pages:
   - **Tables first:** `page.find_tables()` extracts bordered tables and cleans cell newlines. Text blocks inside a table's `bbox` are skipped so table text is never duplicated into prose chunks.
   - **Digital text blocks:** `page.get_text("blocks")` extracts text blocks sorted top-to-bottom `(y0, x0)` along with PDF-space `[x0, y0, x1, y1]` rectangles.
   - **OCR fallback:** If a page yields fewer than 15 characters (e.g., scanned image-only pages), `_ocr_page()` renders it at **300 DPI** (`page.get_pixmap(dpi=300)`), runs `pytesseract.image_to_data()`, and scales word boxes back to PDF points (`sx = page.rect.width / pix.width`, `sy = page.rect.height / pix.height`).
4. **Chunking (`backend/app/ingestion/chunker.py`):**
   - **Clause detection:** `detect_clause_heading()` matches clause numbers (`^(?:Clause\s+)?(\d+(?:\.\d+)+)\b...`) and section headings, updating `clause_no` and `heading_path`.
   - **Text chunks:** `build_chunks()` targets **300–500 tokens** (`count_tokens()`) with **50-token overlap** within a clause, and flushes immediately **without overlap** whenever a new clause heading begins so chunks never cross a clause boundary.
   - **Table chunks:** `format_table_chunk()` keeps each table in **one chunk** formatted as `Cols: ...` followed by `Row: col=val | col=val` lines so row/column queries match cleanly.
5. **Embedding (`backend/app/ingestion/embedder.py`):**
   `SentenceTransformerEmbedder` encodes all chunk texts in batches of 32 using `BAAI/bge-small-en-v1.5` (384 dims, L2-normalized), baked into the Docker image (`HF_HOME=/opt/hf_cache`). Tests inject `FakeEmbedder` for deterministic offline speed.
6. **Atomic Activation & Replace (`backend/app/ingestion/pipeline.py`):**
   In a single SQLAlchemy transaction, `process_document()` deletes chunks of any prior `is_current=True` version sharing `doc_group_id`, sets old `is_current=False`, inserts new `Chunk` rows (`is_current=True`, denormalized `package_id`), and sets `document.status='ready'`, `is_current=True`, and `job.status='done'`.

## Failure Handling

- Non-PDF payloads lacking `%PDF-` magic bytes fail immediately at upload with HTTP `400`.
- Corrupt or empty PDFs that fail inside PyMuPDF roll back cleanly, set `document.status='failed'` with a human-readable `fail_reason`, leave `is_current=False`, and preserve any existing active version untouched.

## Self-check

1. Why does `extract_document()` run `page.find_tables()` before reading text blocks?
2. How does `_ocr_page()` map Tesseract pixel coordinates back to PDF highlight boxes?
3. What happens to the chunk buffer when `detect_clause_heading()` sees `4.12.3`?
4. Why are table chunks formatted with `Row: col=value | col=value` on each line?
5. If version 2 of a document is corrupt and fails in the worker, what happens to version 1?

Hands-on exercises:

1. **Inspect generated sample data:** Open `data/manifest.yaml` and count how many circulars, minutes, and scanned PDFs are listed.
   *Expected result:* 25 documents total, including 6 `circular` entries with `amendment` blocks, 8 `minutes` entries (`all`, `PKG-1`, `PKG-2`), and 2 scanned documents.
2. **Test corrupt PDF handling:** Upload a file starting with `%PDF-1.4` followed by invalid bytes via `POST /api/documents/upload` and check `GET /api/documents/{id}/status`.
   *Expected result:* Status transitions to `failed` with a readable `fail_reason` explaining why PyMuPDF could not open the file.
