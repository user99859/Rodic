"""FastAPI application entrypoint."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from threading import Event, Thread

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import admin, auth, chat, documents, health, search
from app.core.config import get_settings
from app.ingestion.embedder import get_embedder

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Pre-warm the baked embedding model at startup so the first query is fast."""
    settings = get_settings()
    if settings.embedder_mode != "fake":
        get_embedder()

    worker_thread: Thread | None = None
    worker_stop: Event | None = None
    if settings.run_inline_worker:
        from worker.worker import run_worker_loop

        worker_stop = Event()
        worker_thread = Thread(
            target=run_worker_loop,
            args=(worker_stop,),
            name="document-worker",
            daemon=True,
        )
        worker_thread.start()

    try:
        yield
    finally:
        if worker_stop is not None and worker_thread is not None:
            worker_stop.set()
            worker_thread.join(timeout=10)
            if worker_thread.is_alive():
                logger.warning("Document worker did not stop within 10 seconds.")


def create_app() -> FastAPI:
    """Construct and configure the FastAPI instance."""
    settings = get_settings()
    app = FastAPI(
        title="RodicRAG - Project Document Assistant",
        version="0.1.0",
        lifespan=_lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(documents.router)
    app.include_router(search.router)
    app.include_router(chat.router)
    return app


app = create_app()
