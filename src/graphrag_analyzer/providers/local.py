from __future__ import annotations

import hashlib
import re

import httpx
import numpy as np

from graphrag_analyzer.providers.base import EmbeddingProvider, LLMProvider, ProviderError, with_retry

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


class OllamaEmbeddingProvider(EmbeddingProvider):
    """Local Ollama embedding provider over HTTP (zero heavy ML dependencies)."""

    def __init__(
        self,
        model: str = "nomic-embed-text",
        base_url: str = "http://localhost:11434",
        max_retries: int = 3,
        timeout_sec: float = 180.0,
    ) -> None:
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._max_retries = max_retries
        self._timeout = timeout_sec

    @property
    def model_key(self) -> str:
        return f"ollama:{self._model}"

    def embed(self, texts: list[str]) -> list[np.ndarray]:
        if not texts:
            return []
        url = f"{self._base_url}/api/embed"
        payload = {"model": self._model, "input": texts}

        def _call() -> dict:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
                return resp.json()

        try:
            data = with_retry(_call, f"ollama.embed[{self._model}]", max_retries=self._max_retries)
        except Exception as exc:
            raise ProviderError(
                f"Could not reach Ollama at {self._base_url} for model '{self._model}'. "
                f"Ensure Ollama is running (`ollama pull {self._model}`). Details: {exc}"
            ) from exc

        raw_embeddings = data.get("embeddings")
        if not isinstance(raw_embeddings, list) or len(raw_embeddings) != len(texts):
            raise ProviderError(f"Unexpected Ollama /api/embed response from {url}")
        return [np.asarray(vec, dtype=np.float32) for vec in raw_embeddings]


class OllamaLLMProvider(LLMProvider):
    """Local Ollama LLM generation provider over HTTP."""

    def __init__(
        self,
        model: str = "qwen2.5-coder:7b",
        base_url: str = "http://localhost:11434",
        timeout_sec: float = 120.0,
    ) -> None:
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_sec

    @property
    def model_key(self) -> str:
        return f"ollama:{self._model}"

    def generate(self, prompt: str) -> str:
        url = f"{self._base_url}/api/generate"
        payload = {"model": self._model, "prompt": prompt, "stream": False}
        try:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:
            raise ProviderError(f"Ollama generation failed at {self._base_url}: {exc}") from exc
        return str(data.get("response", "") or "").strip()


class SentenceTransformerEmbeddingProvider(EmbeddingProvider):
    """Optional local HuggingFace embedding provider (requires `pip install -e .[local]`)."""

    def __init__(self, model: str = "BAAI/bge-small-en-v1.5") -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise ProviderError(
                "sentence-transformers is not installed. Install optional local extra: "
                "pip install -e '.[local]'"
            ) from exc
        self._model_name = model
        self._st_model = SentenceTransformer(model)

    @property
    def model_key(self) -> str:
        return f"local-hf:{self._model_name}"

    def embed(self, texts: list[str]) -> list[np.ndarray]:
        if not texts:
            return []
        mat = self._st_model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return [np.asarray(row, dtype=np.float32) for row in mat]


class HashEmbeddingProvider(EmbeddingProvider):
    """Deterministic local token-hashing embedding provider (zero network, ideal for tests/CI)."""

    def __init__(self, dim: int = 128) -> None:
        self._dim = dim

    @property
    def model_key(self) -> str:
        return f"hash:bow-{self._dim}"

    def embed(self, texts: list[str]) -> list[np.ndarray]:
        results: list[np.ndarray] = []
        for text in texts:
            vec = np.zeros(self._dim, dtype=np.float32)
            tokens = _TOKEN_RE.findall(text.lower())
            if not tokens:
                tokens = ["__empty__"]
            for tok in tokens:
                digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
                idx = int.from_bytes(digest[:4], "little") % self._dim
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                vec[idx] += sign
            norm = float(np.linalg.norm(vec))
            if norm > 0.0:
                vec /= norm
            results.append(vec)
        return results
