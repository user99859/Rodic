# Data Model

All 12 tables are defined in `backend/app/db/models.py` and created by Alembic migrations `0001_initial_schema.py` through `0003_user_mgmt_audit.py` inside PostgreSQL 16 with the `pgvector` extension enabled.

## Entity-Relationship Diagram

```mermaid
erDiagram
    users ||--o{ user_packages : assigned
    packages ||--o{ user_packages : scopes
    packages ||--o{ documents : restricts
    users ||--o{ documents : uploads
    documents ||--o{ amendments : amends_via_circular
    documents ||--o{ chunks : contains
    documents ||--o{ jobs : queues
    users ||--o{ conversations : owns
    conversations ||--o{ messages : contains
    messages ||--o{ feedback : receives
    messages ||--o{ query_log : records
    users ||--o{ audit_logs : acts_or_targets

    users {
        int id PK
        string email UK
        string full_name
        string password_hash
        string role
        string status
        bool must_change_password
        datetime created_at
        datetime last_login_at
    }
    packages {
        int id PK
        string code UK
        string name
    }
    user_packages {
        int user_id PK,FK
        int package_id PK,FK
    }
    documents {
        int id PK
        string doc_group_id
        int version
        string title
        string doc_type
        date issue_date
        date effective_date
        int package_id FK
        string status
        text fail_reason
        bool is_current
        string file_path
        int uploaded_by FK
        datetime created_at
    }
    amendments {
        int id PK
        int circular_document_id FK
        string target_doc_group_id
        string target_clause
        date effective_date
        text change_summary
    }
    chunks {
        int id PK
        int document_id FK
        int page_start
        int page_end
        string clause_no
        text heading_path
        string chunk_type
        text text
        tsvector tsv
        vector embedding
        jsonb bboxes
        int package_id
        bool is_current
    }
    jobs {
        int id PK
        int document_id FK
        string status
        int attempts
        text error
        datetime locked_at
    }
    conversations {
        int id PK
        int user_id FK
        datetime created_at
        date as_on_date
        datetime deleted_at
    }
    messages {
        int id PK
        int conversation_id FK
        string role
        text content
        jsonb retrieved_chunk_ids
        jsonb citations
        datetime created_at
    }
    feedback {
        int id PK
        int message_id FK
        string thumbs
        text comment
        datetime created_at
    }
    query_log {
        int id PK
        int message_id FK
        int latency_ms
        int tokens_in
        int tokens_out
        float cost
        int retrieval_ms
        int llm_ms
    }
    audit_logs {
        int id PK
        int actor_user_id FK
        int target_user_id FK
        string action
        jsonb old_value
        jsonb new_value
        datetime created_at
    }
```

## Table Reference & Example Rows

### 1. `users` (Auth & RBAC — Req 6, Users)
| Column | Purpose |
|---|---|
| `id` | Surrogate primary key |
| `email` | Lowercased unique login identifier |
| `full_name` | User's display name |
| `password_hash` | Salted `bcrypt` digest |
| `role` | `admin`, `engineer`, or `head_office` |
| `status` | `pending` (self-signup awaiting approval), `active`, or `disabled` |
| `must_change_password` | Forces password update at first login (`POST /api/auth/change-password`) |
| `created_at` | Account creation timestamp |
| `last_login_at` | Timestamp of most recent successful login |

Example rows:
1. `(1, 'admin@demo.test', 'System Administrator', '$2b$12$...', 'admin', 'active', false, '2026-01-01T00:00Z', '2026-01-02T08:00Z')`
2. `(2, 'eng1@demo.test', 'Engineer PKG-1', '$2b$12$...', 'engineer', 'active', false, '2026-01-01T00:00Z', NULL)`
3. `(5, 'new@demo.test', 'Aarav Sharma', '$2b$12$...', 'engineer', 'pending', false, '2026-01-03T10:15Z', NULL)`

### 2. `packages` (Contract Scopes — Req 6)
| Column | Purpose |
|---|---|
| `id` | Primary key |
| `code` | Short package code (`PKG-1`) |
| `name` | Human-readable stretch name |

Example rows:
1. `(1, 'PKG-1', 'Package 1 - Highway Stretch A')`
2. `(2, 'PKG-2', 'Package 2 - Highway Stretch B')`
3. `(3, 'PKG-3', 'Package 3 - Bridge Approaches')`

### 3. `user_packages` (Engineer Package Assignments — Req 6)
| Column | Purpose |
|---|---|
| `user_id` | FK to `users.id` |
| `package_id` | FK to `packages.id` |

