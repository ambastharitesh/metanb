"""Application configuration loaded from environment / .env."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", case_sensitive=True, extra="ignore"
    )

    APP_NAME: str = "Metaproject Insights API"
    APP_VERSION: str = "0.1.0"
    API_V1_PREFIX: str = "/api/v1"
    DEBUG: bool = False

    # Database (shared RDS instance)
    DB_HOST: str
    DB_PORT: int = 3306
    DB_NAME: str = "clair-meta-db"

    APP_DB_USER: str
    APP_DB_PASSWORD: str
    ANALYTICS_DB_USER: str
    ANALYTICS_DB_PASSWORD: str

    # Auth
    JWT_SECRET: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 720

    # Anthropic
    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_ROUTER_MODEL: str = "claude-haiku-4-5-20251001"
    ANTHROPIC_SYNTH_MODEL: str = "claude-sonnet-4-6"
    # Used for "deep" retrieval mode; falls back to ANTHROPIC_SYNTH_MODEL if unset.
    ANTHROPIC_DEEP_SYNTH_MODEL: str = "claude-opus-4-8"

    # Embeddings / vector search (Phase 2)
    VOYAGE_API_KEY: str = ""
    VOYAGE_EMBED_MODEL: str = "voyage-3-large"
    VOYAGE_RERANK_MODEL: str = "rerank-2.5"
    EMBED_DIM: int = 1024
    QDRANT_URL: str = ""
    QDRANT_API_KEY: str = ""
    QDRANT_COLLECTION: str = "metavideos_transcripts"
    EMBED_TOP_K: int = 50  # candidates fetched from the vector store
    RERANK_TOP_N: int = 12  # chunks kept after reranking

    # Video playback (CloudFront transcoded output). The video_path from the
    # metavideos table is appended to this base to form a playable URL. Availability
    # is verified per video and cached (see app_video_availability).
    CFT_VIDEO_BASE_URL: str = "https://output-cft.producttube.com/standard/"
    VIDEO_CHECK_TIMEOUT_SECONDS: float = 8.0
    VIDEO_CHECK_CONCURRENCY: int = 10
    # Re-verify a previously-missing video after this many days (available ones stick).
    VIDEO_MISS_RECHECK_DAYS: int = 14

    # Query guard
    MAX_RESULT_ROWS: int = 1000
    QUERY_TIMEOUT_SECONDS: int = 15  # hard cap on LLM-generated SQL
    ANALYTICS_BACKSTOP_SECONDS: int = 60  # generous backstop for our own trusted queries

    # CORS
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    def _url(self, user: str, password: str) -> str:
        from urllib.parse import quote_plus

        return (
            f"mysql+pymysql://{quote_plus(user)}:{quote_plus(password)}"
            f"@{self.DB_HOST}:{self.DB_PORT}/{quote_plus(self.DB_NAME)}"
            "?charset=utf8mb4"  # 4-byte safe: emojis/special chars store without corruption
        )

    @property
    def APP_DATABASE_URL(self) -> str:
        return self._url(self.APP_DB_USER, self.APP_DB_PASSWORD)

    @property
    def ANALYTICS_DATABASE_URL(self) -> str:
        return self._url(self.ANALYTICS_DB_USER, self.ANALYTICS_DB_PASSWORD)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
