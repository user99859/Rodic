"""SSE chat endpoint, conversation history, user feedback, and admin query stats."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from datetime import UTC, date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.answering.service import stream_chat_answer
from app.api.deps import get_current_user, require_role
from app.core.config import get_settings
from app.db.models import Conversation, Feedback, Message, QueryLog, User
from app.db.session import get_db

router = APIRouter(prefix="/api", tags=["chat"])

_rate_lock = threading.Lock()
_rate_buckets: dict[int, deque[float]] = defaultdict(deque)


def _enforce_chat_rate_limit(user_id: int) -> None:
    """Sliding-window rate limiter on POST /api/chat per authenticated user."""
    limit = get_settings().chat_rate_limit_per_min
    now = time.monotonic()
    cutoff = now - 60.0
    with _rate_lock:
        bucket = _rate_buckets[user_id]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded on chat endpoint; please wait a moment",
            )
        bucket.append(now)


class ChatRequest(BaseModel):
    """Question payload for SSE streaming chat."""

    question: str = Field(min_length=1, max_length=2000)
    conversation_id: int | None = None
    as_on_date: date | None = None


class MessageOut(BaseModel):
    """Serialized conversation turn with optional citations."""

    id: int
    role: str
    content: str
    citations: list[dict[str, Any]] | None
    created_at: datetime


class ConversationOut(BaseModel):
    """Conversation summary belonging to the authenticated caller."""

    id: int
    as_on_date: date | None
    created_at: datetime


class ConversationDetailOut(BaseModel):
    """Full conversation message history."""

    id: int
    as_on_date: date | None
    created_at: datetime
    messages: list[MessageOut]


class FeedbackRequest(BaseModel):
    """Thumbs up/down feedback payload attached to an assistant message."""

    thumbs: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=1000)


class AdminFeedbackOut(BaseModel):
    """Admin view of user feedback joined with message and user email."""

    id: int
    message_id: int
    user_email: str
    question_or_answer: str
    thumbs: str
    comment: str | None
    created_at: datetime


class AdminStatsEntry(BaseModel):
    """Per-answer timing, token usage, and cost row from query_log."""

    id: int
    message_id: int
    user_email: str
    answer_preview: str
    latency_ms: int
    retrieval_ms: int
    llm_ms: int
    tokens_in: int
    tokens_out: int
    cost: float
    created_at: datetime


class AdminStatsOut(BaseModel):
    """Summary aggregates plus recent query_log entries."""

    total_queries: int
    avg_latency_ms: float
    total_tokens_in: int
    total_tokens_out: int
    total_cost: float
    entries: list[AdminStatsEntry]


def _get_owned_conversation(db: Session, conversation_id: int, user_id: int) -> Conversation:
    """Return a non-deleted conversation owned by user_id, or raise 404."""
    conv = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
            Conversation.deleted_at.is_(None),
        )
    )
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )
    return conv


@router.post("/chat")
def chat_stream(
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Stream an answer over SSE with citations and timing metadata."""
    _enforce_chat_rate_limit(current_user.id)
    if payload.conversation_id is not None:
        _get_owned_conversation(db, payload.conversation_id, current_user.id)

    return StreamingResponse(
        stream_chat_answer(
            db,
            current_user,
            payload.question,
            conversation_id=payload.conversation_id,
            as_on_date=payload.as_on_date,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ConversationOut]:
    """List non-deleted conversations owned strictly by the authenticated user."""
    convs = db.scalars(
        select(Conversation)
        .where(
            Conversation.user_id == current_user.id,
            Conversation.deleted_at.is_(None),
        )
        .order_by(Conversation.id.desc())
    ).all()
    return [
        ConversationOut(id=c.id, as_on_date=c.as_on_date, created_at=c.created_at)
        for c in convs
    ]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailOut)
