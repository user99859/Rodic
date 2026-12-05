"""Document upload, replace, listing, status polling, and access-checked PDF download."""

from __future__ import annotations

import pathlib
import re
import uuid
from datetime import date, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_role
from app.core.access import document_access_filter
from app.core.config import get_settings
from app.db.models import Amendment, Document, Job, Package, User
from app.db.session import get_db

router = APIRouter(prefix="/api", tags=["documents"])

ALLOWED_DOC_TYPES = {"contract", "spec", "quality_manual", "circular", "minutes", "other"}
SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class DocumentOut(BaseModel):
    """Public metadata for a document version."""

    id: int
    doc_group_id: str
    version: int
    title: str
    doc_type: str
    issue_date: date
    effective_date: date
    package_code: str
    status: str
    fail_reason: str | None
    is_current: bool
    created_at: datetime


class UploadResponse(BaseModel):
    """Response returned immediately when a document upload is queued."""

    document_id: int
    doc_group_id: str
    version: int
    status: str
    job_id: int


def _serialize_document(doc: Document, pkg_code_map: dict[int, str]) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        doc_group_id=doc.doc_group_id,
        version=doc.version,
        title=doc.title,
        doc_type=doc.doc_type,
        issue_date=doc.issue_date,
        effective_date=doc.effective_date,
        package_code=pkg_code_map.get(doc.package_id, "all") if doc.package_id else "all",
        status=doc.status,
        fail_reason=doc.fail_reason,
        is_current=doc.is_current,
        created_at=doc.created_at,
    )


def _resolve_package_id(db: Session, package_code: str | None) -> int | None:
    if not package_code or package_code.strip().lower() == "all":
        return None
    pkg = db.scalar(select(Package).where(Package.code == package_code.strip()))
    if pkg is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown package code: {package_code}",
        )
    return pkg.id


async def _save_validated_pdf(file: UploadFile, doc_group_id: str, version: int) -> pathlib.Path:
    """Validate PDF magic bytes, size limit, and write safely inside UPLOAD_DIR."""
    settings = get_settings()
    max_bytes = settings.max_upload_mb * 1024 * 1024

    raw_name = pathlib.Path(file.filename or "upload.pdf").name
    if not raw_name.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only .pdf files are accepted",
        )

    content = await file.read()
    if len(content) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded PDF file is empty",
        )
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"PDF exceeds maximum allowed size of {settings.max_upload_mb} MB",
        )
    if b"%PDF-" not in content[:1024]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid PDF: missing %PDF- magic header",
        )

    safe_name = SAFE_FILENAME_RE.sub("_", raw_name).strip("._") or "document.pdf"
    upload_dir = pathlib.Path(settings.upload_dir).resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)
    target_path = (upload_dir / f"{doc_group_id}_v{version}_{uuid.uuid4().hex[:8]}_{safe_name}").resolve()
    if target_path.parent != upload_dir:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsafe file path")

    target_path.write_bytes(content)
    return target_path


def _package_code_map(db: Session) -> dict[int, str]:
    return {pkg.id: pkg.code for pkg in db.scalars(select(Package)).all()}


@router.get("/documents", response_model=list[DocumentOut])
def list_visible_documents(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DocumentOut]:
    """Return active current documents filtered by the caller's package permissions."""
    response.headers["Cache-Control"] = "no-store"
    docs = db.scalars(
        select(Document)
        .where(document_access_filter(current_user))
        .order_by(Document.id.asc())
    ).all()
    pkg_map = _package_code_map(db)
    return [_serialize_document(d, pkg_map) for d in docs]


