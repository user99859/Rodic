"""Phase 4 tests: amendments, citation validation, no-answer, follow-up rewrite, SSE & 5 panel scenarios."""

from __future__ import annotations

import json
import pathlib
from collections.abc import Generator
from datetime import date

import fitz
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.answering.amendments import PassageContext, resolve_amendments
from app.answering.citations import NO_ANSWER_TEXT, validate_and_resolve_citations
from app.answering.llm import MockLLMClient
from app.answering.rewriter import is_hindi_query, rewrite_query
from app.answering.service import answer_question_sync
from app.db.models import Conversation, Document, User
from app.db.seed import DEFAULT_SEED_PASSWORD
from app.db.session import SessionLocal
from app.ingestion.embedder import FakeEmbedder
from app.ingestion.pipeline import process_document
from app.retrieval.search import RetrievedChunk, search


def _login_headers(client: TestClient, email: str) -> dict[str, str]:
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": DEFAULT_SEED_PASSWORD},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture()
def cleanup_conversations() -> Generator[list[int], None, None]:
    """Delete conversations (and cascaded messages/feedback/query_logs) created in tests."""
    conv_ids: list[int] = []
    yield conv_ids
    if conv_ids:
        with SessionLocal() as db:
            db.execute(delete(Conversation).where(Conversation.id.in_(conv_ids)))
            db.commit()


def test_amendment_before_after_effective_date_latest_wins_and_circular_pulls_original() -> None:
    """Verify before/after effective date, two amendments (latest wins), and reverse lookup."""
    with SessionLocal() as db:
        head = db.scalar(select(User).where(User.email == "head@demo.test"))
        assert head is not None

        # 1. Before any circular is effective (2025-03-01): clause 4.12.3 is ACTIVE
        res_before = search("What does clause 4.12.3 say?", head, as_on=date(2025, 3, 1), db=db)
        passages_before = resolve_amendments(db, res_before.chunks, head, as_on=date(2025, 3, 1))
        c412_before = [p for p in passages_before if p.chunk.clause_no == "4.12.3"]
        assert c412_before and c412_before[0].status_label == "ACTIVE"
        assert all(p.chunk.doc_group_id not in ("grp-circ-01", "grp-circ-02") for p in passages_before)

        # 2. Between Circular 01 (2025-04-01) and Circular 02 (2025-07-01): Circular 01 wins
        res_mid = search("What does clause 4.12.3 say?", head, as_on=date(2025, 5, 1), db=db)
        passages_mid = resolve_amendments(db, res_mid.chunks, head, as_on=date(2025, 5, 1))
        assert any(p.chunk.doc_group_id == "grp-circ-01" and "ACTIVE" in p.status_label for p in passages_mid)
        assert all(p.chunk.doc_group_id != "grp-circ-02" for p in passages_mid)
        c412_mid = [p for p in passages_mid if p.chunk.clause_no == "4.12.3"]
        assert "SUPERSEDED by Circular No. 01/2025" in c412_mid[0].status_label

        # 3. After Circular 02 (2025-08-01): Circular 02 (latest) wins over Circular 01 and 4.12.3
        res_after = search("What does clause 4.12.3 say?", head, as_on=date(2025, 8, 1), db=db)
        passages_after = resolve_amendments(db, res_after.chunks, head, as_on=date(2025, 8, 1))
        assert any(p.chunk.doc_group_id == "grp-circ-02" and "ACTIVE" in p.status_label for p in passages_after)
        c412_after = [p for p in passages_after if p.chunk.clause_no == "4.12.3"]
        assert "SUPERSEDED by Circular No. 02/2025" in c412_after[0].status_label

        # 4. Circular retrieved first (without naming clause 4.12.3 in query) pulls original clause
        res_circ_first = search(
            "Circular 01 nuclear density gauge 250 m2",
            head,
            as_on=date(2025, 8, 1),
            top_k=1,
            db=db,
        )
        passages_rev = resolve_amendments(db, res_circ_first.chunks, head, as_on=date(2025, 8, 1))
        groups = {p.chunk.doc_group_id for p in passages_rev}
        assert "grp-spec-01" in groups
        assert "grp-circ-02" in groups


