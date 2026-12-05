"""Phase 1 health endpoint tests."""

from threading import Event

from fastapi.testclient import TestClient


def test_health_returns_200(client: TestClient) -> None:
    """Verify /health succeeds when PostgreSQL is reachable."""
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_inline_worker_stops_with_app_lifespan(monkeypatch) -> None:
    """The optional inline worker should stop when the API lifespan ends."""
    import app.main as main
    from app.core.config import Settings

    started = Event()
    stopped = Event()

    def fake_worker(stop_event: Event) -> None:
        started.set()
        if stop_event.wait(timeout=2):
            stopped.set()

    monkeypatch.setattr(
        main,
        "get_settings",
        lambda: Settings(embedder_mode="fake", run_inline_worker=True),
    )
    monkeypatch.setattr("worker.worker.run_worker_loop", fake_worker)

    with TestClient(main.create_app()):
        assert started.wait(timeout=1)

    assert stopped.wait(timeout=1)
