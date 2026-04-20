from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "RecruitMind AI"
    api_prefix: str = "/api"
    frontend_origin: str = "http://localhost:5173"

    database_url: str = "sqlite:///./backend/data/recruitmind.db"
    upload_dir: str = "backend/data/uploads"
    thumbnail_dir: str = "backend/data/thumbnails"
    vector_data_dir: str = "backend/data/vector"

    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4.1-mini", alias="OPENAI_MODEL")
    openai_chat_model: str = Field(default="gpt-4.1-mini", alias="OPENAI_CHAT_MODEL")
    openai_embedding_model: str = Field(
        default="text-embedding-3-small",
        alias="OPENAI_EMBEDDING_MODEL",
    )

    llm_mode: str = Field(default="openai", alias="LLM_MODE")
    embedding_mode: str = Field(default="openai", alias="EMBEDDING_MODE")
    # Use VECTOR_STORE=chroma for persistent ANN-backed search at larger scale (see app.vector_store.ChromaVectorStore).
    vector_store: str = Field(default="memory", alias="VECTOR_STORE")

    max_concurrent_analysis: int = Field(default=5, alias="MAX_CONCURRENT_ANALYSIS")
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, alias="MAX_UPLOAD_BYTES")
    allow_demo_seeding: bool = Field(default=True, alias="ALLOW_DEMO_SEEDING")

    def resolve_path(self, value: str) -> Path:
        path = Path(value)
        return path if path.is_absolute() else PROJECT_ROOT / path

    @property
    def upload_path(self) -> Path:
        return self.resolve_path(self.upload_dir)

    @property
    def thumbnail_path(self) -> Path:
        return self.resolve_path(self.thumbnail_dir)

    @property
    def vector_path(self) -> Path:
        return self.resolve_path(self.vector_data_dir)

    @property
    def database_path(self) -> Path | None:
        if not self.database_url.startswith("sqlite:///"):
            return None
        raw_path = self.database_url.removeprefix("sqlite:///")
        return self.resolve_path(raw_path)

    @property
    def resolved_database_url(self) -> str:
        if not self.database_url.startswith("sqlite:///"):
            return self.database_url
        db_path = self.database_path
        if db_path is None:
            return self.database_url
        return f"sqlite:///{db_path.as_posix()}"

    @property
    def openai_enabled(self) -> bool:
        return self.llm_mode == "openai" and bool(self.openai_api_key)

    @property
    def openai_embeddings_enabled(self) -> bool:
        return self.embedding_mode == "openai" and bool(self.openai_api_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.upload_path.mkdir(parents=True, exist_ok=True)
    settings.thumbnail_path.mkdir(parents=True, exist_ok=True)
    settings.vector_path.mkdir(parents=True, exist_ok=True)
    if settings.database_path:
        settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    return settings
