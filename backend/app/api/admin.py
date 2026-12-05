"""Admin-only system status and full user lifecycle management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import require_role
from app.api.user_helpers import (
    VALID_ROLES,
    VALID_STATUSES,
    PackageOut,
    UserOut,
    normalize_and_validate_email,
    record_audit,
    serialize_user,
    user_snapshot,
    validate_password_strength,
)
from app.core.security import hash_password
from app.db.models import Document, Job, Package, User
from app.db.session import get_db

router = APIRouter(prefix="/api/admin", tags=["admin"])


class AdminCreateUserRequest(BaseModel):
    """Payload for directly creating an active user with a temporary password."""

    full_name: str = Field(min_length=1, max_length=255)
    email: str = Field(min_length=3, max_length=255)
    role: str = Field(default="engineer")
    packages: list[str] = Field(default_factory=list)
    temporary_password: str = Field(min_length=1)


class AdminUpdateUserRequest(BaseModel):
    """Partial update payload for editing user name, role, packages, or status."""

    full_name: str | None = Field(default=None, max_length=255)
    role: str | None = None
    packages: list[str] | None = None
    status: str | None = None


class AdminApproveUserRequest(BaseModel):
    """Approval payload specifying assigned role and package codes."""

    role: str = Field(default="engineer")
    packages: list[str] = Field(default_factory=list)


class AdminResetPasswordRequest(BaseModel):
    """Payload for issuing a new temporary password requiring first-login change."""

    temporary_password: str = Field(min_length=1)


def _validate_role(role: str) -> str:
    clean = role.strip()
    if clean not in VALID_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid role '{role}'. Allowed: {', '.join(sorted(VALID_ROLES))}",
        )
    return clean


def _validate_status(value: str) -> str:
    clean = value.strip()
    if clean not in VALID_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid status '{value}'. Allowed: {', '.join(sorted(VALID_STATUSES))}",
        )
    return clean


def _resolve_packages(db: Session, package_codes: list[str]) -> list[Package]:
    clean_codes = sorted({c.strip() for c in package_codes if c.strip()})
    if not clean_codes:
        return []
    pkgs = db.scalars(select(Package).where(Package.code.in_(clean_codes))).all()
    found = {p.code: p for p in pkgs}
    missing = [code for code in clean_codes if code not in found]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown package code(s): {', '.join(missing)}",
        )
    return [found[code] for code in clean_codes]


def _get_target_user(db: Session, user_id: int) -> User:
    user = db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


def _guard_last_active_admin(
    db: Session,
    target: User,
    *,
    next_role: str,
    next_status: str,
) -> None:
    """Prevent disabling or demoting the last remaining active admin account."""
    losing_admin = (
        target.role == "admin"
        and target.status == "active"
        and (next_role != "admin" or next_status != "active")
    )
    if not losing_admin:
        return
    active_admin_count = (
        db.scalar(
            select(func.count())
            .select_from(User)
            .where(User.role == "admin", User.status == "active")
        )
        or 0
    )
    if active_admin_count <= 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot disable or demote the last active admin.",
        )


@router.get("/status")
def admin_status(
    current_user: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Return basic system counts; accessible only to admin accounts."""
    doc_count = db.scalar(select(func.count()).select_from(Document)) or 0
    job_count = db.scalar(select(func.count()).select_from(Job)) or 0
    return {
        "status": "ok",
        "admin_email": current_user.email,
        "documents": doc_count,
        "jobs": job_count,
    }


