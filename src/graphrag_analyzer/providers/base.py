from __future__ import annotations

import logging
import random
import re
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, TypeVar

import numpy as np

logger = logging.getLogger(__name__)
T = TypeVar("T")

RETRYABLE_MARKERS = (
    "503",
    "unavailable",
    "429",
    "resource_exhausted",
    "too many requests",
    "timeout",
    "timed out",
    "connection",
    "deadline exceeded",
)


class ProviderError(RuntimeError):
    """Actionable error raised when a provider is misconfigured or unreachable."""


@dataclass(frozen=True)
class ModelSpec:
    """Catalog entry describing a supported embedding or LLM model."""

    provider: str
    model: str
    kind: Literal["embedding", "llm"]
    recommended: bool = False
    requires_api_key: bool = True
    description: str = ""


def is_retryable_error(exc: BaseException) -> bool:
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in RETRYABLE_MARKERS)


def _extract_retry_after_sec(exc: BaseException) -> float | None:
    """Parse provider-suggested retry delay (e.g. 'retry in 52.8s' or 'retryDelay: 52s')."""
    text = str(exc)
    for pattern in (
        r"retry\s+in\s+(\d+(?:\.\d+)?)s",
        r"retryDelay['\":\s]+(\d+(?:\.\d+)?)s",
    ):
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            try:
                return float(match.group(1))
            except ValueError:
                return None
    return None


def with_retry(
    func: Callable[[], T],
    operation_name: str,
    max_retries: int = 4,
    base_backoff_sec: float = 2.0,
    max_backoff_sec: float = 25.0,
) -> T:
    """Execute a provider call with exponential backoff and jitter on transient errors."""
    last_exc: BaseException | None = None
    for attempt in range(1, max(1, max_retries) + 1):
        try:
            return func()
        except Exception as exc:
            last_exc = exc
            retryable = is_retryable_error(exc)
            if not retryable or attempt >= max_retries:
                raise
            hinted = _extract_retry_after_sec(exc)
            if hinted is not None:
                delay = min(65.0, max(1.0, hinted + 0.5))
            else:
                delay = min(max_backoff_sec, base_backoff_sec * (2 ** (attempt - 1))) + random.uniform(0.1, 0.6)
            logger.warning(
                "Transient error in %s (attempt %d/%d), retrying in %.1fs: %s",
                operation_name,
                attempt,
                max_retries,
                delay,
                exc,
            )
            time.sleep(delay)
    raise ProviderError(f"{operation_name} failed: {last_exc}")


class EmbeddingProvider(ABC):
    """Abstract interface for embedding models (cloud BYOK or local)."""

    @property
    @abstractmethod
    def model_key(self) -> str:
        """Unique identifier '<provider>:<model>' used to isolate index vectors."""

    @abstractmethod
    def embed(self, texts: list[str]) -> list[np.ndarray]:
        """Return one float32 embedding vector per input text."""


class LLMProvider(ABC):
    """Abstract interface for LLM answer generation and token counting."""

    @property
    @abstractmethod
    def model_key(self) -> str:
        """Unique identifier '<provider>:<model>'."""

    @abstractmethod
    def generate(self, prompt: str) -> str:
        """Generate a text answer for the given prompt."""

    def count_tokens(self, text: str) -> int | None:
        """Return exact token count if supported, else heuristic char/4 estimate."""
        return max(1, len(text) // 4) if text else 0