@router.get("/admin/documents", response_model=list[DocumentOut])
def list_all_documents_admin(
    response: Response,
    _: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> list[DocumentOut]:
    """Return all document versions and indexing statuses for the admin management UI."""
    response.headers["Cache-Control"] = "no-store"
    docs = db.scalars(select(Document).order_by(Document.id.desc())).all()
    pkg_map = _package_code_map(db)
    return [_serialize_document(d, pkg_map) for d in docs]


@router.get("/documents/{document_id}/status", response_model=DocumentOut)
def get_document_status(
    document_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentOut:
    """Return status for a single document (admins see all; others only permitted current docs)."""
    if current_user.role == "admin":
        doc = db.scalar(select(Document).where(Document.id == document_id))
    else:
        doc = db.scalar(
            select(Document).where(Document.id == document_id, document_access_filter(current_user))
        )
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return _serialize_document(doc, _package_code_map(db))


@router.get("/documents/{document_id}/file")
def download_document_pdf(
    document_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Serve the PDF file strictly gated by document_access_filter."""
    doc = db.scalar(
        select(Document).where(Document.id == document_id, document_access_filter(current_user))
    )
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    pdf_path = pathlib.Path(doc.file_path)
    if not pdf_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="PDF file missing on disk")
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        filename=pdf_path.name,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/documents/upload", response_model=UploadResponse, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    file: UploadFile = File(...),
    doc_type: str = Form(...),
    issue_date: date = Form(...),
    effective_date: date = Form(...),
    package_code: str = Form("all"),
    title: str | None = Form(None),
    doc_group_id: str | None = Form(None),
    target_doc_group_id: str | None = Form(None),
    target_clause: str | None = Form(None),
    change_summary: str | None = Form(None),
    current_user: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> UploadResponse:
    """Upload a new PDF (or new version if doc_group_id is given) and queue indexing."""
    normalized_type = doc_type.strip().lower()
    if normalized_type not in ALLOWED_DOC_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid doc_type. Allowed: {sorted(ALLOWED_DOC_TYPES)}",
        )
    if normalized_type == "circular" and (not target_doc_group_id or not target_clause):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Circulars require target_doc_group_id and target_clause",
        )

    package_id = _resolve_package_id(db, package_code)

    group_id = (doc_group_id or "").strip() or f"grp-{uuid.uuid4().hex[:8]}"
    max_ver = db.scalar(
        select(func.max(Document.version)).where(Document.doc_group_id == group_id)
    )
    version = int(max_ver or 0) + 1

    saved_path = await _save_validated_pdf(file, group_id, version)
    resolved_title = (title or "").strip() or pathlib.Path(file.filename or "Document").stem

    doc = Document(
        doc_group_id=group_id,
        version=version,
        title=resolved_title,
        doc_type=normalized_type,
        issue_date=issue_date,
        effective_date=effective_date,
        package_id=package_id,
        status="queued",
        is_current=False,
        file_path=str(saved_path),
        uploaded_by=current_user.id,
    )
    db.add(doc)
    db.flush()

    if normalized_type == "circular" and target_doc_group_id and target_clause:
        db.add(
            Amendment(
                circular_document_id=doc.id,
                target_doc_group_id=target_doc_group_id.strip(),
                target_clause=target_clause.strip(),
                effective_date=effective_date,
                change_summary=(change_summary or "").strip() or None,
            )
        )

    job = Job(document_id=doc.id, status="queued")
    db.add(job)
    db.commit()
    db.refresh(doc)
    db.refresh(job)

    return UploadResponse(
        document_id=doc.id,
        doc_group_id=doc.doc_group_id,
        version=doc.version,
        status=doc.status,
        job_id=job.id,
    )


@router.post(
    "/documents/{doc_group_id}/replace",
    response_model=UploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def replace_document(
    doc_group_id: str,
    file: UploadFile = File(...),
    title: str | None = Form(None),
    issue_date: date | None = Form(None),
    effective_date: date | None = Form(None),
    package_code: str | None = Form(None),
    target_doc_group_id: str | None = Form(None),
    target_clause: str | None = Form(None),
    change_summary: str | None = Form(None),
    current_user: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> UploadResponse:
    """Upload version N+1 of an existing logical document and queue atomic replacement."""
    latest = db.scalar(
        select(Document)
        .where(Document.doc_group_id == doc_group_id)
        .order_by(Document.version.desc())
        .limit(1)
    )
    if latest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document group '{doc_group_id}' not found",
        )

    new_version = latest.version + 1
    saved_path = await _save_validated_pdf(file, doc_group_id, new_version)
    pkg_id = latest.package_id if package_code is None else _resolve_package_id(db, package_code)
    eff_date = effective_date or latest.effective_date

    new_doc = Document(
        doc_group_id=doc_group_id,
        version=new_version,
        title=(title or "").strip() or latest.title,
        doc_type=latest.doc_type,
        issue_date=issue_date or date.today(),
        effective_date=eff_date,
        package_id=pkg_id,
        status="queued",
        is_current=False,
        file_path=str(saved_path),
        uploaded_by=current_user.id,
    )
    db.add(new_doc)
    db.flush()

    if latest.doc_type == "circular":
        if target_doc_group_id and target_clause:
            db.add(
                Amendment(
                    circular_document_id=new_doc.id,
                    target_doc_group_id=target_doc_group_id.strip(),
                    target_clause=target_clause.strip(),
                    effective_date=eff_date,
                    change_summary=(change_summary or "").strip() or None,
                )
            )
        else:
            prev_amendments = db.scalars(
                select(Amendment).where(Amendment.circular_document_id == latest.id)
            ).all()
            for amend in prev_amendments:
                db.add(
                    Amendment(
                        circular_document_id=new_doc.id,
                        target_doc_group_id=amend.target_doc_group_id,
                        target_clause=amend.target_clause,
                        effective_date=eff_date,
                        change_summary=(change_summary or "").strip() or amend.change_summary,
                    )
                )

    job = Job(document_id=new_doc.id, status="queued")
    db.add(job)
    db.commit()
    db.refresh(new_doc)
    db.refresh(job)

    return UploadResponse(
        document_id=new_doc.id,
        doc_group_id=new_doc.doc_group_id,
        version=new_doc.version,
        status=new_doc.status,
        job_id=job.id,
    )
