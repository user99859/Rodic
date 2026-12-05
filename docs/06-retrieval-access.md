# Retrieval & Access Control

Every document search in **RodicRAG** flows through one function: `search(query, user, as_on=None, top_k=5)` in `backend/app/retrieval/search.py`.

## Single SQL Access-Filter Function

Access control is built once in `backend/app/core/access.py` (`chunk_access_filter()` and `document_access_filter()`) and placed inside the SQL `WHERE` clause of **every** retrieval path—never filtered in Python after retrieval.

Exact SQL condition enforced via SQLAlchemy:

```sql
chunks.is_current IS TRUE
AND documents.is_current IS TRUE
AND (
    chunks.package_id IS NULL
    OR chunks.package_id = ANY(:user_package_ids)
    OR :role IN ('admin', 'head_office')
)
```

When `as_on` is supplied (Variant C hook), `search()` appends `documents.effective_date <= :as_on` to the same SQL `WHERE` clause across all paths.

## Three-Path Hybrid Retrieval

1. **Vector path (`pgvector` cosine distance):**
   `get_embedder().embed_query(query)` produces a normalized 384-d vector for `BAAI/bge-small-en-v1.5`. PostgreSQL orders candidate chunks (`limit = max(20, top_k * 4)`) by `Chunk.embedding <=> :q_vec`.
2. **Keyword path (PostgreSQL full-text search):**
   `func.websearch_to_tsquery('english', query)` queries the GIN-indexed `Chunk.tsv` column (`Chunk.tsv @@ ts_query`), ordered by `ts_rank_cd`. This catches exact identifiers (such as `BH-07`, `VG-40`, `LAB-2025-889`) that dense embeddings can blur.
3. **Reciprocal Rank Fusion (`k = 60`):**
   Each candidate receives `rrf_score += 1.0 / (60 + rank)` for its 1-based rank in the vector list and keyword list. Candidates are sorted by `(-rrf_score, -vector_sim, chunk_id)`.
4. **Exact clause path (Variant A hook):**
   `extract_clause_numbers(query)` matches dotted clause numbers (`\b(?:clause\s*)?(\d+(?:\.\d+)+)\b`, e.g., `13.3`, `4.12.3`). When present, `search()` queries `Chunk.clause_no.in_(clauses)` under the same SQL access filter and places those chunks **first** before filling remaining slots up to `top_k` from the RRF ranking.

## Why No Post-Retrieval Filtering

Filtering after retrieval can leak restricted documents into top-K slots (causing either empty results when permitted matches were pushed out, or worse, exposing restricted chunks to the LLM). Placing `chunk_access_filter(user)` inside SQL `WHERE` guarantees restricted rows never leave PostgreSQL.

## Self-check

1. Where is the single access-filter function defined, and which three paths in `search()` use it?
2. What happens if `eng1` (assigned to `PKG-1`) searches for an exact keyword or clause number that only exists in `PKG-2` minutes?
3. Why does hybrid search combine `pgvector` cosine distance with `websearch_to_tsquery` instead of using vector search alone?
4. How does Reciprocal Rank Fusion (`k=60`) combine vector and keyword ranks?
5. What does the `as_on` parameter filter inside `search()`?

Hands-on exercises:

1. **Test access isolation across roles:** Call `GET /api/search?q=11+kV+feeder+Apex+Power` once logged in as `eng1@demo.test` and once as `head@demo.test`.
   *Expected result:* `eng1` receives zero chunks from `grp-mom-03` (`PKG-2`); `head` receives `grp-mom-03` as a top hit.
2. **Verify exact clause priority:** Call `GET /api/search?q=What+does+clause+13.3+say` and inspect `matched_clauses` and `exact_clause_match` on `chunks[0]`.
   *Expected result:* `matched_clauses` is `["13.3"]` and `chunks[0].clause_no == "13.3"` with `exact_clause_match: true`.