def get_conversation(
    conversation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationDetailOut:
    """Return message history for one non-deleted conversation owned by the caller."""
    conv = _get_owned_conversation(db, conversation_id, current_user.id)

    msgs = db.scalars(
        select(Message)
        .where(Message.conversation_id == conv.id)
        .order_by(Message.id.asc())
    ).all()
    return ConversationDetailOut(
        id=conv.id,
        as_on_date=conv.as_on_date,
        created_at=conv.created_at,
        messages=[
            MessageOut(
                id=m.id,
                role=m.role,
                content=m.content,
                citations=m.citations,
                created_at=m.created_at,
            )
            for m in msgs
        ],
    )


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Soft-delete one conversation owned by the caller while keeping feedback/stats rows."""
    conv = _get_owned_conversation(db, conversation_id, current_user.id)
    conv.deleted_at = datetime.now(UTC)
    db.commit()
    return {"deleted": True, "id": conv.id}


@router.delete("/conversations")
def clear_conversations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    """Soft-delete all non-deleted conversations belonging to the caller."""
    result = db.execute(
        update(Conversation)
        .where(
            Conversation.user_id == current_user.id,
            Conversation.deleted_at.is_(None),
        )
        .values(deleted_at=datetime.now(UTC))
    )
    db.commit()
    return {"deleted_count": int(result.rowcount or 0)}


@router.post("/messages/{message_id}/feedback", status_code=status.HTTP_201_CREATED)
def submit_feedback(
    message_id: int,
    payload: FeedbackRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Save thumbs up/down and optional comment on a message belonging to the caller."""
    msg = db.scalar(
        select(Message)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .where(
            Message.id == message_id,
            Conversation.user_id == current_user.id,
            Conversation.deleted_at.is_(None),
        )
    )
    if msg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")

    fb = Feedback(
        message_id=msg.id,
        thumbs=payload.thumbs,
        comment=(payload.comment or "").strip() or None,
    )
    db.add(fb)
    db.commit()
    db.refresh(fb)
    return {"id": fb.id, "message_id": fb.message_id, "thumbs": fb.thumbs}


@router.get("/admin/feedback", response_model=list[AdminFeedbackOut])
def list_feedback_admin(
    _: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> list[AdminFeedbackOut]:
    """Return all user feedback rows for admin review."""
    rows = db.execute(
        select(Feedback, Message, User)
        .join(Message, Feedback.message_id == Message.id)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .join(User, Conversation.user_id == User.id)
        .order_by(Feedback.id.desc())
    ).all()
    return [
        AdminFeedbackOut(
            id=fb.id,
            message_id=msg.id,
            user_email=user.email,
            question_or_answer=msg.content[:240],
            thumbs=fb.thumbs,
            comment=fb.comment,
            created_at=fb.created_at,
        )
        for fb, msg, user in rows
    ]


@router.get("/admin/stats", response_model=AdminStatsOut)
def get_admin_stats(
    _: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> AdminStatsOut:
    """Return latency, token usage, and cost per answer from query_log."""
    rows = db.execute(
        select(QueryLog, Message, User)
        .join(Message, QueryLog.message_id == Message.id)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .join(User, Conversation.user_id == User.id)
        .order_by(QueryLog.id.desc())
    ).all()

    total_queries = len(rows)
    avg_latency = (
        round(sum(q.latency_ms for q, _, _ in rows) / total_queries, 1) if total_queries else 0.0
    )
    total_in = sum(q.tokens_in for q, _, _ in rows)
    total_out = sum(q.tokens_out for q, _, _ in rows)
    total_cost = round(sum(q.cost for q, _, _ in rows), 6)

    entries = [
        AdminStatsEntry(
            id=q.id,
            message_id=m.id,
            user_email=u.email,
            answer_preview=m.content[:140],
            latency_ms=q.latency_ms,
            retrieval_ms=q.retrieval_ms,
            llm_ms=q.llm_ms,
            tokens_in=q.tokens_in,
            tokens_out=q.tokens_out,
            cost=q.cost,
            created_at=m.created_at,
        )
        for q, m, u in rows[:50]
    ]
    return AdminStatsOut(
        total_queries=total_queries,
        avg_latency_ms=avg_latency,
        total_tokens_in=total_in,
        total_tokens_out=total_out,
        total_cost=total_cost,
        entries=entries,
    )