def test_citation_validator_rejects_fabricated_p9_and_flags_uncited() -> None:
    """Fabricated [P9] is stripped and recorded; uncited sentences get flagged."""
    p1 = PassageContext(
        label="P1",
        chunk=RetrievedChunk(
            chunk_id=101,
            document_id=1,
            doc_group_id="grp-spec-01",
            title="Technical Specifications",
            doc_type="spec",
            effective_date=date(2025, 1, 15),
            package_id=None,
            page_start=2,
            page_end=2,
            clause_no="4.12.3",
            heading_path="4.12.3 WMM",
            chunk_type="text",
            text="WMM lift thickness is 175 mm.",
            bboxes=[{"page": 2, "rects": [[50.0, 100.0, 400.0, 140.0]]}],
        ),
    )

    raw = "WMM lift thickness is 175 mm [P1] [P9]. This extra sentence has no source."
    res = validate_and_resolve_citations(raw, [p1])

    assert "P9" in res.rejected_labels
    assert "[P9]" not in res.answer
    assert "[P1]" in res.answer
    assert res.uncited_sentences == 1
    assert "[citation missing]" in res.answer
    assert len(res.citations) == 1
    assert res.citations[0].title == "Technical Specifications"
    assert res.citations[0].page == 2

    # Markdown structure (headings, bullets, tables, code) is preserved across newlines
    md_raw = (
        "### Summary\n"
        "- Thickness is **175 mm** [P1].\n\n"
        "| Layer | Spec |\n"
        "|---|---|\n"
        "| WMM | 175 mm [P1] |"
    )
    md_res = validate_and_resolve_citations(md_raw, [p1])
    assert "### Summary\n" in md_res.answer
    assert "\n- Thickness is **175 mm** [P1]." in md_res.answer
    assert "| WMM | 175 mm [P1] |" in md_res.answer
    assert md_res.uncited_sentences == 0


def test_followup_rewrite_and_for_dbm() -> None:
    """Follow-up 'and for DBM?' after a WMM question rewrites into a standalone DBM query."""
    llm = MockLLMClient()
    history = [
        ("user", "What is the field dry density test frequency for WMM?"),
        ("assistant", "WMM field dry density is tested 1 test per 1000 m2 [P1]."),
    ]
    rewritten, hindi = rewrite_query("and for DBM?", history, llm)
    assert hindi is False
    assert "DBM" in rewritten
    assert "WMM" not in rewritten
    assert "frequency" in rewritten.lower()

    assert is_hindi_query("WMM कॉम्पैक्शन घनत्व क्या है?") is True
    assert is_hindi_query("What is WMM density?") is False


def test_hindi_question_translates_and_answers_in_hindi(
    cleanup_conversations: list[int],
) -> None:
    """Hindi Devanagari queries translate to English for retrieval and respond in Hindi."""
    with SessionLocal() as db:
        eng1 = db.scalar(select(User).where(User.email == "eng1@demo.test"))
        assert eng1 is not None
        out = answer_question_sync(
            db,
            eng1,
            "Clause 4.12.3 WMM कॉम्पैक्शन घनत्व क्या है?",
            llm=MockLLMClient(),
        )
        cleanup_conversations.append(out.conversation_id)
        assert out.no_answer is False
        assert is_hindi_query(out.answer) is True
        assert any(c.doc_group_id == "grp-circ-02" for c in out.citations)


def test_no_answer_returns_refusal_and_closest_passages(cleanup_conversations: list[int]) -> None:
    """Unanswerable questions refuse cleanly without guessing and return closest passages."""
    with SessionLocal() as db:
        head = db.scalar(select(User).where(User.email == "head@demo.test"))
        assert head is not None

        # Pre-LLM score threshold refusal
        out = answer_question_sync(
            db,
            head,
            "What is the toll plaza ETC RFID lane bandwidth specification?",
            llm=MockLLMClient(),
        )
        cleanup_conversations.append(out.conversation_id)
        assert out.no_answer is True
        assert out.answer == NO_ANSWER_TEXT
        assert out.citations == []
        assert len(out.closest_passages) >= 1

        # Post-LLM sentinel NOT_FOUND refusal
        out_sentinel = answer_question_sync(
            db,
            head,
            "What does clause 4.12.3 say?",
            llm=MockLLMClient(canned_answer="NOT_FOUND"),
        )
        cleanup_conversations.append(out_sentinel.conversation_id)
        assert out_sentinel.no_answer is True
        assert out_sentinel.answer == NO_ANSWER_TEXT


