"""Phase 2 ingestion, chunking, OCR, upload/replace, and access tests."""

from __future__ import annotations

import pathlib
from collections.abc import Generator
from datetime import date

import fitz
import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.core.config import Settings
from app.db.models import Amendment, Chunk, Document, User
from app.db.seed import DEFAULT_SEED_PASSWORD
from app.db.session import SessionLocal
from app.ingestion.chunker import build_chunks, count_tokens
from app.ingestion.embedder import FakeEmbedder
from app.ingestion.loader import load_manifest_if_needed
from app.ingestion.pdf_extractor import extract_document
from app.ingestion.pipeline import process_document


@pytest.fixture()
def created_doc_groups() -> Generator[list[str], None, None]:
    """Track test doc_group_ids and remove their DB rows + uploaded files after the test."""
    groups: list[str] = []
    yield groups
    if not groups:
        return
    with SessionLocal() as db:
        docs = db.scalars(select(Document).where(Document.doc_group_id.in_(groups))).all()
        paths = [pathlib.Path(d.file_path) for d in docs]
        if docs:
            db.execute(delete(Document).where(Document.doc_group_id.in_(groups)))
            db.commit()
    for p in paths:
        if p.exists():
            p.unlink(missing_ok=True)


def _login_headers(client: TestClient, email: str) -> dict[str, str]:
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": DEFAULT_SEED_PASSWORD},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _make_sample_pdf(path: pathlib.Path, pages_text: list[str]) -> None:
    doc = fitz.open()
    for text in pages_text:
        page = doc.new_page()
        y = 60
        for line in text.split("\n"):
            page.insert_text((50, y), line, fontsize=11)
            y += 18
    doc.save(path)
    doc.close()


def _make_table_pdf(path: pathlib.Path) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 50), "2.1 Quality Control Table", fontsize=12)
    headers = ["Layer", "Test", "Frequency"]
    rows = [
        ["WMM", "Field Dry Density", "1 per 1000 m2"],
        ["DBM", "Core Density", "1 per 700 m2"],
    ]
    y = 80
    for r_idx, row in enumerate([headers] + rows):
        x = 50
        for cell in row:
            rect = fitz.Rect(x, y, x + 150, y + 24)
            page.draw_rect(rect, color=(0, 0, 0), width=0.8)
            page.insert_text((x + 6, y + 16), cell, fontsize=9.5)
            x += 150
        y += 24
    doc.save(path)
    doc.close()


def _make_scanned_pdf(path: pathlib.Path, ocr_text: str) -> None:
    tmp = fitz.open()
    p = tmp.new_page()
    p.insert_text((60, 120), ocr_text, fontsize=16)
    pix = p.get_pixmap(dpi=300)
    png_bytes = pix.tobytes("png")
    tmp.close()

    out = fitz.open()
    page = out.new_page()
    page.insert_image(fitz.Rect(0, 0, page.rect.width, page.rect.height), stream=png_bytes)
    out.save(path)
    out.close()