Example rows:
1. `(2, 1)` — `eng1` assigned to `PKG-1`
2. `(3, 2)` — `eng2` assigned to `PKG-2`
3. `(2, 2)` — multi-package engineer example

### 4. `documents` (PDF Versions & Metadata — Req 1, 2, 6, Variant C)
| Column | Purpose |
|---|---|
| `id` | Unique version row ID |
| `doc_group_id` | Shared logical ID across versions (`v1`, `v2`) |
| `version` | Monotonic integer version (`1`, `2`, ...) |
| `title`, `doc_type` | Display title and category (`contract`, `spec`, `quality_manual`, `circular`, `minutes`) |
| `issue_date`, `effective_date` | Publication date and date rule takes effect (`as_on` filtering) |
| `package_id` | `NULL` means visible to all packages; integer restricts to one package |
| `status`, `fail_reason` | `queued`, `processing`, `ready`, or `failed` with human-readable error |
| `is_current` | `true` only for the active indexed version |
| `file_path`, `uploaded_by`, `created_at` | Disk path, uploader FK, creation timestamp |

Example rows:
1. `(1, 'grp-spec-01', 1, 'Technical Specifications', 'spec', '2025-01-10', '2025-01-15', NULL, 'ready', NULL, true, '/app/uploads/spec_v1.pdf', 1, '2026-01-01T10:00Z')`
2. `(2, 'grp-circ-03', 1, 'Circular 03 - WMM Compaction', 'circular', '2025-06-01', '2025-06-15', NULL, 'ready', NULL, true, '/app/uploads/circ03.pdf', 1, '2026-01-01T10:05Z')`
3. `(3, 'grp-mom-p2', 1, 'Minutes PKG-2 Meeting 4', 'minutes', '2025-07-10', '2025-07-10', 2, 'ready', NULL, true, '/app/uploads/mom_p2.pdf', 1, '2026-01-01T10:10Z')`

### 5. `amendments` (Circular-to-Clause Links — Req 5, Variant C)
| Column | Purpose |
|---|---|
| `id` | Primary key |
| `circular_document_id` | FK to the amending circular's `documents.id` |
| `target_doc_group_id` | Logical group ID of the amended document |
| `target_clause` | Clause number amended (e.g. `4.12.3`) |
| `effective_date` | Date amendment overrides original clause |
| `change_summary` | Short summary of what changed |

Example rows:
1. `(1, 2, 'grp-spec-01', '4.12.3', '2025-06-15', 'Density raised from 98% to 98.5% MDD')`
2. `(2, 4, 'grp-spec-01', '4.12.3', '2025-09-01', 'Clarified nuclear gauge calibration interval')`
3. `(3, 5, 'grp-cond-01', '13.3', '2025-08-01', 'Extended retention release window to 28 days')`

### 6. `chunks` (Indexed Passages & Vectors — Req 1, 3, 6, Hybrid Search)
| Column | Purpose |
|---|---|
| `id` | Primary key |
| `document_id` | FK to `documents.id` |
| `page_start`, `page_end` | 1-based PDF page span |
| `clause_no`, `heading_path` | Extracted clause (`4.12.3`) and heading trail |
| `chunk_type` | `text` or `table` |
| `text` | Chunk text (tables formatted with header + `Row:` lines) |
| `tsv` | Generated stored `tsvector` with GIN index |
| `embedding` | 384-d `vector(384)` with HNSW cosine index |
| `bboxes` | JSONB list of `{page, rects}` in PDF coordinates |
| `package_id`, `is_current` | Denormalized from `documents` for single-table SQL filtering |

Example rows:
1. `(10, 1, 12, 12, '4.12.3', 'Section 4 > 4.12.3 Compaction', 'text', 'Clause 4.12.3 WMM shall be compacted...', '<tsvector>', '[0.012,...]', '[{"page":12,"rects":[[72,140,520,210]]}]', NULL, true)`
2. `(11, 2, 1, 1, '4.12.3', 'Circular 03', 'text', 'In partial modification of Clause 4.12.3...', '<tsvector>', '[0.015,...]', '[{"page":1,"rects":[[72,220,520,300]]}]', NULL, true)`
3. `(12, 3, 2, 2, NULL, 'Action Items', 'table', 'Cols: Item | Owner | Due\nRow: Item=Culvert | Owner=PKG-2 | Due=15 Aug', '<tsvector>', '[-0.02,...]', '[{"page":2,"rects":[[60,300,530,420]]}]', 2, true)`