def test_five_panel_scenarios_and_replace_isolation(
    tmp_path: pathlib.Path,
    cleanup_conversations: list[int],
) -> None:
    """Verify all 5 panel scenarios plus zero old-version leakage after replace."""
    mock_llm = MockLLMClient()
    with SessionLocal() as db:
        eng1 = db.scalar(select(User).where(User.email == "eng1@demo.test"))
        head = db.scalar(select(User).where(User.email == "head@demo.test"))
        assert eng1 and head

        # Scenario 1: Circular-amended clause (4.12.3 -> amended by Circular 02/2025)
        s1 = answer_question_sync(db, eng1, "What does clause 4.12.3 say about WMM compaction?", llm=mock_llm)
        cleanup_conversations.append(s1.conversation_id)
        assert s1.no_answer is False
        assert "175 mm" in s1.answer or "98.5%" in s1.answer
        cited_groups = {c.doc_group_id for c in s1.citations}
        assert "grp-circ-02" in cited_groups
        assert "grp-spec-01" in cited_groups

        # Scenario 2: Restricted PKG-2 minutes queried as eng1 (PKG-1) -> MockLLM never sees PKG-2 text
        mock_llm.recorded_prompts.clear()
        s2 = answer_question_sync(
            db,
            eng1,
            "What is the budget and contractor for relocating the 11 kV overhead power feeder at Chainage 14+200 in Package 2?",
            llm=mock_llm,
        )
        cleanup_conversations.append(s2.conversation_id)
        assert s2.no_answer is True
        for prompt_msgs in mock_llm.recorded_prompts:
            joined = "\n".join(m["content"] for m in prompt_msgs)
            assert "Apex Power" not in joined
            assert "42.5 lakh" not in joined
        assert all(c.doc_group_id != "grp-mom-03" for c in s2.citations)
        assert all(c.doc_group_id != "grp-mom-03" for c in s2.closest_passages)

        # Scenario 3: Unanswerable question
        s3 = answer_question_sync(
            db,
            eng1,
            "Which helicopter landing pad dimensions are mandated at Package 1 camp?",
            llm=mock_llm,
        )
        cleanup_conversations.append(s3.conversation_id)
        assert s3.no_answer is True
        assert s3.answer == NO_ANSWER_TEXT

        # Scenario 4: Scanned OCR page (Borehole BH-07 on page 2)
        s4 = answer_question_sync(
            db,
            eng1,
            "At what depth was hard basalt bedrock encountered in Borehole BH-07?",
            llm=mock_llm,
        )
        cleanup_conversations.append(s4.conversation_id)
        assert s4.no_answer is False
        assert any(c.doc_group_id == "grp-scan-01" and c.page == 2 for c in s4.citations)

        # Scenario 5: Table question (Concrete M40 mix table)
        s5 = answer_question_sync(
            db,
            eng1,
            "In the Structural Concrete Mix Acceptance table, what is the minimum cement content and w/c ratio for M40?",
            llm=mock_llm,
        )
        cleanup_conversations.append(s5.conversation_id)
        assert s5.no_answer is False
        assert any(c.doc_group_id == "grp-qm-01" and c.page == 3 for c in s5.citations)

    # Replace isolation: v1 -> v2, verify old text never appears in answer
    embedder = FakeEmbedder()
    p1 = tmp_path / "rep_v1.pdf"
    p2 = tmp_path / "rep_v2.pdf"
    for p, txt in [
        (p1, "88.1 Special Polymer Curb\nOLD_DEPRECATED_POLYMER_9911"),
        (p2, "88.1 Special Polymer Curb\nNEW_APPROVED_POLYMER_7722"),
    ]:
        pdf = fitz.open()
        pg = pdf.new_page()
        pg.insert_text((50, 60), txt, fontsize=11)
        pdf.save(p)
        pdf.close()

    gid = "grp-test-panel-replace"
    try:
        with SessionLocal() as db:
            head = db.scalar(select(User).where(User.email == "head@demo.test"))
            assert head is not None
            d1 = Document(
                doc_group_id=gid,
                version=1,
                title="Replace Panel Test",
                doc_type="spec",
                issue_date=date(2025, 1, 1),
                effective_date=date(2025, 1, 1),
                package_id=None,
                status="queued",
                is_current=False,
                file_path=str(p1),
            )
            db.add(d1)
            db.commit()
            process_document(db, d1.id, embedder=embedder)

            d2 = Document(
                doc_group_id=gid,
                version=2,
                title="Replace Panel Test",
                doc_type="spec",
                issue_date=date(2025, 2, 1),
                effective_date=date(2025, 2, 1),
                package_id=None,
                status="queued",
                is_current=False,
                file_path=str(p2),
            )
            db.add(d2)
            db.commit()
            process_document(db, d2.id, embedder=embedder)

            ans = answer_question_sync(
                db,
                head,
                "What does clause 88.1 say about Special Polymer Curb?",
                llm=MockLLMClient(),
                embedder=embedder,
            )
            cleanup_conversations.append(ans.conversation_id)
            assert "NEW_APPROVED_POLYMER_7722" in ans.answer
            assert "OLD_DEPRECATED_POLYMER_9911" not in ans.answer
    finally:
        with SessionLocal() as db:
            db.execute(delete(Document).where(Document.doc_group_id == gid))
            db.commit()


