"""Phase 3 retrieval tests: hybrid RRF, exact clause path, as_on filter, and SQL access control."""

from __future__ import annotations

import pathlib
from collections.abc import Generator
from datetime import date

import fitz
import pytest
import yaml
from sqlalchemy import delete, select

from app.core.security import hash_password
from app.db.models import Chunk, Document, Package, User
from app.db.session import SessionLocal
from app.ingestion.embedder import FakeEmbedder
from app.ingestion.pipeline import process_document
from app.retrieval.search import extract_clause_numbers, search


def _write_pdf(path: pathlib.Path, text: str) -> None:
    doc = fitz.open()
    page = doc.new_page()
    y = 60
    for line in text.split("\n"):
        page.insert_text((50, y), line, fontsize=11)
        y += 18
    doc.save(path)
    doc.close()


@pytest.fixture()
def isolated_retrieval_corpus(
    tmp_path: pathlib.Path,
) -> Generator[dict[str, object], None, None]:
    """Create temporary PKG-1, PKG-2, and global documents + a dual-package engineer."""
    embedder = FakeEmbedder()
    created_groups = [
        "grp-test-ret-p1",
        "grp-test-ret-p2",
        "grp-test-ret-all",
        "grp-test-ret-future",
    ]
    created_users: list[str] = ["eng12_test@demo.test"]
    pdf_paths: list[pathlib.Path] = []

    with SessionLocal() as db:
        pkg1 = db.scalar(select(Package).where(Package.code == "PKG-1"))
        pkg2 = db.scalar(select(Package).where(Package.code == "PKG-2"))
        assert pkg1 is not None and pkg2 is not None

        # Multi-package engineer (assigned to both PKG-1 and PKG-2)
        dual_eng = db.scalar(select(User).where(User.email == "eng12_test@demo.test"))
        if dual_eng is None:
            dual_eng = User(
                email="eng12_test@demo.test",
                password_hash=hash_password("Demo@1234"),
                role="engineer",
                packages=[pkg1, pkg2],
            )
            db.add(dual_eng)
            db.commit()

        docs_spec = [
            (
                "grp-test-ret-p1",
                "PKG-1 Test Minutes",
                "minutes",
                pkg1.id,
                date(2025, 3, 1),
                "91.1 Package One Exclusive Rule\nUNIQUE_PKG1_TURBINE_MARKER culvert dewatering.",
            ),
            (
                "grp-test-ret-p2",
                "PKG-2 Secret Minutes",
                "minutes",
                pkg2.id,
                date(2025, 3, 1),
                "92.2 Package Two Restricted Clause\nUNIQUE_PKG2_ZEBRA_FEEDER secret utility rate.",
            ),
            (
                "grp-test-ret-all",
                "All Packages Clause Doc",
                "spec",
                None,
                date(2025, 3, 1),
                "93.3 Global Specification Clause\nAll packages follow standard curing.",
            ),
            (
                "grp-test-ret-future",
                "Future Circular Effective Later",
                "circular",
                None,
                date(2025, 10, 1),
                "Future circular UNIQUE_FUTURE_OCT_RULE effective October 2025.",
            ),
        ]

        doc_ids: dict[str, int] = {}
        for gid, title, dtype, pkg_id, eff_date, body in docs_spec:
            p = tmp_path / f"{gid}.pdf"
            _write_pdf(p, body)
            pdf_paths.append(p)
            doc = Document(
                doc_group_id=gid,
                version=1,
                title=title,
                doc_type=dtype,
                issue_date=eff_date,
                effective_date=eff_date,
                package_id=pkg_id,
                status="queued",
                is_current=False,
                file_path=str(p),
            )
            db.add(doc)
            db.flush()
            doc_ids[gid] = doc.id
        db.commit()

        for gid, did in doc_ids.items():
            process_document(db, did, embedder=embedder)

    try:
        yield {"embedder": embedder, "doc_ids": doc_ids}
    finally:
        with SessionLocal() as db:
            db.execute(delete(Document).where(Document.doc_group_id.in_(created_groups)))
            db.execute(delete(User).where(User.email.in_(created_users)))
            db.commit()
        for p in pdf_paths:
            p.unlink(missing_ok=True)


def test_extract_clause_numbers() -> None:
    """Dotted clause patterns are extracted accurately in appearance order."""
    assert extract_clause_numbers("What does clause 13.3 say about 4.12.3?") == ["13.3", "4.12.3"]
    assert extract_clause_numbers("No clause numbers here") == []


