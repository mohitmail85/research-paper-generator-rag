"""
Tests for the retrieval pipeline.
"""
import os

import pytest

os.environ.setdefault("GEMINI_API_KEY", "test_key")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("STORAGE_BASE_PATH", "/tmp/rag_test")

from app.pipelines.retrieval import (
    RetrievalResult,
    _diversify_across_docs,
    run_retrieval_pipeline,
)
from app.vectorstore.base import ChunkMetadata, SearchResult


def make_search_result(chunk_id: str, doc_id: str, score: float = 0.9) -> SearchResult:
    return SearchResult(
        chunk_id=chunk_id,
        score=score,
        metadata=ChunkMetadata(
            project_id="proj-1",
            doc_id=doc_id,
            source_filename=f"{doc_id}.pdf",
            page_number=1,
            chunk_id=chunk_id,
            chunk_index=0,
            text=f"Content from {doc_id}",
            ingestion_timestamp="2024-01-01T00:00:00Z",
        ),
        text=f"Content from {doc_id}",
    )


class TestDiversification:
    def test_limits_per_document(self):
        results = [
            make_search_result(f"chunk-{i}", "doc-A") for i in range(5)
        ] + [
            make_search_result(f"chunk-{i+5}", "doc-B") for i in range(5)
        ]

        diversified = _diversify_across_docs(results, top_k=6, max_per_doc=3)
        assert len(diversified) == 6

        doc_a_count = sum(1 for r in diversified if r.metadata.doc_id == "doc-A")
        doc_b_count = sum(1 for r in diversified if r.metadata.doc_id == "doc-B")
        assert doc_a_count <= 3
        assert doc_b_count <= 3

    def test_returns_at_most_top_k(self):
        results = [make_search_result(f"chunk-{i}", f"doc-{i}") for i in range(20)]
        diversified = _diversify_across_docs(results, top_k=5)
        assert len(diversified) <= 5

    def test_single_doc_not_over_limited(self):
        """If all results come from one doc, still return up to max_per_doc."""
        results = [make_search_result(f"chunk-{i}", "doc-A") for i in range(10)]
        diversified = _diversify_across_docs(results, top_k=10, max_per_doc=4)
        assert len(diversified) == 4


class TestRetrievalPipeline:
    @pytest.mark.asyncio
    async def test_returns_retrieval_result(
        self, mock_embedding_provider, mock_vector_store
    ):
        result = await run_retrieval_pipeline(
            query="research question",
            project_id="proj-1",
            embedding_provider=mock_embedding_provider,
            vector_store=mock_vector_store,
            top_k=5,
        )
        assert isinstance(result, RetrievalResult)
        assert result.query == "research question"
        assert result.project_id == "proj-1"
        assert len(result.chunks) > 0

    @pytest.mark.asyncio
    async def test_query_embedding_called(
        self, mock_embedding_provider, mock_vector_store
    ):
        await run_retrieval_pipeline(
            query="test query",
            project_id="proj-1",
            embedding_provider=mock_embedding_provider,
            vector_store=mock_vector_store,
        )
        mock_embedding_provider.embed_query.assert_called_once_with("test query")

    @pytest.mark.asyncio
    async def test_vector_store_search_called_with_project_filter(
        self, mock_embedding_provider, mock_vector_store
    ):
        await run_retrieval_pipeline(
            query="test query",
            project_id="my-project",
            embedding_provider=mock_embedding_provider,
            vector_store=mock_vector_store,
        )
        call_kwargs = mock_vector_store.search.call_args[1]
        assert call_kwargs.get("project_id") == "my-project"

    @pytest.mark.asyncio
    async def test_empty_results_return_empty_chunks(
        self, mock_embedding_provider, mock_vector_store
    ):
        mock_vector_store.search.return_value = []
        result = await run_retrieval_pipeline(
            query="obscure query",
            project_id="proj-1",
            embedding_provider=mock_embedding_provider,
            vector_store=mock_vector_store,
        )
        assert result.chunks == []
        assert result.total_retrieved == 0
