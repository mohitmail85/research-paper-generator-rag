"""
Qdrant vector store implementation.

Dev mode: qdrant_url is empty → uses QdrantClient(":memory:")
Prod mode: qdrant_url is set → connects to Qdrant Cloud or self-hosted.
"""
import asyncio
import logging
from functools import lru_cache

from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import UnexpectedResponse

from app.core.config import get_settings
from app.vectorstore.base import ChunkMetadata, SearchResult, VectorStore

logger = logging.getLogger(__name__)

_COLLECTION = None  # will be set from settings


def _metadata_to_payload(meta: ChunkMetadata) -> dict:
    return {
        "project_id": meta.project_id,
        "doc_id": meta.doc_id,
        "source_filename": meta.source_filename,
        "page_number": meta.page_number,
        "chunk_id": meta.chunk_id,
        "chunk_index": meta.chunk_index,
        "text": meta.text,
        "ingestion_timestamp": meta.ingestion_timestamp,
        "section_heading": meta.section_heading,
        **meta.extra,
    }


def _payload_to_metadata(payload: dict) -> ChunkMetadata:
    return ChunkMetadata(
        project_id=payload.get("project_id", ""),
        doc_id=payload.get("doc_id", ""),
        source_filename=payload.get("source_filename", ""),
        page_number=payload.get("page_number", 0),
        chunk_id=payload.get("chunk_id", ""),
        chunk_index=payload.get("chunk_index", 0),
        text=payload.get("text", ""),
        ingestion_timestamp=payload.get("ingestion_timestamp", ""),
        section_heading=payload.get("section_heading"),
    )


class QdrantVectorStore(VectorStore):
    """
    Qdrant-backed vector store.
    Uses cosine distance (works well with Gemini embeddings).
    """

    def __init__(self) -> None:
        settings = get_settings()
        self._collection_name = settings.qdrant_collection_name

        if settings.qdrant_url:
            # Cloud / remote Qdrant
            self._client = QdrantClient(
                url=settings.qdrant_url,
                api_key=settings.qdrant_api_key,
            )
            logger.info("qdrant_connected", extra={"url": settings.qdrant_url})
        else:
            # Local Qdrant — in-memory for dev, or use host/port
            try:
                self._client = QdrantClient(
                    host=settings.qdrant_host,
                    port=settings.qdrant_port,
                )
                logger.info(
                    "qdrant_connected",
                    extra={"host": settings.qdrant_host, "port": settings.qdrant_port},
                )
            except Exception:
                # Fall back to in-memory if Qdrant is not running
                logger.warning("qdrant_fallback_to_memory")
                self._client = QdrantClient(":memory:")

    def _run_sync(self, coro_func, *args, **kwargs):
        """Run a synchronous Qdrant SDK call in thread pool."""
        loop = asyncio.get_event_loop()
        return loop.run_in_executor(None, lambda: coro_func(*args, **kwargs))

    async def ensure_collection(self, dimension: int) -> None:
        """Create collection if it doesn't exist."""
        try:
            existing = await self._run_sync(
                self._client.get_collection, self._collection_name
            )
            logger.debug(
                "qdrant_collection_exists",
                extra={"collection": self._collection_name, "vectors": existing.vectors_count},
            )
        except (UnexpectedResponse, Exception):
            await self._run_sync(
                self._client.create_collection,
                self._collection_name,
                vectors_config=models.VectorParams(
                    size=dimension,
                    distance=models.Distance.COSINE,
                ),
            )
            # Create payload indexes for filtering
            for field_name in ("project_id", "doc_id", "section_heading"):
                await self._run_sync(
                    self._client.create_payload_index,
                    self._collection_name,
                    field_name=field_name,
                    field_schema=models.PayloadSchemaType.KEYWORD,
                )
            logger.info(
                "qdrant_collection_created",
                extra={"collection": self._collection_name, "dimension": dimension},
            )

    async def upsert_chunks(
        self,
        chunk_ids: list[str],
        vectors: list[list[float]],
        metadatas: list[ChunkMetadata],
    ) -> None:
        points = [
            models.PointStruct(
                id=_deterministic_int_id(chunk_id),
                vector=vector,
                payload={**_metadata_to_payload(meta), "chunk_id": chunk_id},
            )
            for chunk_id, vector, meta in zip(chunk_ids, vectors, metadatas)
        ]
        await self._run_sync(
            self._client.upsert,
            collection_name=self._collection_name,
            points=points,
            wait=True,
        )
        logger.info(
            "qdrant_upsert",
            extra={"collection": self._collection_name, "count": len(points)},
        )

    async def search(
        self,
        query_vector: list[float],
        top_k: int,
        project_id: str | None = None,
        doc_ids: list[str] | None = None,
    ) -> list[SearchResult]:
        must_filters = []
        if project_id:
            must_filters.append(
                models.FieldCondition(
                    key="project_id",
                    match=models.MatchValue(value=project_id),
                )
            )
        if doc_ids:
            must_filters.append(
                models.FieldCondition(
                    key="doc_id",
                    match=models.MatchAny(any=doc_ids),
                )
            )

        query_filter = models.Filter(must=must_filters) if must_filters else None

        hits = await self._run_sync(
            self._client.search,
            collection_name=self._collection_name,
            query_vector=query_vector,
            query_filter=query_filter,
            limit=top_k,
            with_payload=True,
        )

        results = []
        for hit in hits:
            payload = hit.payload or {}
            results.append(
                SearchResult(
                    chunk_id=payload.get("chunk_id", str(hit.id)),
                    score=hit.score,
                    metadata=_payload_to_metadata(payload),
                    text=payload.get("text", ""),
                )
            )
        return results

    async def delete_by_doc_id(self, doc_id: str) -> None:
        await self._run_sync(
            self._client.delete,
            collection_name=self._collection_name,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="doc_id",
                            match=models.MatchValue(value=doc_id),
                        )
                    ]
                )
            ),
        )

    async def delete_by_project_id(self, project_id: str) -> None:
        await self._run_sync(
            self._client.delete,
            collection_name=self._collection_name,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="project_id",
                            match=models.MatchValue(value=project_id),
                        )
                    ]
                )
            ),
        )

    async def count(self, project_id: str | None = None) -> int:
        if project_id:
            result = await self._run_sync(
                self._client.count,
                collection_name=self._collection_name,
                count_filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="project_id",
                            match=models.MatchValue(value=project_id),
                        )
                    ]
                ),
            )
        else:
            result = await self._run_sync(
                self._client.count,
                collection_name=self._collection_name,
            )
        return result.count


def _deterministic_int_id(chunk_id: str) -> int:
    """
    Qdrant point IDs must be unsigned 64-bit integers or UUIDs.
    We hash the chunk_id string to get a stable integer.
    """
    import hashlib
    h = hashlib.sha256(chunk_id.encode()).digest()
    # Take first 8 bytes → uint64
    return int.from_bytes(h[:8], "big") % (2**63)


@lru_cache(maxsize=1)
def get_vector_store() -> QdrantVectorStore:
    return QdrantVectorStore()