def test_access_filter_blocks_pkg2_on_all_three_paths(
    isolated_retrieval_corpus: dict[str, object],
) -> None:
    """eng1 (PKG-1) sees zero PKG-2 chunks across vector, keyword, and exact clause paths."""
    embedder = isolated_retrieval_corpus["embedder"]
    assert isinstance(embedder, FakeEmbedder)

    with SessionLocal() as db:
        eng1 = db.scalar(select(User).where(User.email == "eng1@demo.test"))
        eng2 = db.scalar(select(User).where(User.email == "eng2@demo.test"))
        head = db.scalar(select(User).where(User.email == "head@demo.test"))
        dual = db.scalar(select(User).where(User.email == "eng12_test@demo.test"))
        assert eng1 and eng2 and head and dual

        p2_chunk_ids = set(
            db.scalars(
                select(Chunk.id)
                .join(Document, Chunk.document_id == Document.id)
                .where(Document.doc_group_id == "grp-test-ret-p2")
            ).all()
        )
        p1_chunk_ids = set(
            db.scalars(
                select(Chunk.id)
                .join(Document, Chunk.document_id == Document.id)
                .where(Document.doc_group_id == "grp-test-ret-p1")
            ).all()
        )
        assert p2_chunk_ids and p1_chunk_ids

        # Query targeting PKG-2 keyword + clause 92.2
        res_eng1 = search(
            "clause 92.2 UNIQUE_PKG2_ZEBRA_FEEDER secret utility rate",
            eng1,
            top_k=10,
            db=db,
            embedder=embedder,
        )
        assert set(res_eng1.vector_ids).isdisjoint(p2_chunk_ids)
        assert set(res_eng1.keyword_ids).isdisjoint(p2_chunk_ids)
        assert set(res_eng1.clause_ids).isdisjoint(p2_chunk_ids)
        assert all(c.doc_group_id != "grp-test-ret-p2" for c in res_eng1.chunks)

        # eng2 sees PKG-2 but NOT PKG-1
        res_eng2 = search(
            "clause 92.2 UNIQUE_PKG2_ZEBRA_FEEDER",
            eng2,
            top_k=5,
            db=db,
            embedder=embedder,
        )
        assert any(c.doc_group_id == "grp-test-ret-p2" for c in res_eng2.chunks)
        res_eng2_p1 = search(
            "clause 91.1 UNIQUE_PKG1_TURBINE_MARKER",
            eng2,
            top_k=10,
            db=db,
            embedder=embedder,
        )
        assert set(res_eng2_p1.vector_ids).isdisjoint(p1_chunk_ids)
        assert set(res_eng2_p1.keyword_ids).isdisjoint(p1_chunk_ids)
        assert set(res_eng2_p1.clause_ids).isdisjoint(p1_chunk_ids)

        # head_office sees everything
        res_head_p2 = search(
            "clause 92.2 UNIQUE_PKG2_ZEBRA_FEEDER",
            head,
            top_k=5,
            db=db,
            embedder=embedder,
        )
        assert any(c.doc_group_id == "grp-test-ret-p2" for c in res_head_p2.chunks)

        # Multi-package engineer sees both PKG-1 and PKG-2
        res_dual_p1 = search(
            "clause 91.1 UNIQUE_PKG1_TURBINE_MARKER",
            dual,
            top_k=5,
            db=db,
            embedder=embedder,
        )
        res_dual_p2 = search(
            "clause 92.2 UNIQUE_PKG2_ZEBRA_FEEDER",
            dual,
            top_k=5,
            db=db,
            embedder=embedder,
        )
        assert any(c.doc_group_id == "grp-test-ret-p1" for c in res_dual_p1.chunks)
        assert any(c.doc_group_id == "grp-test-ret-p2" for c in res_dual_p2.chunks)


def test_exact_clause_lookup_placed_first_and_as_on_date_filters(
    isolated_retrieval_corpus: dict[str, object],
) -> None:
    """Exact clause matches appear first; as_on excludes documents effective after that date."""
    embedder = isolated_retrieval_corpus["embedder"]
    assert isinstance(embedder, FakeEmbedder)

    with SessionLocal() as db:
        head = db.scalar(select(User).where(User.email == "head@demo.test"))
        assert head is not None

        res_clause = search("What does clause 93.3 say?", head, top_k=5, db=db, embedder=embedder)
        assert len(res_clause.chunks) >= 1
        assert res_clause.chunks[0].clause_no == "93.3"
        assert res_clause.chunks[0].exact_clause_match is True

        # Before 2025-10-01, grp-test-ret-future must not appear
        res_before = search(
            "UNIQUE_FUTURE_OCT_RULE",
            head,
            as_on=date(2025, 9, 15),
            top_k=10,
            db=db,
            embedder=embedder,
        )
        assert all(c.doc_group_id != "grp-test-ret-future" for c in res_before.chunks)

        # On 2025-10-01, grp-test-ret-future is eligible
        res_on = search(
            "UNIQUE_FUTURE_OCT_RULE",
            head,
            as_on=date(2025, 10, 1),
            top_k=5,
            db=db,
            embedder=embedder,
        )
        assert any(c.doc_group_id == "grp-test-ret-future" for c in res_on.chunks)


def test_eval_questions_recall_at_5_and_zero_leaks() -> None:
    """Verify real BGE hybrid retrieval hits >= 90% recall@5 and 0 leaks on eval/questions.yaml."""
    eval_path = pathlib.Path("/app/eval/questions.yaml")
    if not eval_path.exists():
        eval_path = pathlib.Path(__file__).resolve().parents[2] / "eval" / "questions.yaml"
    data = yaml.safe_load(eval_path.read_text(encoding="utf-8"))
    questions = data["questions"]
    assert len(questions) >= 30

    answerable_hits = 0
    answerable_total = 0
    leaks = 0

    with SessionLocal() as db:
        users = {u.email: u for u in db.scalars(select(User)).all()}
        for item in questions:
            user = users[item["user"]]
            query_text = item["question"]
            if item.get("prior_turns"):
                query_text = f"{item['prior_turns'][-1]} {query_text}"

            res = search(query_text, user, top_k=5, db=db)

            forbidden = item.get("forbidden_doc")
            if forbidden:
                if any(c.doc_group_id == forbidden for c in res.chunks):
                    leaks += 1

            exp_doc = item.get("expected_doc")
            exp_page = item.get("expected_page")
            if exp_doc is not None:
                answerable_total += 1
                hit = any(
                    c.doc_group_id == exp_doc and c.page_start <= exp_page <= c.page_end
                    for c in res.chunks
                )
                if hit:
                    answerable_hits += 1

    recall_at_5 = answerable_hits / answerable_total
    assert leaks == 0
    assert recall_at_5 >= 0.90, f"recall@5={recall_at_5:.2%} ({answerable_hits}/{answerable_total})"