def test_loader_restores_missing_manifest_pdf(
    tmp_path: pathlib.Path,
    created_doc_groups: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Existing seed rows get their bundled PDF restored after ephemeral storage resets."""
    import app.ingestion.loader as loader

    doc_group_id = "grp-restorable-seed-test"
    source_pdf = tmp_path / "sample_pdfs" / "sample.pdf"
    source_pdf.parent.mkdir()
    source_pdf.write_bytes(b"%PDF-1.4 sample")
    manifest_path = tmp_path / "manifest.yaml"
    manifest_path.write_text(
        yaml.safe_dump(
            {
                "documents": [
                    {
                        "filename": source_pdf.name,
                        "doc_group_id": doc_group_id,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    upload_dir = tmp_path / "uploads"
    missing_path = upload_dir / "previous-upload.pdf"
    monkeypatch.setattr(
        loader,
        "get_settings",
        lambda: Settings(upload_dir=str(upload_dir)),
    )

    with SessionLocal() as db:
        doc = Document(
            doc_group_id=doc_group_id,
            version=1,
            title="Restorable seed document",
            doc_type="spec",
            issue_date=date(2025, 1, 1),
            effective_date=date(2025, 1, 1),
            status="queued",
            is_current=False,
            file_path=str(missing_path),
        )
        db.add(doc)
        db.commit()
        created_doc_groups.append(doc_group_id)

        assert load_manifest_if_needed(db, manifest_path) == 0
        db.refresh(doc)
        restored_path = pathlib.Path(doc.file_path)
        assert restored_path.is_file()
        assert restored_path.read_bytes() == source_pdf.read_bytes()


def test_chunker_preserves_table_in_one_chunk_and_extracts_clauses(tmp_path: pathlib.Path) -> None:
    """Tables stay in one chunk with Row: lines; clause numbers and page numbers are kept."""
    table_pdf = tmp_path / "table.pdf"
    _make_table_pdf(table_pdf)

    pages = extract_document(str(table_pdf))
    chunks = build_chunks(pages)

    table_chunks = [c for c in chunks if c.chunk_type == "table"]
    assert len(table_chunks) == 1
    tc = table_chunks[0]
    assert tc.page_start == 1
    assert tc.page_end == 1
    assert tc.clause_no == "2.1"
    assert "Cols: Layer | Test | Frequency" in tc.text
    assert "Row: Layer=WMM | Test=Field Dry Density | Frequency=1 per 1000 m2" in tc.text
    assert "Row: Layer=DBM | Test=Core Density | Frequency=1 per 700 m2" in tc.text


def test_chunker_never_crosses_clause_headings_and_keeps_page_numbers(tmp_path: pathlib.Path) -> None:
    """Clause headings flush the buffer cleanly; long clauses respect 300-500 token chunks."""
    long_sentence = "Wet Mix Macadam shall be compacted uniformly with a vibratory roller. " * 25
    pdf_path = tmp_path / "clauses.pdf"
    _make_sample_pdf(
        pdf_path,
        [
            f"4.12.3 WMM Compaction\n{long_sentence}",
            "5.3.2 DBM Mixing\nDense Bituminous Macadam uses VG-40 binder.",
        ],
    )

    pages = extract_document(str(pdf_path))
    chunks = build_chunks(pages)

    assert len(chunks) >= 2
    assert any(c.clause_no == "4.12.3" and c.page_start == 1 for c in chunks)
    dbm_chunks = [c for c in chunks if c.clause_no == "5.3.2"]
    assert len(dbm_chunks) == 1
    assert dbm_chunks[0].page_start == 2
    assert "4.12.3" not in dbm_chunks[0].text
    for c in chunks:
        if c.chunk_type == "text":
            assert count_tokens(c.text) <= 520


def test_ocr_extracts_text_and_scaled_bboxes_from_scanned_page(tmp_path: pathlib.Path) -> None:
    """Image-only scanned pages yield non-empty OCR text and PDF-scaled bounding boxes."""
    scan_pdf = tmp_path / "scan.pdf"
    _make_scanned_pdf(scan_pdf, "Borehole BH-07 bedrock depth 6.8 meters")

    pages = extract_document(str(scan_pdf))
    assert len(pages) == 1
    assert pages[0].used_ocr is True
    combined = " ".join(b.text for b in pages[0].blocks)
    assert "BH-07" in combined or "6.8" in combined or "bedrock" in combined.lower()
    for blk in pages[0].blocks:
        x0, y0, x1, y1 = blk.bbox
        assert 0 <= x0 < x1 <= 600
        assert 0 <= y0 < y1 <= 850


def test_upload_corrupt_pdf_marks_failed_with_readable_reason(
    client: TestClient,
    created_doc_groups: list[str],
) -> None:
    """A corrupt PDF passing magic-byte check reaches status=failed with a readable reason."""
    headers = _login_headers(client, "admin@demo.test")
    corrupt_bytes = b"%PDF-1.4\nthis-is-corrupt-garbage-not-valid-xref"

    resp = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("corrupt.pdf", corrupt_bytes, "application/pdf")},
        data={
            "doc_type": "other",
            "issue_date": "2025-05-01",
            "effective_date": "2025-05-01",
            "package_code": "all",
            "title": "Corrupt Test PDF",
        },
    )
    assert resp.status_code == 202
    created_doc_groups.append(resp.json()["doc_group_id"])
    doc_id = resp.json()["document_id"]

    with SessionLocal() as db:
        processed = process_document(db, doc_id, embedder=FakeEmbedder())
        assert processed.status == "failed"
        assert processed.is_current is False
        assert processed.fail_reason is not None
        assert "Corrupt" in processed.fail_reason or "PDF" in processed.fail_reason


def test_upload_non_pdf_rejected_with_400(client: TestClient) -> None:
    """Non-PDF payloads lacking %PDF- magic bytes are rejected at upload time."""
    headers = _login_headers(client, "admin@demo.test")
    resp = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("evil.pdf", b"#!/bin/sh\nrm -rf /", "application/pdf")},
        data={
            "doc_type": "other",
            "issue_date": "2025-05-01",
            "effective_date": "2025-05-01",
            "package_code": "all",
        },
    )
    assert resp.status_code == 400


def test_circular_upload_creates_amendment_and_atomic_replace_removes_old_chunks(
    client: TestClient,
    tmp_path: pathlib.Path,
    created_doc_groups: list[str],
) -> None:
    """Replacing a document deletes old chunks, flips is_current, and keeps failed v3 safe."""
    headers = _login_headers(client, "admin@demo.test")

    v1_path = tmp_path / "spec_v1.pdf"
    _make_sample_pdf(v1_path, ["4.12.3 Old Specification Rule\nOLD_RULE_TEXT_98_PERCENT"])

    resp_v1 = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("spec_v1.pdf", v1_path.read_bytes(), "application/pdf")},
        data={
            "doc_type": "spec",
            "issue_date": "2025-01-01",
            "effective_date": "2025-01-10",
            "package_code": "all",
            "title": "Replaceable Spec",
        },
    )
    assert resp_v1.status_code == 202
    v1_data = resp_v1.json()
    group_id = v1_data["doc_group_id"]
    created_doc_groups.append(group_id)

    with SessionLocal() as db:
        d1 = process_document(db, v1_data["document_id"], embedder=FakeEmbedder())
        assert d1.status == "ready"
        assert d1.is_current is True

    # Upload circular amending the spec
    circ_path = tmp_path / "circ.pdf"
    _make_sample_pdf(circ_path, ["Circular 99 amending Clause 4.12.3"])
    resp_circ = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": ("circ.pdf", circ_path.read_bytes(), "application/pdf")},
        data={
            "doc_type": "circular",
            "issue_date": "2025-06-01",
            "effective_date": "2025-06-15",
            "package_code": "all",
            "target_doc_group_id": group_id,
            "target_clause": "4.12.3",
            "change_summary": "Updated density",
        },
    )
    assert resp_circ.status_code == 202
    created_doc_groups.append(resp_circ.json()["doc_group_id"])
    with SessionLocal() as db:
        amend = db.scalar(
            select(Amendment).where(Amendment.circular_document_id == resp_circ.json()["document_id"])
        )
        assert amend is not None
        assert amend.target_doc_group_id == group_id
        assert amend.target_clause == "4.12.3"

    # Replace v1 with v2
    v2_path = tmp_path / "spec_v2.pdf"
    _make_sample_pdf(v2_path, ["4.12.3 Corrected Specification Rule\nNEW_RULE_TEXT_99_PERCENT"])
    resp_v2 = client.post(
        f"/api/documents/{group_id}/replace",
        headers=headers,
        files={"file": ("spec_v2.pdf", v2_path.read_bytes(), "application/pdf")},
    )
    assert resp_v2.status_code == 202
    v2_id = resp_v2.json()["document_id"]

    with SessionLocal() as db:
        d2 = process_document(db, v2_id, embedder=FakeEmbedder())
        assert d2.status == "ready"
        assert d2.is_current is True

        d1_refreshed = db.scalar(select(Document).where(Document.id == v1_data["document_id"]))
        assert d1_refreshed is not None
        assert d1_refreshed.is_current is False

        old_chunks = db.scalars(
            select(Chunk).where(Chunk.document_id == v1_data["document_id"])
        ).all()
        assert old_chunks == []

        new_chunks = db.scalars(select(Chunk).where(Chunk.document_id == v2_id)).all()
        assert any("NEW_RULE_TEXT_99_PERCENT" in c.text for c in new_chunks)

    # Attempt v3 with corrupt PDF -> v2 must stay live
    resp_v3 = client.post(
        f"/api/documents/{group_id}/replace",
        headers=headers,
        files={"file": ("spec_v3.pdf", b"%PDF-1.4\nbad-corrupt-v3", "application/pdf")},
    )
    assert resp_v3.status_code == 202
    v3_id = resp_v3.json()["document_id"]

    with SessionLocal() as db:
        d3 = process_document(db, v3_id, embedder=FakeEmbedder())
        assert d3.status == "failed"
        assert d3.is_current is False
        d2_still_live = db.scalar(select(Document).where(Document.id == v2_id))
        assert d2_still_live is not None
        assert d2_still_live.is_current is True


def test_pdf_file_endpoint_enforces_package_access(
    client: TestClient,
    tmp_path: pathlib.Path,
    created_doc_groups: list[str],
) -> None:
    """Engineer in PKG-1 cannot download a PKG-2 PDF via /api/documents/{id}/file."""
    admin_hdrs = _login_headers(client, "admin@demo.test")
    eng1_hdrs = _login_headers(client, "eng1@demo.test")
    eng2_hdrs = _login_headers(client, "eng2@demo.test")

    p2_pdf = tmp_path / "pkg2_secret.pdf"
    _make_sample_pdf(p2_pdf, ["Package 2 confidential minutes"])
    up = client.post(
        "/api/documents/upload",
        headers=admin_hdrs,
        files={"file": ("pkg2_secret.pdf", p2_pdf.read_bytes(), "application/pdf")},
        data={
            "doc_type": "minutes",
            "issue_date": "2025-05-01",
            "effective_date": "2025-05-01",
            "package_code": "PKG-2",
            "title": "PKG-2 Only Test",
        },
    )
    assert up.status_code == 202
    created_doc_groups.append(up.json()["doc_group_id"])
    doc_id = up.json()["document_id"]
    with SessionLocal() as db:
        process_document(db, doc_id, embedder=FakeEmbedder())

    assert client.get(f"/api/documents/{doc_id}/file", headers=eng1_hdrs).status_code == 404
    assert client.get(f"/api/documents/{doc_id}/file", headers=eng2_hdrs).status_code == 200