@router.get("/packages", response_model=list[PackageOut])
def list_packages(
    _: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> list[PackageOut]:
    """List contract packages available for user assignment."""
    pkgs = db.scalars(select(Package).order_by(Package.code.asc())).all()
    return [PackageOut(id=p.id, code=p.code, name=p.name) for p in pkgs]


@router.get("/users", response_model=list[UserOut])
def list_users(
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
    _: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> list[UserOut]:
    """List accounts with optional status filter and name/email search."""
    stmt = select(User)
    if status_filter is not None and status_filter.strip():
        clean_status = _validate_status(status_filter)
        stmt = stmt.where(User.status == clean_status)
    if q is not None and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.email.ilike(pattern), User.full_name.ilike(pattern)))
    users = db.scalars(stmt.order_by(User.id.asc())).all()
    return [serialize_user(user) for user in users]


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: AdminCreateUserRequest,
    current_user: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> UserOut:
    """Directly create an active user with a temporary password requiring reset."""
    clean_name = payload.full_name.strip()
    if not clean_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Full name is required.",
        )
    normalized_email = normalize_and_validate_email(payload.email)
    role = _validate_role(payload.role)
    validate_password_strength(payload.temporary_password)

    existing = db.scalar(select(User).where(func.lower(User.email) == normalized_email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists.",
        )

    pkgs = _resolve_packages(db, payload.packages)
    user = User(
        email=normalized_email,
        full_name=clean_name,
        password_hash=hash_password(payload.temporary_password),
        role=role,
        status="active",
        must_change_password=True,
        packages=pkgs,
    )
    db.add(user)
    db.flush()
    record_audit(
        db,
        actor_user_id=current_user.id,
        target_user_id=user.id,
        action="admin_create_user",
        old_value=None,
        new_value=user_snapshot(user),
    )
    db.commit()
    db.refresh(user)
    return serialize_user(user)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    payload: AdminUpdateUserRequest,
    current_user: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> UserOut:
    """Update a user's full name, role, package assignments, or status."""
    user = _get_target_user(db, user_id)
    old_val = user_snapshot(user)

    next_role = _validate_role(payload.role) if payload.role is not None else user.role
    next_status = _validate_status(payload.status) if payload.status is not None else user.status
    _guard_last_active_admin(db, user, next_role=next_role, next_status=next_status)

    if payload.full_name is not None:
        clean_name = payload.full_name.strip()
        if not clean_name:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Full name cannot be empty.",
            )
        user.full_name = clean_name
    user.role = next_role
    user.status = next_status
    if payload.packages is not None:
        user.packages = _resolve_packages(db, payload.packages)

    record_audit(
        db,
        actor_user_id=current_user.id,
        target_user_id=user.id,
        action="admin_update_user",
        old_value=old_val,
        new_value=user_snapshot(user),
    )
    db.commit()
    db.refresh(user)
    return serialize_user(user)


@router.post("/users/{user_id}/approve", response_model=UserOut)
def approve_user(
    user_id: int,
    payload: AdminApproveUserRequest,
    current_user: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> UserOut:
    """Approve a user account, activating it with assigned role and packages."""
    user = _get_target_user(db, user_id)
    old_val = user_snapshot(user)
    role = _validate_role(payload.role)
    pkgs = _resolve_packages(db, payload.packages)

    user.role = role
    user.packages = pkgs
    user.status = "active"

    record_audit(
        db,
        actor_user_id=current_user.id,
        target_user_id=user.id,
        action="admin_approve_user",
        old_value=old_val,
        new_value=user_snapshot(user),
    )
    db.commit()
    db.refresh(user)
    return serialize_user(user)


@router.post("/users/{user_id}/reset-password", response_model=UserOut)
def reset_user_password(
    user_id: int,
    payload: AdminResetPasswordRequest,
    current_user: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
) -> UserOut:
    """Issue a new temporary password and force password change at next login."""
    user = _get_target_user(db, user_id)
    validate_password_strength(payload.temporary_password)

    old_val = {"must_change_password": user.must_change_password}
    user.password_hash = hash_password(payload.temporary_password)
    user.must_change_password = True

    record_audit(
        db,
        actor_user_id=current_user.id,
        target_user_id=user.id,
        action="admin_reset_password",
        old_value=old_val,
        new_value={"must_change_password": True, "password_reset": True},
    )
    db.commit()
    db.refresh(user)
    return serialize_user(user)
