"""Shared pytest fixtures for Phase 1 API and database tests."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.db.seed import seed_initial_data
from app.db.session import SessionLocal
from app.main import app


@pytest.fixture(scope="session", autouse=True)
def ensure_seeded_db() -> None:
    """Guarantee seed packages and demo accounts exist before tests run."""
    with SessionLocal() as db:
        seed_initial_data(db)


@pytest.fixture()
def client() -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient wired to the live application."""
    with TestClient(app) as test_client:
        yield test_client
