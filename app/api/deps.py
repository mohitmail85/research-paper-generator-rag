"""
FastAPI dependency injection.
Provides: DB session, LLM, Embedding, VectorStore providers.
"""
from collections.abc import AsyncGenerator

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.providers.base import EmbeddingProvider, LLMProvider
from app.providers.gemini_embedding import get_embedding_provider
from app.providers.gemini_llm import get_llm_provider
from app.vectorstore.base import VectorStore
from app.vectorstore.qdrant_store import get_vector_store


async def db_session() -> AsyncGenerator[AsyncSession, None]:
    async for session in get_db():
        yield session


def llm_provider() -> LLMProvider:
    return get_llm_provider()


def embedding_provider() -> EmbeddingProvider:
    return get_embedding_provider()


def vector_store() -> VectorStore:
    return get_vector_store()
