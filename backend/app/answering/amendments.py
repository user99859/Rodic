"""Latest-rule-wins amendment resolution inside the SQL access filter."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.access import chunk_access_filter, document_access_filter
from app.db.models import Amendment, Chunk, Document, User
from app.retrieval.search import RetrievedChunk


@dataclass
class PassageContext:
    """Retrieved chunk enriched with [P#] label and amendment status."""

    label: str
    chunk: RetrievedChunk
    status_label: str = "ACTIVE"  # or "SUPERSEDED by <circular>, effective <date>"


def _chunk_to_retrieved(chunk: Chunk, doc: Document) -> RetrievedChunk:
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
    )


def _fetch_accessible_circular_chunks(
    db: Session,
    circular_doc_id: int,
    user: User,
    cutoff: date,
) -> list[RetrievedChunk]:
    rows = db.execute(
        select(Chunk, Document)
        .join(Document, Chunk.document_id == Document.id)
        .where(
            chunk_access_filter(user),
            Document.id == circular_doc_id,
            Document.effective_date <= cutoff,
        )
        .order_by(Chunk.page_start.asc(), Chunk.id.asc())
    ).all()
    return [_chunk_to_retrieved(c, d) for c, d in rows]


def _fetch_accessible_target_clause_chunks(
    db: Session,
    target_doc_group_id: str,
    target_clause: str,
    user: User,
    cutoff: date,
) -> list[RetrievedChunk]:
    rows = db.execute(
        select(Chunk, Document)
        .join(Document, Chunk.document_id == Document.id)
        .where(
            chunk_access_filter(user),
            Document.doc_group_id == target_doc_group_id,
            Document.effective_date <= cutoff,
            Chunk.clause_no == target_clause,
        )
        .order_by(Chunk.page_start.asc(), Chunk.id.asc())
    ).all()
    return [_chunk_to_retrieved(c, d) for c, d in rows]


def _latest_active_amendments_for_target(
    db: Session,
    target_doc_group_id: str,
    target_clause: str,
    user: User,
    cutoff: date,
) -> list[tuple[Amendment, Document]]:
    """Return active amendments for (doc_group, clause) newest effective_date first."""
    return db.execute(
        select(Amendment, Document)
        .join(Document, Amendment.circular_document_id == Document.id)
        .where(
            document_access_filter(user),
            Amendment.target_doc_group_id == target_doc_group_id,
            Amendment.target_clause == target_clause,
            Amendment.effective_date <= cutoff,
        )
        .order_by(Amendment.effective_date.desc(), Amendment.id.desc())
    ).all()


def resolve_amendments(
    db: Session,
    retrieved: list[RetrievedChunk],
    user: User,
    as_on: date | None = None,
) -> list[PassageContext]:
    """Attach winning circular chunks or original target clause chunks and mark superseded ones.

    Every amendment and chunk lookup enforces chunk_access_filter / document_access_filter
    and respects effective_date <= (as_on or today). If multiple amendments target the same
    clause, the latest effective_date wins.
    """
    cutoff = as_on or date.today()
    ordered_chunks: list[RetrievedChunk] = []
    seen_ids: set[int] = set()
    status_by_chunk_id: dict[int, str] = {}

    def add_chunk(item: RetrievedChunk) -> None:
        if item.chunk_id not in seen_ids:
            ordered_chunks.append(item)
            seen_ids.add(item.chunk_id)

    for chunk in retrieved:
        add_chunk(chunk)

        # Case 1: Original clause retrieved -> check if active circulars amend it
        if chunk.clause_no:
            active = _latest_active_amendments_for_target(
                db, chunk.doc_group_id, chunk.clause_no, user, cutoff
            )
            if active:
                win_amend, win_doc = active[0]
                status_by_chunk_id[chunk.chunk_id] = (
                    f"SUPERSEDED by {win_doc.title}, effective {win_amend.effective_date.isoformat()}"
                )
                for circ_chunk in _fetch_accessible_circular_chunks(db, win_doc.id, user, cutoff):
                    add_chunk(circ_chunk)
                    status_by_chunk_id.setdefault(circ_chunk.chunk_id, "ACTIVE (Latest Amendment)")

        # Case 2: Circular chunk retrieved first -> pull in original target clause AND latest circular
        circ_amendments = db.execute(
            select(Amendment, Document)
            .join(Document, Amendment.circular_document_id == Document.id)
            .where(
                document_access_filter(user),
                Amendment.circular_document_id == chunk.document_id,
                Amendment.effective_date <= cutoff,
            )
        ).all()

        for amend, _circ_doc in circ_amendments:
            all_for_target = _latest_active_amendments_for_target(
                db, amend.target_doc_group_id, amend.target_clause, user, cutoff
            )
            if not all_for_target:
                continue
            win_amend, win_doc = all_for_target[0]
            if win_doc.id != chunk.document_id:
                status_by_chunk_id[chunk.chunk_id] = (
                    f"SUPERSEDED by {win_doc.title}, effective {win_amend.effective_date.isoformat()}"
                )
                for newer_chunk in _fetch_accessible_circular_chunks(db, win_doc.id, user, cutoff):
                    add_chunk(newer_chunk)
                    status_by_chunk_id.setdefault(newer_chunk.chunk_id, "ACTIVE (Latest Amendment)")
            else:
                status_by_chunk_id[chunk.chunk_id] = "ACTIVE (Latest Amendment)"

            orig_chunks = _fetch_accessible_target_clause_chunks(
                db, amend.target_doc_group_id, amend.target_clause, user, cutoff
            )
            for orig in orig_chunks:
                add_chunk(orig)
                status_by_chunk_id[orig.chunk_id] = (
                    f"SUPERSEDED by {win_doc.title}, effective {win_amend.effective_date.isoformat()}"
                )

    return [
        PassageContext(
            label=f"P{idx}",
            chunk=ch,
            status_label=status_by_chunk_id.get(ch.chunk_id, "ACTIVE"),
        )
        for idx, ch in enumerate(ordered_chunks, start=1)
    ]
