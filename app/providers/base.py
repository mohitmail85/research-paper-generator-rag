"""
Abstract provider interfaces.
Swap implementations (Gemini → OpenAI, etc.) without touching pipeline code.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class GenerationResult:
    text: str
    model: str
    prompt_tokens: int
    output_tokens: int


@dataclass
class EmbeddingResult:
    vector: list[float]
    model: str
    token_count: int


class LLMProvider(ABC):
    """Abstract interface for large language model calls."""

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> GenerationResult:
        """Generate text from a prompt. Returns a GenerationResult."""
        ...

    @abstractmethod
    def model_name(self) -> str:
        """Return the model identifier string."""
        ...


class EmbeddingProvider(ABC):
    """Abstract interface for text embedding calls."""

    @abstractmethod
    async def embed_document(self, text: str) -> EmbeddingResult:
        """Embed a document chunk (retrieval_document task type)."""
        ...

    @abstractmethod
    async def embed_query(self, text: str) -> EmbeddingResult:
        """Embed a search query (retrieval_query task type)."""
        ...

    @abstractmethod
    async def embed_batch(
        self, texts: list[str], task_type: str = "retrieval_document"
    ) -> list[EmbeddingResult]:
        """Embed a batch of texts. More efficient than one-by-one."""
        ...

    @abstractmethod
    def dimension(self) -> int:
        """Return vector dimensionality."""
        ...

    @abstractmethod
    def model_name(self) -> str:
        """Return the model identifier string."""
        ...
