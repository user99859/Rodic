"""Hybrid SQL-guarded retrieval combining pgvector, full-text search, and clause lookup."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.access import chunk_access_filter, is_user_active
from app.db.models import Chunk, Document, User
from app.db.session import SessionLocal
from app.ingestion.embedder import Embedder, get_embedder

CLAUSE_QUERY_RE = re.compile(r"\b(?:clause\s*)?(\d+(?:\.\d+)+)\b", re.IGNORECASE)
RRF_K = 60


@dataclass
class RetrievedChunk:
    """Single passage returned by search() with scores and citation metadata."""

    chunk_id: int
    document_id: int
    doc_group_id: str
    title: str
    doc_type: str
    effective_date: date
    package_id: int | None
    page_start: int
    page_end: int
    clause_no: str | None
    heading_path: str | None
    chunk_type: str
    text: str
    bboxes: list[dict[str, Any]]
    rrf_score: float = 0.0
    vector_sim: float = 0.0
    keyword_rank: float = 0.0
    exact_clause_match: bool = False


@dataclass
class SearchResponse:
    """Aggregated retrieval output plus per-path IDs for diagnostics and testing."""

    query: str
    as_on: date | None
    top_k: int
    chunks: list[RetrievedChunk] = field(default_factory=list)
    best_rrf_score: float = 0.0
    best_vector_sim: float = 0.0
    matched_clauses: list[str] = field(default_factory=list)
    vector_ids: list[int] = field(default_factory=list)
    keyword_ids: list[int] = field(default_factory=list)
    clause_ids: list[int] = field(default_factory=list)


def extract_clause_numbers(query: str) -> list[str]:
    """Extract unique dotted clause numbers (e.g. '13.3', '4.12.3') from a query."""
    seen: list[str] = []
    for match in CLAUSE_QUERY_RE.finditer(query):
        clause = match.group(1)
        if clause not in seen:
            seen.append(clause)
    return seen


def _to_retrieved(
    chunk: Chunk,
    doc: Document,
    *,
    rrf_score: float = 0.0,
    vector_sim: float = 0.0,
    keyword_rank: float = 0.0,
    exact_clause_match: bool = False,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk.id,
        document_id=doc.id,
        doc_group_id=doc.doc_group_id,
        title=doc.title,
        doc_type=doc.doc_type,
        effective_date=doc.effective_date,
        package_id=doc.package_id,
        page_start=chunk.page_start,
        page_end=chunk.page_end,
        clause_no=chunk.clause_no,
        heading_path=chunk.heading_path,
        chunk_type=chunk.chunk_type,
        text=chunk.text,
        bboxes=list(chunk.bboxes or []),
        rrf_score=rrf_score,
        vector_sim=vector_sim,
        keyword_rank=keyword_rank,
        exact_clause_match=exact_clause_match,
    )


def search(
    query: str,
    user: User,
    as_on: date | None = None,
    top_k: int = 5,
    *,
    db: Session | None = None,
    embedder: Embedder | None = None,
) -> SearchResponse:
    """Run hybrid vector + keyword + exact-clause search inside one SQL access filter."""
    clean_query = query.strip()
    if not clean_query or top_k <= 0 or not is_user_active(user):
        return SearchResponse(query=query, as_on=as_on, top_k=top_k)

    if db is None:
        with SessionLocal() as owned_db:
            return search(
                clean_query,
                user,
                as_on=as_on,
                top_k=top_k,
                db=owned_db,
                embedder=embedder,
            )

    active_embedder = embedder or get_embedder()
    candidate_limit = max(20, top_k * 4)

    # Mandatory access filter applied inside SQL WHERE on every retrieval path
    base_filters = [chunk_access_filter(user)]
    if as_on is not None:
        base_filters.append(Document.effective_date <= as_on)

    # 1. Vector path (pgvector cosine distance)
    q_vec = active_embedder.embed_query(clean_query)
    dist_expr = Chunk.embedding.cosine_distance(q_vec)
    vector_rows = db.execute(
        select(Chunk, Document, (1.0 - dist_expr).label("sim"))
        .join(Document, Chunk.document_id == Document.id)
        .where(*base_filters, Chunk.embedding.is_not(None))
        .order_by(dist_expr.asc(), Chunk.id.asc())
        .limit(candidate_limit)
    ).all()

    # 2. Keyword path (PostgreSQL websearch_to_tsquery + GIN tsvector)
    ts_query = func.websearch_to_tsquery("english", clean_query)
    kw_rank_expr = func.ts_rank_cd(Chunk.tsv, ts_query)
    keyword_rows = db.execute(
        select(Chunk, Document, kw_rank_expr.label("kw_rank"))
        .join(Document, Chunk.document_id == Document.id)
        .where(*base_filters, Chunk.tsv.op("@@")(ts_query))
        .order_by(kw_rank_expr.desc(), Chunk.id.asc())
        .limit(candidate_limit)
    ).all()

    # 3. Exact clause path (within the same SQL access filter)
    clauses = extract_clause_numbers(clean_query)
    clause_rows = []
    if clauses:
        clause_rows = db.execute(
            select(Chunk, Document)
            .join(Document, Chunk.document_id == Document.id)
            .where(*base_filters, Chunk.clause_no.in_(clauses))
            .order_by(Document.effective_date.desc(), Chunk.page_start.asc(), Chunk.id.asc())
            .limit(top_k)
        ).all()

    # Fuse vector + keyword via Reciprocal Rank Fusion (k=60)
    by_id: dict[int, RetrievedChunk] = {}
    vector_ids: list[int] = []
    for rank, (chunk, doc, sim) in enumerate(vector_rows, start=1):
        vector_ids.append(chunk.id)
        sim_val = float(sim) if sim is not None else 0.0
        item = by_id.get(chunk.id)
        if item is None:
            item = _to_retrieved(chunk, doc, vector_sim=sim_val)
            by_id[chunk.id] = item
        else:
            item.vector_sim = max(item.vector_sim, sim_val)
        item.rrf_score += 1.0 / (RRF_K + rank)

    keyword_ids: list[int] = []
    for rank, (chunk, doc, kw_rank) in enumerate(keyword_rows, start=1):
        keyword_ids.append(chunk.id)
        kw_val = float(kw_rank) if kw_rank is not None else 0.0
        item = by_id.get(chunk.id)
        if item is None:
            item = _to_retrieved(chunk, doc, keyword_rank=kw_val)
            by_id[chunk.id] = item
        else:
            item.keyword_rank = max(item.keyword_rank, kw_val)
        item.rrf_score += 1.0 / (RRF_K + rank)

    clause_ids: list[int] = []
    exact_items: list[RetrievedChunk] = []
    for chunk, doc in clause_rows:
        clause_ids.append(chunk.id)
        item = by_id.get(chunk.id)
        if item is None:
            item = _to_retrieved(chunk, doc, exact_clause_match=True)
            by_id[chunk.id] = item
        else:
            item.exact_clause_match = True
        exact_items.append(item)

    rrf_ranked = sorted(
        by_id.values(),
        key=lambda c: (-c.rrf_score, -c.vector_sim, c.chunk_id),
    )

    # Put exact clause matches first, then top RRF-ranked passages up to top_k
    final_chunks: list[RetrievedChunk] = []
    seen_ids: set[int] = set()
    for item in exact_items:
        if item.chunk_id not in seen_ids:
            final_chunks.append(item)
            seen_ids.add(item.chunk_id)
        if len(final_chunks) >= top_k:
            break

    if len(final_chunks) < top_k:
        for item in rrf_ranked:
            if item.chunk_id not in seen_ids:
                final_chunks.append(item)
                seen_ids.add(item.chunk_id)
            if len(final_chunks) >= top_k:
                break

    best_rrf = max((c.rrf_score for c in final_chunks), default=0.0)
    best_sim = max((c.vector_sim for c in final_chunks), default=0.0)

    return SearchResponse(
        query=clean_query,
        as_on=as_on,
        top_k=top_k,
        chunks=final_chunks,
        best_rrf_score=best_rrf,
        best_vector_sim=best_sim,
        matched_clauses=clauses,
        vector_ids=vector_ids,
        keyword_ids=keyword_ids,
        clause_ids=clause_ids,
    )
