"""Phase 1 authentication, JWT, and role-guard tests."""

from collections.abc import Generator
from datetime import timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.api.auth import reset_signup_rate_limit
from app.core.access import document_access_filter
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.db.models import AuditLog, Document, User
from app.db.seed import DEFAULT_SEED_PASSWORD
from app.db.session import SessionLocal
from app.ingestion.embedder import FakeEmbedder
from app.retrieval.search import search


def test_password_hash_and_verify() -> None:
    """Password hashing produces a salted bcrypt digest that verifies correctly."""
    digest = hash_password("Secret#123")
    assert digest != "Secret#123"
    assert verify_password("Secret#123", digest) is True
    assert verify_password("wrong", digest) is False


def test_expired_jwt_rejected() -> None:
    """Expired JWT tokens raise ExpiredSignatureError on decode."""
    token = create_access_token(
        user_id=1,
        email="admin@demo.test",
        role="admin",
        expires_delta=timedelta(seconds=-5),
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(token)


@pytest.mark.parametrize(
    ("email", "expected_role", "expected_packages"),
    [
        ("admin@demo.test", "admin", []),
        ("eng1@demo.test", "engineer", ["PKG-1"]),
        ("eng2@demo.test", "engineer", ["PKG-2"]),
        ("head@demo.test", "head_office", []),
    ],
)
def test_seed_users_can_login_and_fetch_me(
    client: TestClient,
    email: str,
    expected_role: str,
    expected_packages: list[str],
) -> None:
    """All 4 seed accounts log in with Demo@1234 and return expected roles/packages."""
    login_resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": DEFAULT_SEED_PASSWORD},
    )
    assert login_resp.status_code == 200
    data = login_resp.json()
    assert data["token_type"] == "bearer"
    assert data["user"]["email"] == email
    assert data["user"]["role"] == expected_role
    assert [p["code"] for p in data["user"]["packages"]] == expected_packages

    me_resp = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {data['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == email


def test_invalid_password_returns_401(client: TestClient) -> None:
    """Wrong password is rejected with HTTP 401."""
    resp = client.post(
        "/api/auth/login",
        json={"email": "admin@demo.test", "password": "WrongPassword"},
    )
    assert resp.status_code == 401


def test_unauthenticated_me_returns_401(client: TestClient) -> None:
    """Calling /api/auth/me without a Bearer token returns HTTP 401."""
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401


def test_engineer_and_head_office_forbidden_from_admin_endpoints(client: TestClient) -> None:
    """Non-admin users calling admin-only endpoints receive HTTP 403."""
    for email in ("eng1@demo.test", "eng2@demo.test", "head@demo.test"):
        login_resp = client.post(
            "/api/auth/login",
            json={"email": email, "password": DEFAULT_SEED_PASSWORD},
        )
        token = login_resp.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        status_resp = client.get("/api/admin/status", headers=headers)
        assert status_resp.status_code == 403

        users_resp = client.get("/api/admin/users", headers=headers)
        assert users_resp.status_code == 403


def test_admin_can_access_admin_endpoints(client: TestClient) -> None:
    """Admin account receives HTTP 200 on admin-only status and users endpoints."""
    login_resp = client.post(
        "/api/auth/login",
        json={"email": "admin@demo.test", "password": DEFAULT_SEED_PASSWORD},
    )
    token = login_resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    status_resp = client.get("/api/admin/status", headers=headers)
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "ok"

    users_resp = client.get("/api/admin/users", headers=headers)
    assert users_resp.status_code == 200
    assert len(users_resp.json()) >= 4


@pytest.fixture()
def cleanup_test_users() -> Generator[list[str], None, None]:
    """Delete test user accounts (lowercased emails) and their audit rows after test."""
    emails: list[str] = []
    reset_signup_rate_limit()
    yield emails
    if emails:
        lower_emails = [e.strip().lower() for e in emails]
        with SessionLocal() as db:
            uid_rows = db.scalars(select(User.id).where(User.email.in_(lower_emails))).all()
            if uid_rows:
                db.execute(
                    delete(AuditLog).where(
                        (AuditLog.target_user_id.in_(uid_rows))
                        | (AuditLog.actor_user_id.in_(uid_rows))
                    )
                )
            db.execute(delete(User).where(User.email.in_(lower_emails)))
            db.commit()
    reset_signup_rate_limit()


def _admin_headers(client: TestClient) -> dict[str, str]:
    resp = client.post(
        "/api/auth/login",
        json={"email": "admin@demo.test", "password": DEFAULT_SEED_PASSWORD},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_signup_pending_ignores_role_and_packages_and_enforces_access_after_approval(
    client: TestClient,
    cleanup_test_users: list[str],
) -> None:
    """Self-signup creates pending engineer; blocks access until approved; PKG-1 filter holds."""
    email = "NewUser.Test@Demo.Test"
    cleanup_test_users.append(email)

    # Attempt privilege escalation in signup payload
    signup_resp = client.post(
        "/api/auth/signup",
        headers={"X-Forwarded-For": "198.51.100.11"},
        json={
            "full_name": "New Engineer",
            "email": email,
            "password": "Password123",
            "role": "admin",
            "packages": ["PKG-1", "PKG-2"],
        },
    )
    assert signup_resp.status_code == 201

    # Duplicate email with different case is rejected with generic error (never reveals existence)
    dup_resp = client.post(
        "/api/auth/signup",
        headers={"X-Forwarded-For": "198.51.100.11"},
        json={
            "full_name": "Another",
            "email": "newuser.test@demo.test",
            "password": "Password123",
        },
    )
    assert dup_resp.status_code == 400
    assert "exists" not in dup_resp.json()["detail"].lower()

    # Pending user cannot log in
    pending_login = client.post(
        "/api/auth/login",
        json={"email": email.lower(), "password": "Password123"},
    )
    assert pending_login.status_code == 403
    assert pending_login.json()["detail"] == "Your account is waiting for admin approval."

    # Verify DB state: engineer, pending, zero packages, and access filter + search return zero rows
    with SessionLocal() as db:
        pending_user = db.scalar(select(User).where(User.email == email.lower()))
        assert pending_user is not None
        assert pending_user.role == "engineer"
        assert pending_user.status == "pending"
        assert pending_user.packages == []
        assert db.scalars(select(Document).where(document_access_filter(pending_user))).all() == []
        s_resp = search("retention", pending_user, db=db, embedder=FakeEmbedder())
        assert s_resp.chunks == []

        # Even a pre-minted token for a pending user is rejected with 401
        pending_tok = create_access_token(pending_user.id, pending_user.email, pending_user.role)

    pending_hdr = {"Authorization": f"Bearer {pending_tok}"}
    assert client.get("/api/auth/me", headers=pending_hdr).status_code == 401
    assert client.get("/api/documents", headers=pending_hdr).status_code == 401
    assert (
        client.post("/api/chat", headers=pending_hdr, json={"question": "clause 13.3"}).status_code
        == 401
    )

    # Admin filters & approves with PKG-1
    adm_hdr = _admin_headers(client)
    pending_list = client.get("/api/admin/users?status=pending&q=newuser", headers=adm_hdr)
    assert pending_list.status_code == 200
    assert len(pending_list.json()) == 1
    user_id = pending_list.json()[0]["id"]

    approve_resp = client.post(
        f"/api/admin/users/{user_id}/approve",
        headers=adm_hdr,
        json={"role": "engineer", "packages": ["PKG-1"]},
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["status"] == "active"
    assert [p["code"] for p in approve_resp.json()["packages"]] == ["PKG-1"]

    # Active approved user can now log in, access PKG-1 + all docs, and sees ZERO PKG-2 docs
    active_login = client.post(
        "/api/auth/login",
        json={"email": email.lower(), "password": "Password123"},
    )
    assert active_login.status_code == 200
    active_hdr = {"Authorization": f"Bearer {active_login.json()['access_token']}"}
    docs_resp = client.get("/api/documents", headers=active_hdr)
    assert docs_resp.status_code == 200
    pkg_codes = {d["package_code"] for d in docs_resp.json()}
    assert "all" in pkg_codes
    assert "PKG-1" in pkg_codes
    assert "PKG-2" not in pkg_codes

    with SessionLocal() as db:
        approved_user = db.scalar(select(User).where(User.id == user_id))
        assert approved_user is not None
        res = search("package two progress minutes", approved_user, db=db, embedder=FakeEmbedder())
        for c in res.chunks:
            assert c.package_id != 2


def test_disabled_user_jwt_rejected_and_engineer_forbidden_from_admin_users(
    client: TestClient,
    cleanup_test_users: list[str],
) -> None:
    """Disabling an active user invalidates their existing JWT immediately; non-admins get 403."""
    adm_hdr = _admin_headers(client)
    temp_email = "disable.target@demo.test"
    cleanup_test_users.append(temp_email)

    create_resp = client.post(
        "/api/admin/users",
        headers=adm_hdr,
        json={
            "full_name": "Temp User",
            "email": temp_email,
            "role": "engineer",
            "packages": ["PKG-1"],
            "temporary_password": "TempPass99",
        },
    )
    assert create_resp.status_code == 201
    target_id = create_resp.json()["id"]

    # must_change_password blocks everything except /api/auth/change-password
    first_login = client.post(
        "/api/auth/login",
        json={"email": temp_email, "password": "TempPass99"},
    )
    assert first_login.status_code == 200
    assert first_login.json()["user"]["must_change_password"] is True
    temp_hdr = {"Authorization": f"Bearer {first_login.json()['access_token']}"}

    assert client.get("/api/auth/me", headers=temp_hdr).status_code == 403
    assert client.get("/api/documents", headers=temp_hdr).status_code == 403
    assert client.post("/api/chat", headers=temp_hdr, json={"question": "hi"}).status_code == 403

    chg_resp = client.post(
        "/api/auth/change-password",
        headers=temp_hdr,
        json={"current_password": "TempPass99", "new_password": "FinalPass99"},
    )
    assert chg_resp.status_code == 200
    assert chg_resp.json()["must_change_password"] is False
    assert client.get("/api/documents", headers=temp_hdr).status_code == 200

    # Engineer calling any /api/admin/users endpoint receives 403
    assert client.get("/api/admin/users", headers=temp_hdr).status_code == 403
    assert (
        client.post(
            "/api/admin/users",
            headers=temp_hdr,
            json={
                "full_name": "X",
                "email": "x@demo.test",
                "role": "engineer",
                "packages": [],
                "temporary_password": "Password1",
            },
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/admin/users/{target_id}",
            headers=temp_hdr,
            json={"full_name": "Hacked"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/admin/users/{target_id}/approve",
            headers=temp_hdr,
            json={"role": "admin", "packages": []},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/admin/users/{target_id}/reset-password",
            headers=temp_hdr,
            json={"temporary_password": "Password1"},
        ).status_code
        == 403
    )

    # Admin disables target -> existing JWT immediately receives 401
    dis_resp = client.patch(
        f"/api/admin/users/{target_id}",
        headers=adm_hdr,
        json={"status": "disabled"},
    )
    assert dis_resp.status_code == 200
    assert dis_resp.json()["status"] == "disabled"
    assert client.get("/api/auth/me", headers=temp_hdr).status_code == 401
    assert client.get("/api/documents", headers=temp_hdr).status_code == 401

    # Re-enable + reset-password forces must_change_password again & writes audit logs
    assert (
        client.patch(f"/api/admin/users/{target_id}", headers=adm_hdr, json={"status": "active"}).status_code
        == 200
    )
    rst_resp = client.post(
        f"/api/admin/users/{target_id}/reset-password",
        headers=adm_hdr,
        json={"temporary_password": "ResetPass12"},
    )
    assert rst_resp.status_code == 200
    assert rst_resp.json()["must_change_password"] is True

    with SessionLocal() as db:
        actions = db.scalars(
            select(AuditLog.action).where(AuditLog.target_user_id == target_id)
        ).all()
        assert "admin_create_user" in actions
        assert "user_change_password" in actions
        assert "admin_update_user" in actions
        assert "admin_reset_password" in actions


def test_last_active_admin_cannot_be_disabled_or_demoted_and_signup_rate_limit(
    client: TestClient,
    cleanup_test_users: list[str],
) -> None:
    """Protect last active admin against self-disable/demotion and enforce 5/min signup rate limit."""
    adm_hdr = _admin_headers(client)
    with SessionLocal() as db:
        admin_user = db.scalar(select(User).where(User.email == "admin@demo.test"))
        assert admin_user is not None
        admin_id = admin_user.id

    assert (
        client.patch(
            f"/api/admin/users/{admin_id}",
            headers=adm_hdr,
            json={"status": "disabled"},
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"/api/admin/users/{admin_id}",
            headers=adm_hdr,
            json={"role": "engineer"},
        ).status_code
        == 400
    )

    ip_hdr = {"X-Forwarded-For": "203.0.113.77"}
    for i in range(5):
        e = f"ratelimit_{i}@demo.test"
        cleanup_test_users.append(e)
        r = client.post(
            "/api/auth/signup",
            headers=ip_hdr,
            json={"full_name": f"RL {i}", "email": e, "password": "Password1"},
        )
        assert r.status_code == 201
    sixth = client.post(
        "/api/auth/signup",
        headers=ip_hdr,
        json={"full_name": "RL 6", "email": "ratelimit_6@demo.test", "password": "Password1"},
    )
    assert sixth.status_code == 429
