"""Shared user serialization, validation, and audit-log helpers."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from fastapi import HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.models import AuditLog, User

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
VALID_ROLES = {"engineer", "head_office", "admin"}
VALID_STATUSES = {"pending", "active", "disabled"}


class PackageOut(BaseModel):
    """Public representation of a contract package assigned to a user."""

    id: int
    code: str
    name: str


class UserOut(BaseModel):
    """Safe user profile returned to callers (never includes password_hash)."""

    id: int
    email: str
    full_name: str
    role: str
    status: str
    must_change_password: bool
    created_at: datetime
    last_login_at: datetime | None = None
    packages: list[PackageOut]


def serialize_user(user: User) -> UserOut:
    """Convert an ORM User into a safe API response schema."""
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        status=user.status,
        must_change_password=user.must_change_password,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
        packages=[PackageOut(id=p.id, code=p.code, name=p.name) for p in user.packages],
    )


def user_snapshot(user: User) -> dict[str, Any]:
    """Return non-sensitive user fields for audit log snapshots."""
    return {
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "status": user.status,
        "must_change_password": user.must_change_password,
        "packages": sorted(p.code for p in user.packages),
    }


def normalize_and_validate_email(raw_email: str) -> str:
    """Lowercase and validate basic email syntax."""
    email = raw_email.strip().lower()
    if len(email) > 255 or not EMAIL_RE.match(email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter a valid email address.",
        )
    return email


def validate_password_strength(password: str) -> None:
    """Require >= 8 characters with at least one ASCII letter and one digit."""
    if (
        len(password) < 8
        or not re.search(r"[A-Za-z]", password)
        or not re.search(r"[0-9]", password)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters and include a letter and a number.",
        )


def record_audit(
    db: Session,
    *,
    actor_user_id: int | None,
    target_user_id: int | None,
    action: str,
    old_value: dict[str, Any] | None,
    new_value: dict[str, Any] | None,
) -> None:
    """Insert an audit_logs row in the caller's transaction."""
    db.add(
        AuditLog(
            actor_user_id=actor_user_id,
            target_user_id=target_user_id,
            action=action,
            old_value=old_value,
            new_value=new_value,
        )
    )
