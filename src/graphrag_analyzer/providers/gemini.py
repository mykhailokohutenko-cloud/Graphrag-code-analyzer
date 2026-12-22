from __future__ import annotations

import threading
import time

import numpy as np

from graphrag_analyzer.providers.base import EmbeddingProvider, LLMProvider, ProviderError, with_retry

_GEMINI_LLM_FALLBACKS: tuple[str, ...] = (
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
)
_DISALLOW_AUTO_KEYWORDS: tuple[str, ...] = (
    "image",
    "omni",
    "tts",
    "audio",
    "live",
    "preview",
    "2.0",
    "2.5",
    "thinking",
    "exp",
)
_CACHE_TTL_SEC = 3600.0
_CACHE_LOCK = threading.Lock()
_ACTIVE_LLM_CACHE: dict[str, tuple[str, float]] = {}


def _is_failover_error(exc: Exception) -> bool:
    low = str(exc).lower()
    return any(
        tok in low
        for tok in (
            "404",
            "not_found",
            "not found",
            "no longer available",
            "503",
            "unavailable",
            "high demand",
            "429",
            "resource_exhausted",
            "overloaded",
        )
    )


def get_cached_gemini_model(requested_model: str) -> str | None:
    now = time.monotonic()
    with _CACHE_LOCK:
        entry = _ACTIVE_LLM_CACHE.get(requested_model)
        if entry and entry[1] > now:
            return entry[0]
        if entry:
            del _ACTIVE_LLM_CACHE[requested_model]
    return None


def clear_gemini_model_cache() -> None:
    with _CACHE_LOCK:
        _ACTIVE_LLM_CACHE.clear()


class GeminiEmbeddingProvider(EmbeddingProvider):
    """Google Gemini embedding provider using google-genai SDK."""

    def __init__(
        self,
        model: str,
        api_key: str,
        max_retries: int = 4,
        sleep_between_requests_sec: float = 0.0,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ProviderError("Missing GEMINI_API_KEY (or GOOGLE_API_KEY) for Gemini provider.")
        try:
            from google import genai
        except ImportError as exc:
            raise ProviderError("google-genai package is not installed.") from exc

        self._model = model
        self._client = genai.Client(api_key=api_key.strip())
        self._max_retries = max_retries
        self._sleep_sec = sleep_between_requests_sec

    @property
    def model_key(self) -> str:
        return f"gemini:{self._model}"

    def embed(self, texts: list[str]) -> list[np.ndarray]:
        if not texts:
            return []
        vectors: list[np.ndarray] = []
        for idx, text in enumerate(texts):
            resp = with_retry(
                func=lambda t=text: self._client.models.embed_content(model=self._model, contents=t),
                operation_name=f"gemini.embed_content[{self._model}]",
                max_retries=self._max_retries,
            )
            values = resp.embeddings[0].values
            vectors.append(np.asarray(values, dtype=np.float32))
            if self._sleep_sec > 0 and idx + 1 < len(texts):
                time.sleep(self._sleep_sec)
        return vectors


class GeminiLLMProvider(LLMProvider):
    """Google Gemini LLM provider with automatic failover chain & live model discovery."""

    def __init__(self, model: str, api_key: str, max_retries: int = 4) -> None:
        if not api_key or not api_key.strip():
            raise ProviderError("Missing GEMINI_API_KEY (or GOOGLE_API_KEY) for Gemini LLM.")
        try:
            from google import genai
        except ImportError as exc:
            raise ProviderError("google-genai package is not installed.") from exc

        self._model = model
        self._active_model = get_cached_gemini_model(model) or model
        self._client = genai.Client(api_key=api_key.strip())
        self._max_retries = max_retries

    @property
    def model_key(self) -> str:
        return f"gemini:{self._active_model}"

    @property
    def requested_model(self) -> str:
        return self._model

    @property
    def active_model(self) -> str:
        return self._active_model

    def _discover_flash_models(self) -> list[str]:
        try:
            models = list(self._client.models.list())
        except Exception:
            return []
        candidates: list[str] = []
        for m in models:
            raw_name = str(getattr(m, "name", "") or "")
            short = raw_name.removeprefix("models/").strip()
            low = short.lower()
            actions = getattr(m, "supported_actions", None) or []
            if "generateContent" not in actions:
                continue
            if "flash" not in low or any(bad in low for bad in _DISALLOW_AUTO_KEYWORDS):
                continue
            candidates.append(short)
        candidates.sort(reverse=True)
        return candidates[:4]

    def count_tokens(self, text: str) -> int | None:
        target = self._active_model
        resp = with_retry(
            func=lambda: self._client.models.count_tokens(model=target, contents=text),
            operation_name=f"gemini.count_tokens[{target}]",
            max_retries=self._max_retries,
        )
        total = getattr(resp, "total_tokens", None)
        return int(total) if total is not None else super().count_tokens(text)

    def _call_generate(self, model_name: str, prompt: str) -> str:
        resp = with_retry(
            func=lambda: self._client.models.generate_content(model=model_name, contents=prompt),
            operation_name=f"gemini.generate_content[{model_name}]",
            max_retries=min(2, self._max_retries),
        )
        return str(getattr(resp, "text", "") or "").strip()

    def generate(self, prompt: str) -> str:
        ordered: list[str] = []
        for m in (self._active_model, self._model, *_GEMINI_LLM_FALLBACKS):
            if m and m not in ordered:
                ordered.append(m)

        last_exc: Exception | None = None
        tried: set[str] = set()
        for cand in ordered:
            tried.add(cand)
            try:
                out = self._call_generate(cand, prompt)
                self._active_model = cand
                with _CACHE_LOCK:
                    _ACTIVE_LLM_CACHE[self._model] = (cand, time.monotonic() + _CACHE_TTL_SEC)
                return out
            except Exception as exc:
                last_exc = exc
                if not _is_failover_error(exc):
                    raise

        # All static candidates failed with failover errors -> dynamically discover live Flash models
        for cand in self._discover_flash_models():
            if cand in tried:
                continue
            tried.add(cand)
            try:
                out = self._call_generate(cand, prompt)
                self._active_model = cand
                with _CACHE_LOCK:
                    _ACTIVE_LLM_CACHE[self._model] = (cand, time.monotonic() + _CACHE_TTL_SEC)
                return out
            except Exception as exc:
                last_exc = exc
                if not _is_failover_error(exc):
                    raise

        assert last_exc is not None
        raise last_exc