def test_sse_chat_endpoints_feedback_and_admin_stats(
    client: TestClient,
    cleanup_conversations: list[int],
) -> None:
    """Verify SSE event format, conversation ACL, user feedback, and admin query_log stats."""
    eng1_hdrs = _login_headers(client, "eng1@demo.test")
    eng2_hdrs = _login_headers(client, "eng2@demo.test")
    admin_hdrs = _login_headers(client, "admin@demo.test")

    with client.stream(
        "POST",
        "/api/chat",
        headers=eng1_hdrs,
        json={"question": "What does clause 13.3 say about Retention Money?"},
    ) as resp:
        assert resp.status_code == 200
        body = resp.read().decode("utf-8")

    assert "event: token" in body
    assert "event: citations" in body
    assert "event: done" in body

    done_line = [
        ln for ln in body.splitlines() if ln.startswith("data:") and '"conversation_id"' in ln
    ][-1]
    done_data = json.loads(done_line.removeprefix("data:").strip())
    conv_id = done_data["conversation_id"]
    msg_id = done_data["message_id"]
    cleanup_conversations.append(conv_id)

    # Conversation ACL: eng1 reads own conversation; eng2 receives 404
    assert client.get(f"/api/conversations/{conv_id}", headers=eng1_hdrs).status_code == 200
    assert client.get(f"/api/conversations/{conv_id}", headers=eng2_hdrs).status_code == 404

    # Feedback submission & admin visibility
    assert (
        client.post(
            f"/api/messages/{msg_id}/feedback",
            headers=eng2_hdrs,
            json={"thumbs": "down", "comment": "hijack"},
        ).status_code
        == 404
    )
    fb_resp = client.post(
        f"/api/messages/{msg_id}/feedback",
        headers=eng1_hdrs,
        json={"thumbs": "up", "comment": "Accurate circular amendment citation"},
    )
    assert fb_resp.status_code == 201

    assert client.get("/api/admin/feedback", headers=eng1_hdrs).status_code == 403
    adm_fb = client.get("/api/admin/feedback", headers=admin_hdrs)
    assert adm_fb.status_code == 200
    assert any(item["message_id"] == msg_id and item["thumbs"] == "up" for item in adm_fb.json())

    assert client.get("/api/admin/stats", headers=eng1_hdrs).status_code == 403
    adm_stats = client.get("/api/admin/stats", headers=admin_hdrs)
    assert adm_stats.status_code == 200
    assert adm_stats.json()["total_queries"] >= 1


