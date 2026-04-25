"""
Abstract vector store interface.
Implementations: QdrantVectorStore (and future Weaviate, Pinecone, etc.)
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ChunkMetadata:
    """Full metadata attached to every stored chunk."""
    project_id: str
    doc_id: str
    source_filename: str
    page_number: int
    chunk_id: str
    chunk_index: int
    text: str
    ingestion_timestamp: str
    section_heading: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class SearchResult:
    chunk_id: str
    score: float
    metadata: ChunkMetadata
    text: str


class VectorStore(ABC):
    """Abstract interface for storing and searching chunk embeddings."""

    @abstractmethod
    async def ensure_collection(self, dimension: int) -> None:
        """Create the collection if it doesn't already exist."""
        ...

    @abstractmethod
    async def upsert_chunks(
        self,
        chunk_ids: list[str],
        vectors: list[list[float]],
        metadatas: list[ChunkMetadata],
    ) -> None:
        """Upsert a batch of chunks with their vectors and metadata."""
        ...

    @abstractmethod
    async def search(
        self,
        query_vector: list[float],
        top_k: int,
        project_id: str | None = None,
        doc_ids: list[str] | None = None,
    ) -> list[SearchResult]:
        """Semantic search over stored chunks."""
        ...

    @abstractmethod
    async def delete_by_doc_id(self, doc_id: str) -> None:
        """Remove all chunks belonging to a document."""
        ...

    @abstractmethod
    async def delete_by_project_id(self, project_id: str) -> None:
        """Remove all chunks belonging to a project."""
        ...

    @abstractmethod
    async def count(self, project_id: str | None = None) -> int:
        """Count stored chunks, optionally filtered by project."""
        ...
