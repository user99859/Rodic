"""End-to-end RAG answering pipeline (rewrite -> search -> amendments -> LLM -> citations)."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.answering.amendments import PassageContext, resolve_amendments
from app.answering.citations import (
    NO_ANSWER_TEXT,
    ResolvedCitation,
    validate_and_resolve_citations,
)
from app.answering.llm import LLMClient, get_llm_client
from app.answering.prompts import build_answer_messages
from app.answering.rewriter import rewrite_query
from app.core.config import get_settings
from app.db.models import Conversation, Message, QueryLog, User
from app.ingestion.chunker import count_tokens
from app.ingestion.embedder import Embedder, FakeEmbedder, get_embedder
from app.retrieval.search import RetrievedChunk, search


@dataclass
class ClosestPassageOut:
    """Access-filtered fallback passage shown alongside a NOT_FOUND refusal."""

    document_id: int
    doc_group_id: str
    title: str
    page: int
    snippet: str
    bboxes: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "doc_group_id": self.doc_group_id,
            "title": self.title,
            "page": self.page,
            "snippet": self.snippet,
            "bboxes": self.bboxes,
        }


@dataclass
class AnswerOutcome:
    """Complete answering result used by SSE streaming, tests, and eval scripts."""

    conversation_id: int
    message_id: int
    rewritten_query: str
    answer: str
    citations: list[ResolvedCitation] = field(default_factory=list)
    closest_passages: list[ClosestPassageOut] = field(default_factory=list)
    passages: list[PassageContext] = field(default_factory=list)
    no_answer: bool = False
    rejected_labels: list[str] = field(default_factory=list)
    uncited_sentences: int = 0
    latency_ms: int = 0
    retrieval_ms: int = 0
    llm_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float = 0.0


def _sse_event(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n"


def _to_closest(chunks: list[RetrievedChunk]) -> list[ClosestPassageOut]:
    return [
        ClosestPassageOut(
            document_id=c.document_id,
            doc_group_id=c.doc_group_id,
            title=c.title,
            page=c.page_start,
            snippet=" ".join(c.text.split())[:220],
            bboxes=c.bboxes,
        )
        for c in chunks[:3]
    ]


def _compute_cost(tokens_in: int, tokens_out: int) -> float:
    settings = get_settings()
    cost = (tokens_in / 1000.0) * settings.price_in_per_1k + (
        tokens_out / 1000.0
    ) * settings.price_out_per_1k
    return round(cost, 6)


def _get_or_create_conversation(
    db: Session,
    user: User,
    conversation_id: int | None,
    as_on_date: date | None,
) -> Conversation:
    if conversation_id is not None:
        conv = db.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user.id,
                Conversation.deleted_at.is_(None),
            )
        )
        if conv is None:
            raise ValueError("Conversation not found")
        if as_on_date is not None and conv.as_on_date != as_on_date:
            conv.as_on_date = as_on_date
        return conv

    conv = Conversation(user_id=user.id, as_on_date=as_on_date)
    db.add(conv)
    db.flush()
    return conv


def _load_recent_turns(db: Session, conversation_id: int) -> list[tuple[str, str]]:
    rows = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.asc())
    ).all()
    return [(m.role, m.content) for m in rows[-8:]]


def _is_below_threshold(
    chunks: list[RetrievedChunk],
    best_vector_sim: float,
    active_embedder: Embedder,
) -> bool:
    if not chunks:
        return True
    if any(c.exact_clause_match for c in chunks):
        return False
    settings = get_settings()
    threshold = 0.15 if isinstance(active_embedder, FakeEmbedder) else settings.no_answer_sim_threshold
    return best_vector_sim < threshold


def _persist_assistant_turn(
    db: Session,
    conversation_id: int,
    outcome_text: str,
    passages: list[PassageContext],
    citations: list[ResolvedCitation],
    latency_ms: int,
    retrieval_ms: int,
    llm_ms: int,
    tokens_in: int,
    tokens_out: int,
    cost: float,
) -> Message:
    assistant_msg = Message(
        conversation_id=conversation_id,
        role="assistant",
        content=outcome_text,
        retrieved_chunk_ids=[p.chunk.chunk_id for p in passages],
        citations=[c.to_dict() for c in citations],
    )
    db.add(assistant_msg)
    db.flush()

    db.add(
        QueryLog(
            message_id=assistant_msg.id,
            latency_ms=latency_ms,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost=cost,
            retrieval_ms=retrieval_ms,
            llm_ms=llm_ms,
        )
    )
    db.commit()
    db.refresh(assistant_msg)
    return assistant_msg


def stream_chat_answer(
    db: Session,
    user: User,
    question: str,
    *,
    conversation_id: int | None = None,
    as_on_date: date | None = None,
    llm: LLMClient | None = None,
    embedder: Embedder | None = None,
) -> Iterator[str]:
    """Execute the full RAG flow and yield SSE-formatted event strings."""
    t_start = time.perf_counter()
    active_llm = llm or get_llm_client()
    active_embedder = embedder or get_embedder()

    try:
        conv = _get_or_create_conversation(db, user, conversation_id, as_on_date)
        effective_as_on = as_on_date if as_on_date is not None else conv.as_on_date
        history_turns = _load_recent_turns(db, conv.id)

        user_msg = Message(conversation_id=conv.id, role="user", content=question.strip())
        db.add(user_msg)
        db.commit()

        rewritten_query, answer_in_hindi = rewrite_query(question, history_turns, active_llm)

        t_ret0 = time.perf_counter()
        search_res = search(
            rewritten_query,
            user,
            as_on=effective_as_on,
            top_k=5,
            db=db,
            embedder=active_embedder,
        )
        passages = resolve_amendments(db, search_res.chunks, user, as_on=effective_as_on)
        retrieval_ms = int((time.perf_counter() - t_ret0) * 1000)

        # Pre-LLM no-answer gate
        if _is_below_threshold(search_res.chunks, search_res.best_vector_sim, active_embedder):
            closest = _to_closest(search_res.chunks)
            latency_ms = int((time.perf_counter() - t_start) * 1000)
            assistant_msg = _persist_assistant_turn(
                db,
                conv.id,
                NO_ANSWER_TEXT,
                passages,
                [],
                latency_ms,
                retrieval_ms,
                0,
                0,
                0,
                0.0,
            )
            yield _sse_event("token", {"delta": NO_ANSWER_TEXT})
            yield _sse_event(
                "citations",
                {"citations": [], "closest_passages": [c.to_dict() for c in closest]},
            )
            yield _sse_event(
                "done",
                {
                    "conversation_id": conv.id,
                    "message_id": assistant_msg.id,
                    "rewritten_query": rewritten_query,
                    "no_answer": True,
                    "latency_ms": latency_ms,
                    "retrieval_ms": retrieval_ms,
                    "llm_ms": 0,
                    "tokens_in": 0,
                    "tokens_out": 0,
                    "cost": 0.0,
                },
            )
            return

        prompt_msgs = build_answer_messages(
            rewritten_query, passages, answer_in_hindi=answer_in_hindi
        )
        valid_labels = {p.label for p in passages}

        t_llm0 = time.perf_counter()
        raw_parts: list[str] = []
        tok_in_reported: int | None = None
        tok_out_reported: int | None = None

        # Buffer initial chars to detect NOT_FOUND before streaming, and hold '['..']' to strip invalid [P#]
        opening_buf = ""
        opening_checked = False
        bracket_buf = ""
        aborted_not_found = False

        for delta, ti, to in active_llm.stream_complete(prompt_msgs, temperature=0.0):
            if ti is not None:
                tok_in_reported = ti
            if to is not None:
                tok_out_reported = to
            if not delta:
                continue
            raw_parts.append(delta)

            if not opening_checked:
                opening_buf += delta
                stripped_open = opening_buf.lstrip()
                if len(stripped_open) < 9 and "NOT_FOUND".startswith(stripped_open.upper()):
                    continue
                opening_checked = True
                if stripped_open.upper().startswith("NOT_FOUND"):
                    aborted_not_found = True
                    break
                text_to_emit = opening_buf
                opening_buf = ""
            else:
                text_to_emit = delta

            # Filter bracket markers cleanly during streaming
            for ch in text_to_emit:
                if bracket_buf:
                    bracket_buf += ch
                    if ch == "]":
                        if bracket_buf.startswith("[P") and bracket_buf[2:-1].isdigit():
                            if bracket_buf[1:-1] in valid_labels:
                                yield _sse_event("token", {"delta": bracket_buf})
                        else:
                            yield _sse_event("token", {"delta": bracket_buf})
                        bracket_buf = ""
                    elif len(bracket_buf) > 10:
                        yield _sse_event("token", {"delta": bracket_buf})
                        bracket_buf = ""
                elif ch == "[":
                    bracket_buf = "["
                else:
                    yield _sse_event("token", {"delta": ch})

        if not opening_checked and opening_buf:
            if opening_buf.strip().upper().startswith("NOT_FOUND"):
                aborted_not_found = True
            else:
                yield _sse_event("token", {"delta": opening_buf})
        if bracket_buf and not aborted_not_found:
            yield _sse_event("token", {"delta": bracket_buf})

        llm_ms = int((time.perf_counter() - t_llm0) * 1000)
        raw_full = "".join(raw_parts)
        validation = validate_and_resolve_citations(raw_full, passages)

        tok_in = tok_in_reported if tok_in_reported is not None else sum(
            count_tokens(m["content"]) for m in prompt_msgs
        )
        tok_out = tok_out_reported if tok_out_reported is not None else count_tokens(raw_full)
        cost = _compute_cost(tok_in, tok_out)
        latency_ms = int((time.perf_counter() - t_start) * 1000)

        if validation.is_not_found or aborted_not_found:
            closest = _to_closest(search_res.chunks)
            assistant_msg = _persist_assistant_turn(
                db,
                conv.id,
                NO_ANSWER_TEXT,
                passages,
                [],
                latency_ms,
                retrieval_ms,
                llm_ms,
                tok_in,
                tok_out,
                cost,
            )
            yield _sse_event("token", {"delta": NO_ANSWER_TEXT})
            yield _sse_event(
                "citations",
                {"citations": [], "closest_passages": [c.to_dict() for c in closest]},
            )
            yield _sse_event(
                "done",
                {
                    "conversation_id": conv.id,
                    "message_id": assistant_msg.id,
                    "rewritten_query": rewritten_query,
                    "no_answer": True,
                    "latency_ms": latency_ms,
                    "retrieval_ms": retrieval_ms,
                    "llm_ms": llm_ms,
                    "tokens_in": tok_in,
                    "tokens_out": tok_out,
                    "cost": cost,
                },
            )
            return

        assistant_msg = _persist_assistant_turn(
            db,
            conv.id,
            validation.answer,
            passages,
            validation.citations,
            latency_ms,
            retrieval_ms,
            llm_ms,
            tok_in,
            tok_out,
            cost,
        )
        yield _sse_event(
            "citations",
            {
                "citations": [c.to_dict() for c in validation.citations],
                "closest_passages": [],
                "validated_answer": validation.answer,
                "rejected_labels": validation.rejected_labels,
                "uncited_sentences": validation.uncited_sentences,
            },
        )
        yield _sse_event(
            "done",
            {
                "conversation_id": conv.id,
                "message_id": assistant_msg.id,
                "rewritten_query": rewritten_query,
                "no_answer": False,
                "latency_ms": latency_ms,
                "retrieval_ms": retrieval_ms,
                "llm_ms": llm_ms,
                "tokens_in": tok_in,
                "tokens_out": tok_out,
                "cost": cost,
            },
        )
    except Exception as exc:
        db.rollback()
        yield _sse_event("error", {"detail": str(exc)})


def answer_question_sync(
    db: Session,
    user: User,
    question: str,
    *,
    conversation_id: int | None = None,
    as_on_date: date | None = None,
    llm: LLMClient | None = None,
    embedder: Embedder | None = None,
) -> AnswerOutcome:
    """Synchronous helper running the exact same pipeline for eval and tests."""
    events: list[tuple[str, dict[str, Any]]] = []
    for raw_evt in stream_chat_answer(
        db,
        user,
        question,
        conversation_id=conversation_id,
        as_on_date=as_on_date,
        llm=llm,
        embedder=embedder,
    ):
        lines = raw_evt.strip().splitlines()
        evt_name = lines[0].removeprefix("event:").strip()
        evt_data = json.loads(lines[1].removeprefix("data:").strip())
        events.append((evt_name, evt_data))

    cit_payload = next((d for n, d in events if n == "citations"), {})
    done_payload = next((d for n, d in events if n == "done"), {})
    err_payload = next((d for n, d in events if n == "error"), None)
    if err_payload:
        raise RuntimeError(err_payload.get("detail", "Chat failed"))

    token_text = "".join(d.get("delta", "") for n, d in events if n == "token")
    final_answer = cit_payload.get("validated_answer") or token_text

    return AnswerOutcome(
        conversation_id=done_payload["conversation_id"],
        message_id=done_payload["message_id"],
        rewritten_query=done_payload["rewritten_query"],
        answer=final_answer,
        citations=[
            ResolvedCitation(
                label=c["label"],
                document_id=c["document_id"],
                doc_group_id=c["doc_group_id"],
                title=c["title"],
                page=c["page"],
                bboxes=c["bboxes"],
                snippet=c["snippet"],
            )
            for c in cit_payload.get("citations", [])
        ],
        closest_passages=[
            ClosestPassageOut(**p) for p in cit_payload.get("closest_passages", [])
        ],
        no_answer=bool(done_payload.get("no_answer")),
        rejected_labels=cit_payload.get("rejected_labels", []),
        uncited_sentences=int(cit_payload.get("uncited_sentences", 0)),
        latency_ms=int(done_payload.get("latency_ms", 0)),
        retrieval_ms=int(done_payload.get("retrieval_ms", 0)),
        llm_ms=int(done_payload.get("llm_ms", 0)),
        tokens_in=int(done_payload.get("tokens_in", 0)),
        tokens_out=int(done_payload.get("tokens_out", 0)),
        cost=float(done_payload.get("cost", 0.0)),
    )
