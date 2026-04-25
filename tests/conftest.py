"""
Shared pytest fixtures.
Uses in-memory SQLite and in-memory Qdrant for isolation.
Mocks Gemini API calls so tests don't require real API keys.
"""
import os
import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, MagicMock, patch

# Provide dummy API key before any app module is imported
os.environ.setdefault("GEMINI_API_KEY", "test_key_for_testing")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("STORAGE_BASE_PATH", "/tmp/rag_test")

from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.session import get_db
from main import app


@pytest_asyncio.fixture(scope="function")
async def db_engine():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture(scope="function")
async def db_session(db_engine):
    session_factory = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture(scope="function")
async def client(db_session):
    """FastAPI test client with overridden DB dependency."""
    async def override_db():
        yield db_session

    app.dependency_overrides[get_db] = override_db
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.fixture
def mock_llm():
    """Mock LLM provider that returns canned responses."""
    from app.providers.base import GenerationResult
    mock = MagicMock()
    mock.generate = AsyncMock(return_value=GenerationResult(
        text='["Introduction", "Methods", "Results", "Discussion"]',
        model="test-model",
        prompt_tokens=100,
        output_tokens=50,
    ))
    mock.model_name.return_value = "test-llm"
    return mock


@pytest.fixture
def mock_embedding_provider():
    """Mock embedding provider that returns zero vectors."""
    from app.providers.base import EmbeddingResult
    mock = MagicMock()
    fake_vector = [0.1] * 768
    mock.embed_document = AsyncMock(return_value=EmbeddingResult(
        vector=fake_vector, model="test-embed", token_count=10
    ))
    mock.embed_query = AsyncMock(return_value=EmbeddingResult(
        vector=fake_vector, model="test-embed", token_count=5
    ))
    mock.embed_batch = AsyncMock(return_value=[
        EmbeddingResult(vector=fake_vector, model="test-embed", token_count=10)
    ])
    mock.dimension.return_value = 768
    mock.model_name.return_value = "test-embed"
    return mock


@pytest.fixture
def mock_vector_store():
    """Mock vector store."""
    from app.vectorstore.base import SearchResult, ChunkMetadata
    mock = MagicMock()
    mock.ensure_collection = AsyncMock()
    mock.upsert_chunks = AsyncMock()
    mock.search = AsyncMock(return_value=[
        SearchResult(
            chunk_id="chunk-1",
            score=0.92,
            metadata=ChunkMetadata(
                project_id="proj-1",
                doc_id="doc-1",
                source_filename="test.pdf",
                page_number=1,
                chunk_id="chunk-1",
                chunk_index=0,
                text="This is test evidence text about the research topic.",
                ingestion_timestamp="2024-01-01T00:00:00Z",
                section_heading="Introduction",
            ),
            text="This is test evidence text about the research topic.",
        )
    ])
    mock.delete_by_doc_id = AsyncMock()
    mock.count = AsyncMock(return_value=5)
    return mock
