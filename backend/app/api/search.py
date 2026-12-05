"""Authenticated search inspection endpoint reusing retrieval.search."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.retrieval.search import search

router = APIRouter(prefix="/api", tags=["search"])


class SearchChunkOut(BaseModel):
    """Serialized retrieved chunk returned by GET /api/search."""

    chunk_id: int
    document_id: int
    doc_group_id: str
    title: str
    doc_type: str
    effective_date: date
    page_start: int
    page_end: int
    clause_no: str | None
    heading_path: str | None
    chunk_type: str
    text: str
    bboxes: list[dict[str, Any]]
    rrf_score: float
    vector_sim: float
    keyword_rank: float
    exact_clause_match: bool


class SearchOut(BaseModel):
    """Hybrid search response payload."""

    query: str
    as_on: date | None
    top_k: int
    best_rrf_score: float
    best_vector_sim: float
    matched_clauses: list[str]
    chunks: list[SearchChunkOut]


@router.get("/search", response_model=SearchOut)
def search_documents(
    q: str = Query(..., min_length=1),
    as_on: date | None = Query(None),
    top_k: int = Query(5, ge=1, le=20),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SearchOut:
    """Run hybrid SQL-guarded search for the authenticated caller."""
    result = search(q, current_user, as_on=as_on, top_k=top_k, db=db)
    return SearchOut(
        query=result.query,
        as_on=result.as_on,
        top_k=result.top_k,
        best_rrf_score=result.best_rrf_score,
        best_vector_sim=result.best_vector_sim,
        matched_clauses=result.matched_clauses,
        chunks=[
            SearchChunkOut(
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                doc_group_id=c.doc_group_id,
                title=c.title,
                doc_type=c.doc_type,
                effective_date=c.effective_date,
                page_start=c.page_start,
                page_end=c.page_end,
                clause_no=c.clause_no,
                heading_path=c.heading_path,
                chunk_type=c.chunk_type,
                text=c.text,
                bboxes=c.bboxes,
                rrf_score=c.rrf_score,
                vector_sim=c.vector_sim,
                keyword_rank=c.keyword_rank,
                exact_clause_match=c.exact_clause_match,
            )
            for c in result.chunks
        ],
    )
