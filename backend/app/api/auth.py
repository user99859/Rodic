"""Authentication routes for signup, login, password change, and user inspection."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.user_helpers import (
    PackageOut,
    UserOut,
    normalize_and_validate_email,
    record_audit,
    serialize_user,
    user_snapshot,
    validate_password_strength,
)
from app.core.security import create_access_token, hash_password, verify_password
from app.db.models import User
from app.db.session import get_db

router = APIRouter(prefix="/api/auth", tags=["auth"])

SIGNUP_RATE_LIMIT_PER_MIN = 5
_signup_lock = threading.Lock()
_signup_buckets: dict[str, deque[float]] = defaultdict(deque)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"


def _enforce_signup_rate_limit(ip: str) -> None:
    """Sliding-window rate limiter on POST /api/auth/signup (5 req/min per IP)."""
    now = time.monotonic()
    cutoff = now - 60.0
    with _signup_lock:
        bucket = _signup_buckets[ip]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= SIGNUP_RATE_LIMIT_PER_MIN:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many signup attempts from this IP; please wait a minute.",
            )
        bucket.append(now)


def reset_signup_rate_limit() -> None:
    """Clear in-memory signup rate-limit buckets (used by automated tests)."""
    with _signup_lock:
        _signup_buckets.clear()


class LoginRequest(BaseModel):
    """Email and password payload for obtaining a JWT."""

    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1)


class SignupRequest(BaseModel):
    """Public self-signup payload; ignores any extra fields like role or packages."""

    model_config = ConfigDict(extra="ignore")

    full_name: str = Field(min_length=1, max_length=255)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1)


class ChangePasswordRequest(BaseModel):
    """Logged-in user's request to replace a temporary or existing password."""

    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=1)


class LoginResponse(BaseModel):
    """JWT access token paired with the authenticated user's profile."""

    access_token: str
    token_type: str = "bearer"
    user: UserOut


__all__ = ["PackageOut", "UserOut", "LoginResponse", "_serialize_user", "router"]


def _serialize_user(user: User) -> UserOut:
    return serialize_user(user)


@router.post("/signup", status_code=status.HTTP_201_CREATED)
def signup(
    payload: SignupRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Register a pending engineer account pending admin approval."""
    _enforce_signup_rate_limit(_client_ip(request))

    clean_name = payload.full_name.strip()
    if not clean_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Full name is required.",
        )
    normalized_email = normalize_and_validate_email(payload.email)
    validate_password_strength(payload.password)

    existing = db.scalar(select(User).where(func.lower(User.email) == normalized_email))
    if existing is not None:
        # Generic error so public signup never leaks whether an email is already registered
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to create account with the provided details.",
        )

    user = User(
        email=normalized_email,
        full_name=clean_name,
        password_hash=hash_password(payload.password),
        role="engineer",
        status="pending",
        must_change_password=False,
        packages=[],
    )
    db.add(user)
    db.flush()
    record_audit(
        db,
        actor_user_id=user.id,
        target_user_id=user.id,
        action="user_signup",
        old_value=None,
        new_value=user_snapshot(user),
    )
    db.commit()
    return {"message": "Request received. An admin will approve your account."}


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> LoginResponse:
    """Authenticate an active user by email and password and issue a signed JWT."""
    normalized_email = payload.email.strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == normalized_email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if user.status == "pending":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is waiting for admin approval.",
        )
    if user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been disabled. Contact an administrator.",
        )

    user.last_login_at = datetime.now(UTC)
    db.commit()
    db.refresh(user)
    token = create_access_token(user_id=user.id, email=user.email, role=user.role)
    return LoginResponse(access_token=token, user=serialize_user(user))


@router.post("/change-password", response_model=UserOut)
def change_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    """Allow the signed-in user to change their password and clear must_change_password."""
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )
    validate_password_strength(payload.new_password)

    old_val = {"must_change_password": current_user.must_change_password}
    current_user.password_hash = hash_password(payload.new_password)
    current_user.must_change_password = False
    record_audit(
        db,
        actor_user_id=current_user.id,
        target_user_id=current_user.id,
        action="user_change_password",
        old_value=old_val,
        new_value={"must_change_password": False, "password_changed": True},
    )
    db.commit()
    db.refresh(current_user)
    return serialize_user(current_user)


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)) -> UserOut:
    """Return the authenticated caller's profile and assigned packages."""
    return serialize_user(current_user)
