"""Embedding providers: BAAI/bge-small-en-v1.5 and deterministic FakeEmbedder."""

from __future__ import annotations

import hashlib
import math
import re
from functools import lru_cache
from typing import Protocol

from app.core.config import get_settings

EMBED_DIM = 384
_WORD_RE = re.compile(r"[a-z0-9]+(?:\.[a-z0-9]+)*")


class Embedder(Protocol):
    """Protocol implemented by both production and unit-test embedders."""

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of passage texts into 384-d unit vectors."""

    def embed_query(self, text: str) -> list[float]:
        """Embed a single search query into a 384-d unit vector."""


class FakeEmbedder:
    """Deterministic 384-d hashed-bow embedder for fast offline pytest runs."""

    def _encode_one(self, text: str) -> list[float]:
        vec = [0.0] * EMBED_DIM
        tokens = _WORD_RE.findall(text.lower())
        if not tokens:
            vec[0] = 1.0
            return vec
        for tok in tokens:
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:2], "big") % EMBED_DIM
            sign = 1.0 if (digest[2] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._encode_one(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._encode_one(text)


class SentenceTransformerEmbedder:
    """Production embedder using BAAI/bge-small-en-v1.5 (384 dims)."""

    def __init__(self, model_name: str) -> None:
        from sentence_transformers import SentenceTransformer

        self._model = SentenceTransformer(model_name)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vecs = self._model.encode(texts, normalize_embeddings=True, batch_size=32)
        return [v.tolist() for v in vecs]

    def embed_query(self, text: str) -> list[float]:
        prefixed = f"Represent this sentence for searching relevant passages: {text}"
        vec = self._model.encode([prefixed], normalize_embeddings=True)[0]
        return vec.tolist()


@lru_cache
def get_embedder() -> Embedder:
    """Return configured embedder instance (cached per process)."""
    settings = get_settings()
    if settings.embedder_mode == "fake":
        return FakeEmbedder()
    return SentenceTransformerEmbedder(settings.embed_model)
