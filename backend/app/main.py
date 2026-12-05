"""FastAPI application entrypoint."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import admin, auth, chat, documents, health, search
from app.core.config import get_settings
from app.ingestion.embedder import get_embedder


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Pre-warm the baked embedding model at startup so the first query is fast."""
    if get_settings().embedder_mode != "fake":
        get_embedder()
    yield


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