def test_conversation_soft_delete_and_admin_retention(
    client: TestClient,
    cleanup_conversations: list[int],
) -> None:
    """Owner can soft-delete or clear chats; others get 404; admin feedback/stats remain."""
    embedder = FakeEmbedder()
    with SessionLocal() as db:
        eng1 = db.scalar(select(User).where(User.email == "eng1@demo.test"))
        eng2 = db.scalar(select(User).where(User.email == "eng2@demo.test"))
        assert eng1 is not None and eng2 is not None

        a1 = answer_question_sync(
            db,
            eng1,
            "What does clause 13.3 say about Retention Money?",
            llm=MockLLMClient(),
            embedder=embedder,
        )
        a2 = answer_question_sync(
            db,
            eng1,
            "What does clause 4.12.3 say about WMM compaction?",
            llm=MockLLMClient(),
            embedder=embedder,
        )
        a_other = answer_question_sync(
            db,
            eng2,
            "What does clause 13.3 say about Retention Money?",
            llm=MockLLMClient(),
            embedder=embedder,
        )
        conv1_id, msg1_id = a1.conversation_id, a1.message_id
        conv2_id = a2.conversation_id
        conv_other_id = a_other.conversation_id
        cleanup_conversations.extend([conv1_id, conv2_id, conv_other_id])

    eng1_hdrs = _login_headers(client, "eng1@demo.test")
    eng2_hdrs = _login_headers(client, "eng2@demo.test")
    admin_hdrs = _login_headers(client, "admin@demo.test")

    fb_resp = client.post(
        f"/api/messages/{msg1_id}/feedback",
        headers=eng1_hdrs,
        json={"thumbs": "down", "comment": "Keep for admin audit"},
    )
    assert fb_resp.status_code == 201

    # Different engineer cannot delete eng1's conversation
    assert client.delete(f"/api/conversations/{conv1_id}", headers=eng2_hdrs).status_code == 404

    # Owner soft-deletes conv1
    del_resp = client.delete(f"/api/conversations/{conv1_id}", headers=eng1_hdrs)
    assert del_resp.status_code == 200
    assert del_resp.json() == {"deleted": True, "id": conv1_id}

    # Deleted chat vanishes from list, returns 404 on get/re-delete/continue/feedback
    listed_ids = [c["id"] for c in client.get("/api/conversations", headers=eng1_hdrs).json()]
    assert conv1_id not in listed_ids
    assert conv2_id in listed_ids
    assert client.get(f"/api/conversations/{conv1_id}", headers=eng1_hdrs).status_code == 404
    assert client.delete(f"/api/conversations/{conv1_id}", headers=eng1_hdrs).status_code == 404
    assert (
        client.post(
            "/api/chat",
            headers=eng1_hdrs,
            json={"question": "Follow-up", "conversation_id": conv1_id},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/messages/{msg1_id}/feedback",
            headers=eng1_hdrs,
            json={"thumbs": "up"},
        ).status_code
        == 404
    )

    # Admin feedback and query_log stats still retain deleted conversation rows
    adm_fb = client.get("/api/admin/feedback", headers=admin_hdrs).json()
    assert any(
        item["message_id"] == msg1_id and item["comment"] == "Keep for admin audit"
        for item in adm_fb
    )
    adm_stats = client.get("/api/admin/stats", headers=admin_hdrs).json()
    assert adm_stats["total_queries"] >= 3
    assert any(entry["user_email"] == "eng1@demo.test" for entry in adm_stats["entries"])

    # Clear all chats only clears caller's remaining chats, never another engineer's
    clear_resp = client.delete("/api/conversations", headers=eng1_hdrs)
    assert clear_resp.status_code == 200
    assert clear_resp.json()["deleted_count"] >= 1
    assert [c["id"] for c in client.get("/api/conversations", headers=eng1_hdrs).json()] == []
    eng2_ids = [c["id"] for c in client.get("/api/conversations", headers=eng2_hdrs).json()]
    assert conv_other_id in eng2_ids
