"""Application settings loaded from environment variables."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed configuration for API, worker, and database connections."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://rodic:rodic@db:5432/rodicrag"
    jwt_secret: str = "dev-only-change-me-in-production-32-bytes-min"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480
    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    embed_model: str = "BAAI/bge-small-en-v1.5"
    embedder_mode: str = "sentence_transformer"
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    llm_api_key: str = ""
    llm_model: str = "gemini-3.5-flash-lite"
    price_in_per_1k: float = 0.0
    price_out_per_1k: float = 0.0

    upload_dir: str = "/app/uploads"
    max_upload_mb: int = 50
    worker_poll_seconds: float = 2.0
    run_inline_worker: bool = False
    no_answer_sim_threshold: float = 0.66
    chat_rate_limit_per_min: int = 30

    @property
    def cors_origin_list(self) -> list[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance so env parsing happens once."""
    return Settings()
