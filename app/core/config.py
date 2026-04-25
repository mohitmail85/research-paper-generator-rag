"""
Application configuration via environment variables.
All settings are validated by Pydantic at startup.
"""
from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---- Gemini API ----
    gemini_api_key: str = Field(..., description="Google Gemini API key")
    gemini_llm_model: str = Field("gemini-2.5-flash", description="Gemini LLM model ID")
    gemini_embedding_model: str = Field(
        "models/text-embedding-004", description="Gemini embedding model ID"
    )
    gemini_embedding_dimension: int = Field(768, description="Embedding vector dimension")

    # ---- Qdrant ----
    qdrant_host: str = Field("localhost", description="Qdrant host")
    qdrant_port: int = Field(6333, description="Qdrant port")
    qdrant_url: Optional[str] = Field(None, description="Qdrant Cloud URL (overrides host/port)")
    qdrant_api_key: Optional[str] = Field(None, description="Qdrant Cloud API key")
    qdrant_collection_name: str = Field("research_chunks", description="Qdrant collection name")

    # ---- Database ----
    database_url: str = Field(
        "sqlite+aiosqlite:///./data/app.db",
        description="SQLAlchemy async database URL",
    )

    # ---- Storage ----
    storage_base_path: Path = Field(Path("./data"), description="Root data storage directory")

    # ---- App ----
    app_env: str = Field("development", description="Application environment")
    app_host: str = Field("0.0.0.0")
    app_port: int = Field(8000)
    log_level: str = Field("INFO")

    # ---- Chunking ----
    chunk_size: int = Field(1000, description="Target characters per chunk")
    chunk_overlap: int = Field(200, description="Overlap characters between chunks")
    max_chunks_per_doc: int = Field(2000, description="Hard cap on chunks per document")

    # ---- Retrieval ----
    default_top_k: int = Field(10, description="Default number of retrieved chunks")
    diversity_enabled: bool = Field(True, description="Enable cross-document diversity in retrieval")

    # ---- Generation ----
    max_sections: int = Field(8, description="Max sections in generated report")
    max_tokens_per_section: int = Field(2000, description="Max tokens per section")
    generation_temperature: float = Field(0.2, description="LLM temperature for generation")

    @field_validator("storage_base_path", mode="before")
    @classmethod
    def resolve_storage_path(cls, v: str) -> Path:
        return Path(v)

    @property
    def uploads_path(self) -> Path:
        return self.storage_base_path / "uploads"

    @property
    def reports_path(self) -> Path:
        return self.storage_base_path / "reports"

    @property
    def parsed_path(self) -> Path:
        return self.storage_base_path / "parsed"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
