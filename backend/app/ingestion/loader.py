"""Idempotent loader that enqueues sample PDFs from data/manifest.yaml on boot."""

from __future__ import annotations

import pathlib
import shutil
from datetime import date

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Amendment, Document, Job, Package, User
from app.db.session import SessionLocal


def load_manifest_if_needed(db: Session, manifest_path: pathlib.Path | None = None) -> int:
    """Insert Document, Amendment, and queued Job rows for any unloaded manifest entries."""
    settings = get_settings()
    resolved_manifest = manifest_path or pathlib.Path("/app/data/manifest.yaml")
    if not resolved_manifest.exists():
        # Fallback for local execution from repo root
        local_candidate = pathlib.Path(__file__).resolve().parents[3] / "data" / "manifest.yaml"
        if local_candidate.exists():
            resolved_manifest = local_candidate
        else:
            return 0

    data = yaml.safe_load(resolved_manifest.read_text(encoding="utf-8")) or {}
    entries = data.get("documents", [])
    if not entries:
        return 0

    upload_dir = pathlib.Path(settings.upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    pdf_root = resolved_manifest.parent / "sample_pdfs"

    admin_user = db.scalar(select(User).where(User.role == "admin").order_by(User.id.asc()))
    pkg_map = {pkg.code: pkg.id for pkg in db.scalars(select(Package)).all()}

    added = 0
    for item in entries:
        doc_group_id = item["doc_group_id"]
        src_pdf = pdf_root / item["filename"]
        existing = db.scalar(
            select(Document)
            .where(Document.doc_group_id == doc_group_id)
            .order_by(Document.version.asc())
            .limit(1)
        )
        if existing is not None:
            if (
                existing.version == 1
                and not pathlib.Path(existing.file_path).is_file()
                and src_pdf.is_file()
            ):
                dest_pdf = upload_dir / f"{doc_group_id}_v1_{item['filename']}"
                shutil.copy2(src_pdf, dest_pdf)
                existing.file_path = str(dest_pdf)
            continue

        if not src_pdf.exists():
            continue

        dest_pdf = upload_dir / f"{doc_group_id}_v1_{item['filename']}"
        shutil.copy2(src_pdf, dest_pdf)

        pkg_code = item.get("package", "all")
        package_id = None if not pkg_code or pkg_code.lower() == "all" else pkg_map.get(pkg_code)

        doc = Document(
            doc_group_id=doc_group_id,
            version=1,
            title=item["title"],
            doc_type=item["doc_type"],
            issue_date=date.fromisoformat(str(item["issue_date"])),
            effective_date=date.fromisoformat(str(item["effective_date"])),
            package_id=package_id,
            status="queued",
            is_current=False,
            file_path=str(dest_pdf),
            uploaded_by=admin_user.id if admin_user else None,
        )
        db.add(doc)
        db.flush()

        amend = item.get("amendment")
        if amend:
            db.add(
                Amendment(
                    circular_document_id=doc.id,
                    target_doc_group_id=amend["target_doc_group_id"],
                    target_clause=str(amend["target_clause"]),
                    effective_date=date.fromisoformat(str(amend["effective_date"])),
                    change_summary=amend.get("change_summary"),
                )
            )

        db.add(Job(document_id=doc.id, status="queued"))
        added += 1

    db.commit()
    return added


def main() -> None:
    """CLI entrypoint called on API startup."""
    with SessionLocal() as db:
        count = load_manifest_if_needed(db)
        print(f"Loaded {count} new sample document(s) from manifest.yaml")


if __name__ == "__main__":
    main()
