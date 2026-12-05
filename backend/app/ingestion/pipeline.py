"""Document indexing pipeline with atomic version replacement."""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import Chunk, Document, Job
from app.ingestion.chunker import build_chunks
from app.ingestion.embedder import Embedder, get_embedder
from app.ingestion.pdf_extractor import extract_document


def process_document(
    db: Session,
    document_id: int,
    embedder: Embedder | None = None,
) -> Document:
    """Extract, chunk, embed, and atomically activate one Document version.

    If the document shares a doc_group_id with an older active version, the old
    chunks are deleted and old is_current flags flipped to False inside the same
    transaction that activates the new version. On any failure, the old version
    remains live and the failed version records a human-readable fail_reason.
    """
    doc = db.scalar(select(Document).where(Document.id == document_id))
    if doc is None:
        raise ValueError(f"Document id={document_id} not found")

    doc.status = "processing"
    doc.fail_reason = None
    db.commit()

    active_embedder = embedder or get_embedder()

    try:
        pages = extract_document(doc.file_path)
        drafts = build_chunks(pages)
        if not drafts:
            raise ValueError("No extractable text or table content found in PDF")

        embeddings = active_embedder.embed_texts([d.text for d in drafts])

        # Perform replacement + chunk insertion atomically
        old_docs = db.scalars(
            select(Document).where(
                Document.doc_group_id == doc.doc_group_id,
                Document.id != doc.id,
                Document.is_current.is_(True),
            )
        ).all()
        old_ids = [old.id for old in old_docs]

        if old_ids:
            db.execute(delete(Chunk).where(Chunk.document_id.in_(old_ids)))
            for old in old_docs:
                old.is_current = False

        # Ensure idempotency if re-processing the same document_id
        db.execute(delete(Chunk).where(Chunk.document_id == doc.id))

        for draft, vec in zip(drafts, embeddings, strict=True):
            db.add(
                Chunk(
                    document_id=doc.id,
                    page_start=draft.page_start,
                    page_end=draft.page_end,
                    clause_no=draft.clause_no,
                    heading_path=draft.heading_path,
                    chunk_type=draft.chunk_type,
                    text=draft.text,
                    embedding=vec,
                    bboxes=draft.bboxes,
                    package_id=doc.package_id,
                    is_current=True,
                )
            )

        doc.status = "ready"
        doc.is_current = True
        doc.fail_reason = None

        jobs = db.scalars(
            select(Job).where(Job.document_id == doc.id, Job.status == "processing")
        ).all()
        for job in jobs:
            job.status = "done"
            job.error = None

        db.commit()
        db.refresh(doc)
        return doc
    except Exception as exc:
        db.rollback()
        reason = str(exc).strip() or exc.__class__.__name__
        reason = reason[:1000]

        failed_doc = db.scalar(select(Document).where(Document.id == document_id))
        if failed_doc is not None:
            failed_doc.status = "failed"
            failed_doc.is_current = False
            failed_doc.fail_reason = reason

        jobs = db.scalars(
            select(Job).where(Job.document_id == document_id, Job.status == "processing")
        ).all()
        for job in jobs:
            job.status = "failed"
            job.error = reason

        db.commit()
        if failed_doc is not None:
            db.refresh(failed_doc)
            return failed_doc
        raise