### 7. `jobs` (Background Indexing Queue — Req 1)
| Column | Purpose |
|---|---|
| `id` | Queue job ID |
| `document_id` | FK to `documents.id` |
| `status` | `queued`, `processing`, `done`, or `failed` |
| `attempts` | Retry/claim counter |
| `error`, `locked_at` | Failure reason and claim timestamp |

Example rows:
1. `(1, 1, 'done', 1, NULL, '2026-01-01T10:00:02Z')`
2. `(2, 6, 'queued', 0, NULL, NULL)`
3. `(3, 7, 'failed', 1, 'Corrupt PDF: missing EOF marker', '2026-01-01T10:15:01Z')`

### 8–11. `conversations`, `messages`, `feedback`, `query_log` (Chat, Citations, Feedback & Cost — Req 3, 7, Stretch)
- **`conversations`:** `id`, `user_id`, `created_at`, `as_on_date`, `deleted_at` (`NULL` while active; timestamp when soft-deleted by owner — e.g. `(1, 2, '2026-01-02T09:00Z', NULL, NULL)`, `(2, 2, '2026-01-02T09:10Z', '2025-05-01', NULL)`, `(3, 4, '2026-01-02T09:20Z', NULL, '2026-01-03T11:00Z')`). Soft delete hides the thread from the owner's sidebar while preserving `feedback` and `query_log` rows for admin reporting.
- **`messages`:** `id`, `conversation_id`, `role`, `content`, `retrieved_chunk_ids`, `citations`, `created_at` (stores both user prompts and assistant answers with `[10, 11]` chunk IDs and resolved citation JSON).
- **`feedback`:** `id`, `message_id`, `thumbs` (`up`/`down`), `comment`, `created_at` (e.g. `(1, 2, 'up', 'Accurate circular cite', ...)`, `(2, 4, 'down', 'Missed table row', ...)`, `(3, 6, 'up', NULL, ...)`).
- **`query_log`:** `id`, `message_id`, `latency_ms`, `tokens_in`, `tokens_out`, `cost`, `retrieval_ms`, `llm_ms` (e.g. `(1, 2, 1420, 810, 145, 0.0, 95, 1310)`).

### 12. `audit_logs` (User Lifecycle & Permission Audit Trail)
| Column | Purpose |
|---|---|
| `id` | Audit event ID |
| `actor_user_id` | User ID performing the action (`FK users.id`, `SET NULL`) |
| `target_user_id` | Affected user ID (`FK users.id`, `SET NULL`) |
| `action` | `user_signup`, `admin_create_user`, `admin_update_user`, `admin_approve_user`, `admin_reset_password`, `user_change_password` |
| `old_value`, `new_value` | JSONB non-sensitive state snapshots before and after change |
| `created_at` | UTC timestamp of the event |

Example rows:
1. `(1, 5, 5, 'user_signup', NULL, '{"email":"new@demo.test","role":"engineer","status":"pending","packages":[]}', '2026-01-03T10:15Z')`
2. `(2, 1, 5, 'admin_approve_user', '{"status":"pending","packages":[]}', '{"status":"active","role":"engineer","packages":["PKG-1"]}', '2026-01-03T10:20Z')`
3. `(3, 1, 6, 'admin_reset_password', '{"must_change_password":false}', '{"must_change_password":true,"password_reset":true}', '2026-01-03T11:00Z')`

## Self-check

1. Why does `documents` have both `id` and `doc_group_id`?
2. Which column in `chunks` enables Postgres full-text search without recomputing `to_tsvector()` on every query?
3. Why are `package_id` and `is_current` stored on `chunks` in addition to `documents`?
4. What does `package_id = NULL` mean on a document row?
5. How are `amendments` linked to both the circular and the target document being amended?

Hands-on exercises:

1. **Inspect live migrated tables:** Run `docker compose exec db psql -U rodic -d rodicrag -c "\dt"` after starting Compose.
   *Expected result:* All 11 application tables plus `alembic_version` are listed.
2. **Verify `chunks` indexes in PostgreSQL:** Run `docker compose exec db psql -U rodic -d rodicrag -c "\d chunks"`.
   *Expected result:* Shows `tsv` as `GENERATED ALWAYS AS ... STORED`, `ix_chunks_tsv` using `gin`, and `ix_chunks_embedding_hnsw` using `hnsw (embedding vector_cosine_ops)`.
