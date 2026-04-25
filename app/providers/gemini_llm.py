"""
Google Gemini LLM provider.
Handles rate limiting, retries, and prompt formatting.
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
from app.providers.base import GenerationResult, LLMProvider

logger = logging.getLogger(__name__)

# Gemini free tier: ~15 RPM for Flash, ~2 RPM for Pro
_RATE_LIMIT_SLEEP = 4.0  # seconds between calls (conservative for free tier)


class GeminiLLMProvider(LLMProvider):
    """
    Gemini LLM provider using google-generativeai SDK.

    Free tier considerations:
    - gemini-2.5-flash: 15 RPM, 1M TPM
    - Adds sleep between calls to stay within rate limits
    - Retries with exponential backoff on 429/503
    """

    def __init__(self) -> None:
        settings = get_settings()
        genai.configure(api_key=settings.gemini_api_key)
        self._model_id = settings.gemini_llm_model
        self._temperature = settings.generation_temperature
        self._last_call_time: float = 0.0

    def model_name(self) -> str:
        return self._model_id

    async def _rate_limit_sleep(self) -> None:
        """Enforce minimum gap between API calls (free tier safety)."""
        elapsed = time.monotonic() - self._last_call_time
        if elapsed < _RATE_LIMIT_SLEEP:
            await asyncio.sleep(_RATE_LIMIT_SLEEP - elapsed)

    @retry(
        retry=retry_if_exception_type((Exception,)),
        wait=wait_exponential(multiplier=2, min=4, max=60),
        stop=stop_after_attempt(4),
        reraise=True,
    )
    async def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> GenerationResult:
        await self._rate_limit_sleep()

        generation_config = genai.GenerationConfig(
            temperature=temperature,
            max_output_tokens=max_tokens,
        )

        model = genai.GenerativeModel(
            model_name=self._model_id,
            system_instruction=system_prompt,
            generation_config=generation_config,
        )

        try:
            loop = asyncio.get_event_loop()
            # SDK is synchronous — run in thread pool to stay non-blocking
            response = await loop.run_in_executor(
                None, lambda: model.generate_content(prompt)
            )
            self._last_call_time = time.monotonic()

            text = response.text
            usage = response.usage_metadata

            logger.info(
                "gemini_llm_call",
                extra={
                    "model": self._model_id,
                    "prompt_tokens": getattr(usage, "prompt_token_count", 0),
                    "output_tokens": getattr(usage, "candidates_token_count", 0),
                },
            )

            return GenerationResult(
                text=text,
                model=self._model_id,
                prompt_tokens=getattr(usage, "prompt_token_count", 0),
                output_tokens=getattr(usage, "candidates_token_count", 0),
            )
        except Exception as exc:
            logger.error("gemini_llm_error", extra={"error": str(exc)})
            raise


@lru_cache(maxsize=1)
def get_llm_provider() -> GeminiLLMProvider:
    return GeminiLLMProvider()
