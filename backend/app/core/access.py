"""Single source of truth for SQL document and chunk access control."""

from __future__ import annotations

from sqlalchemy import ColumnElement, and_, false, or_

from app.db.models import Chunk, Document, User


def is_user_active(user: User) -> bool:
    """Return True only when the account status is explicitly active."""
    return getattr(user, "status", "active") == "active"


def user_package_ids(user: User) -> list[int]:
    """Return assigned package primary keys for an active engineer user."""
    if not is_user_active(user):
        return []
    return [pkg.id for pkg in user.packages]


def document_access_filter(user: User) -> ColumnElement[bool]:
    """Build the mandatory SQL WHERE filter on Document rows.

    Non-active users (pending or disabled) receive zero rows. Active users follow:
    documents.is_current AND (package_id IS NULL OR
    package_id = ANY(:user_package_ids) OR :role IN ('admin', 'head_office')).
    """
    if not is_user_active(user):
        return false()

    if user.role in ("admin", "head_office"):
        return Document.is_current.is_(True)

    pkg_ids = user_package_ids(user)
    if pkg_ids:
        pkg_clause = or_(Document.package_id.is_(None), Document.package_id.in_(pkg_ids))
    else:
        pkg_clause = Document.package_id.is_(None)
    return and_(Document.is_current.is_(True), pkg_clause)


def chunk_access_filter(user: User) -> ColumnElement[bool]:
    """Build the matching SQL WHERE filter on Chunk rows (joined or denormalized).

    Uses the exact same active-status and permission rule on Chunk.is_current
    and Chunk.package_id alongside Document.is_current.
    """
    if not is_user_active(user):
        return false()

    if user.role in ("admin", "head_office"):
        return and_(Chunk.is_current.is_(True), Document.is_current.is_(True))

    pkg_ids = user_package_ids(user)
    if pkg_ids:
        pkg_clause = or_(Chunk.package_id.is_(None), Chunk.package_id.in_(pkg_ids))
    else:
        pkg_clause = Chunk.package_id.is_(None)
    return and_(Chunk.is_current.is_(True), Document.is_current.is_(True), pkg_clause)
