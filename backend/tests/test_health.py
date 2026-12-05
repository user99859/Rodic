"""Phase 1 health endpoint tests."""

from fastapi.testclient import TestClient


def test_health_returns_200(client: TestClient) -> None:
    """Verify /health succeeds when PostgreSQL is reachable."""
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
