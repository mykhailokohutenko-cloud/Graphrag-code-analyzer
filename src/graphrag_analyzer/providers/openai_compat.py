from __future__ import annotations

import httpx
import numpy as np

from graphrag_analyzer.providers.base import EmbeddingProvider, LLMProvider, ProviderError, with_retry


class OpenAICompatEmbeddingProvider(EmbeddingProvider):
    """OpenAI / OpenRouter / vLLM / any OpenAI-compatible /embeddings endpoint (BYOK)."""

    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        max_retries: int = 4,
        timeout_sec: float = 60.0,
        provider_tag: str = "openai",
        output_dim: int | None = None,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ProviderError(f"Missing API key for {provider_tag} provider.")
        self._model = model
        self._api_key = api_key.strip()
        self._base_url = base_url.rstrip("/")
        self._max_retries = max_retries
        self._timeout = timeout_sec
        self._provider_tag = provider_tag
        self._output_dim = output_dim

    @property
    def model_key(self) -> str:
        suffix = f":{self._output_dim}d" if self._output_dim else ""
        return f"{self._provider_tag}:{self._model}{suffix}"

    def embed(self, texts: list[str]) -> list[np.ndarray]:
        if not texts:
            return []
        url = f"{self._base_url}/embeddings"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {"model": self._model, "input": texts}

        def _call() -> dict:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
                return resp.json()

        try:
            data = with_retry(_call, f"openai.embeddings[{self._model}]", max_retries=self._max_retries)
        except Exception as exc:
            raise ProviderError(f"OpenAI-compatible embedding request failed: {exc}") from exc

        items = sorted(data.get("data", []), key=lambda x: int(x.get("index", 0)))
        if len(items) != len(texts):
            raise ProviderError(
                f"Expected {len(texts)} embeddings from {url}, got {len(items)}"
            )
        vectors = [np.asarray(item["embedding"], dtype=np.float32) for item in items]
        if self._output_dim and self._output_dim > 0:
            truncated: list[np.ndarray] = []
            for v in vectors:
                sub = v[: self._output_dim]
                n = float(np.linalg.norm(sub))
                truncated.append((sub / n).astype(np.float32) if n > 0 else sub.astype(np.float32))
            return truncated
        return vectors


class OpenAICompatLLMProvider(LLMProvider):
    """OpenAI-compatible /chat/completions provider (BYOK)."""

    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        max_retries: int = 4,
        timeout_sec: float = 90.0,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ProviderError("Missing OPENAI_API_KEY for OpenAI-compatible LLM.")
        self._model = model
        self._api_key = api_key.strip()
        self._base_url = base_url.rstrip("/")
        self._max_retries = max_retries
        self._timeout = timeout_sec

    @property
    def model_key(self) -> str:
        return f"openai:{self._model}"

    def generate(self, prompt: str) -> str:
        url = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self._model,
            "messages": [{"role": "user", "content": prompt}],
        }

        def _call() -> dict:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
                return resp.json()

        try:
            data = with_retry(_call, f"openai.chat[{self._model}]", max_retries=self._max_retries)
        except Exception as exc:
            raise ProviderError(f"OpenAI-compatible chat request failed: {exc}") from exc

        choices = data.get("choices", [])
        if not choices:
            return ""
        return str(choices[0].get("message", {}).get("content", "") or "").strip()
