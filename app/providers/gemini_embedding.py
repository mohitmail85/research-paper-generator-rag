"""
Google Gemini embedding provider.
Supports task-typed embeddings for better retrieval quality.
"""
import asyncio
import logging
import time
from functools import lru_cache

import google.generativeai as genai
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import get_settings
from app.providers.base import EmbeddingProvider, EmbeddingResult

logger = logging.getLogger(__name__)

# Gemini embedding free tier: 60 RPM for text-embedding-004
_EMBED_RATE_LIMIT_SLEEP = 1.1  # seconds between calls


class GeminiEmbeddingProvider(EmbeddingProvider):
    """
    Gemini embedding provider using google-generativeai SDK.

    Task types:
      - "retrieval_document" → embedding documents for indexing
      - "retrieval_query"    → embedding user queries for search
      - "semantic_similarity" → general similarity use cases

    Uses text-embedding-004 (768-dim) by default.
    Supports gemini-embedding-001 via config.
    """

    def __init__(self) -> None:
        settings = get_settings()
        genai.configure(api_key=settings.gemini_api_key)
        self._model_id = settings.gemini_embedding_model
        self._dim = settings.gemini_embedding_dimension
        self._last_call_time: float = 0.0

    def model_name(self) -> str:
        return self._model_id

    def dimension(self) -> int:
        return self._dim

    async def _rate_limit_sleep(self) -> None:
        elapsed = time.monotonic() - self._last_call_time
        if elapsed < _EMBED_RATE_LIMIT_SLEEP:
            await asyncio.sleep(_EMBED_RATE_LIMIT_SLEEP - elapsed)

    @retry(
        retry=retry_if_exception_type((Exception,)),
        wait=wait_exponential(multiplier=2, min=2, max=30),
        stop=stop_after_attempt(4),
        reraise=True,
    )
    async def _embed_single(self, text: str, task_type: str) -> EmbeddingResult:
        await self._rate_limit_sleep()
        loop = asyncio.get_event_loop()

        def _call() -> dict:
            return genai.embed_content(
                model=self._model_id,
                content=text,
                task_type=task_type,
            )

        try:
            response = await loop.run_in_executor(None, _call)
            self._last_call_time = time.monotonic()
            vector = response["embedding"]

            return EmbeddingResult(
                vector=vector,
                model=self._model_id,
                token_count=len(text.split()),  # approx
            )
        except Exception as exc:
            logger.error("gemini_embed_error", extra={"error": str(exc), "task": task_type})
            raise

    async def embed_document(self, text: str) -> EmbeddingResult:
        return await self._embed_single(text, "retrieval_document")

    async def embed_query(self, text: str) -> EmbeddingResult:
        return await self._embed_single(text, "retrieval_query")

    async def embed_batch(
        self, texts: list[str], task_type: str = "retrieval_document"
    ) -> list[EmbeddingResult]:
        """
        Embed a list of texts sequentially (rate-limit safe).
        For production, consider batching with the batch embed_content API.
        """
        results: list[EmbeddingResult] = []
        for i, text in enumerate(texts):
            result = await self._embed_single(text, task_type)
            results.append(result)
            logger.debug(
                "embed_batch_progress",
                extra={"index": i + 1, "total": len(texts)},
            )
        return results


@lru_cache(maxsize=1)
def get_embedding_provider() -> GeminiEmbeddingProvider:
    return GeminiEmbeddingProvider()
