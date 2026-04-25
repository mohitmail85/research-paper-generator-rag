"""
Retrieval Pipeline.

Given a text query:
  1. Embed query using Gemini embedding (retrieval_query task type)
  2. Search Qdrant for top-k semantically similar chunks
  3. Optionally diversify results across documents
  4. Return structured retrieval results
"""
import logging
from dataclasses import dataclass, field

from app.core.config import get_settings
from app.providers.base import EmbeddingProvider
from app.vectorstore.base import SearchResult, VectorStore

logger = logging.getLogger(__name__)


@dataclass
class RetrievedChunk:
    chunk_id: str
    doc_id: str
    source_filename: str
    page_number: int
    section_heading: str | None
    text: str
    score: float


@dataclass
class RetrievalResult:
    query: str
    project_id: str
    chunks: list[RetrievedChunk]
    total_retrieved: int
    model_used: str


def _diversify_across_docs(
    results: list[SearchResult],
    top_k: int,
    max_per_doc: int = 3,
) -> list[SearchResult]:
    """
    Simple diversity strategy: limit chunks per source document.
    Preserves score ranking within the constraint.
    """
    per_doc_counts: dict[str, int] = {}
    diversified: list[SearchResult] = []

    for result in results:
        doc_id = result.metadata.doc_id
        count = per_doc_counts.get(doc_id, 0)
        if count < max_per_doc:
            diversified.append(result)
            per_doc_counts[doc_id] = count + 1
        if len(diversified) >= top_k:
            break

    return diversified


async def run_retrieval_pipeline(
    query: str,
    project_id: str,
    embedding_provider: EmbeddingProvider,
    vector_store: VectorStore,
    top_k: int | None = None,
    doc_ids: list[str] | None = None,
    diversify: bool | None = None,
) -> RetrievalResult:
    """
    Retrieve relevant chunks for a query within a project.
    """
    settings = get_settings()
    k = top_k or settings.default_top_k
    should_diversify = diversify if diversify is not None else settings.diversity_enabled

    # Fetch more than needed if we'll diversify
    fetch_k = k * 3 if should_diversify else k

    # Embed query
    embed_result = await embedding_provider.embed_query(query)
    logger.info(
        "retrieval_query_embedded",
        extra={"project_id": project_id, "top_k": k, "fetch_k": fetch_k},
    )

    # Search vector store
    raw_results = await vector_store.search(
        query_vector=embed_result.vector,
        top_k=fetch_k,
        project_id=project_id,
        doc_ids=doc_ids,
    )

    logger.info(
        "retrieval_raw_results",
        extra={"project_id": project_id, "count": len(raw_results)},
    )

    # Optionally diversify
    if should_diversify and len(raw_results) > k:
        filtered = _diversify_across_docs(raw_results, top_k=k)
    else:
        filtered = raw_results[:k]

    chunks = [
        RetrievedChunk(
            chunk_id=r.chunk_id,
            doc_id=r.metadata.doc_id,
            source_filename=r.metadata.source_filename,
            page_number=r.metadata.page_number,
            section_heading=r.metadata.section_heading,
            text=r.text,
            score=r.score,
        )
        for r in filtered
    ]

    logger.info(
        "retrieval_complete",
        extra={
            "project_id": project_id,
            "returned": len(chunks),
            "diversified": should_diversify,
        },
    )

    return RetrievalResult(
        query=query,
        project_id=project_id,
        chunks=chunks,
        total_retrieved=len(raw_results),
        model_used=embedding_provider.model_name(),
    )
