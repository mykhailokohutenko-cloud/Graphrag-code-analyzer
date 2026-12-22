from __future__ import annotations

import os

from graphrag_analyzer.config import AppConfig
from graphrag_analyzer.providers.base import EmbeddingProvider, LLMProvider, ModelSpec, ProviderError
from graphrag_analyzer.providers.gemini import GeminiEmbeddingProvider, GeminiLLMProvider
from graphrag_analyzer.providers.local import (
    HashEmbeddingProvider,
    OllamaEmbeddingProvider,
    OllamaLLMProvider,
    SentenceTransformerEmbeddingProvider,
)
from graphrag_analyzer.providers.openai_compat import (
    OpenAICompatEmbeddingProvider,
    OpenAICompatLLMProvider,
)
from graphrag_analyzer.security_gate import is_offline_mode

MODEL_CATALOG: tuple[ModelSpec, ...] = (
    ModelSpec(
        provider="gemini",
        model="gemini-embedding-001",
        kind="embedding",
        recommended=True,
        requires_api_key=True,
        description="Recommended cloud default: high-quality multilingual & code embeddings (Gemini BYOK).",
    ),
    ModelSpec(
        provider="gemini",
        model="gemini-embedding-2",
        kind="embedding",
        recommended=False,
        requires_api_key=True,
        description="Gemini Embedding 2 preview model (Gemini BYOK).",
    ),
    ModelSpec(
        provider="openai",
        model="text-embedding-3-small",
        kind="embedding",
        recommended=False,
        requires_api_key=True,
        description="Fast OpenAI / OpenAI-compatible embeddings (BYOK).",
    ),
    ModelSpec(
        provider="openai",
        model="text-embedding-3-large",
        kind="embedding",
        recommended=False,
        requires_api_key=True,
        description="High-precision OpenAI embeddings (BYOK).",
    ),
    ModelSpec(
        provider="mistral",
        model="codestral-embed",
        kind="embedding",
        recommended=False,
        requires_api_key=True,
        description="Code-specialized Mistral Codestral Embed (SWE-bench / CoIR top, MRL + int8).",
    ),
    ModelSpec(
        provider="voyage",
        model="voyage-code-3",
        kind="embedding",
        recommended=False,
        requires_api_key=True,
        description="Anthropic-recommended Voyage AI Code-3 embeddings (300+ languages).",
    ),
    ModelSpec(
        provider="jina",
        model="jina-embeddings-v3",
        kind="embedding",
        recommended=False,
        requires_api_key=True,
        description="Cross-lingual Jina v3 embeddings (strong RU/UK/EN to English code search).",
    ),
    ModelSpec(
        provider="cohere",
        model="embed-v4.0",
        kind="embedding",
        recommended=False,
        requires_api_key=True,
        description="Cohere Embed v4.0 for mixed Code + PDF/Document repositories.",
    ),
    ModelSpec(
        provider="ollama",
        model="qwen3-embedding:0.6b",
        kind="embedding",
        recommended=False,
        requires_api_key=False,
        description="Free local Qwen3-Embedding 0.6B via Ollama (32K context, strong RU/UK/EN + code).",
    ),
    ModelSpec(
        provider="ollama",
        model="nomic-embed-code",
        kind="embedding",
        recommended=False,
        requires_api_key=False,
        description="Free local Nomic code-specialized embedding model via Ollama.",
    ),
    ModelSpec(
        provider="ollama",
        model="nomic-embed-text",
        kind="embedding",
        recommended=False,
        requires_api_key=False,
        description="Local Ollama embedding model over HTTP (no API key, no rate limits).",
    ),
    ModelSpec(
        provider="local-hf",
        model="BAAI/bge-small-en-v1.5",
        kind="embedding",
        recommended=False,
        requires_api_key=False,
        description="Offline HuggingFace SentenceTransformer model (requires optional [local] extra).",
    ),
    ModelSpec(
        provider="hash",
        model="bow-128",
        kind="embedding",
        recommended=False,
        requires_api_key=False,
        description="Deterministic zero-dependency local hash vectors for offline smoke tests and CI.",
    ),
    ModelSpec(
        provider="gemini",
        model="gemini-3.6-flash",
        kind="llm",
        recommended=True,
        requires_api_key=True,
        description="Recommended cloud LLM for code Q&A (Gemini 3.6 Flash).",
    ),
    ModelSpec(
        provider="gemini",
        model="gemini-3.5-flash-lite",
        kind="llm",
        recommended=False,
        requires_api_key=True,
        description="Ultra-fast, low-cost Gemini Flash-Lite for high-volume Q&A.",
    ),
    ModelSpec(
        provider="openai",
        model="gpt-4o-mini",
        kind="llm",
        recommended=False,
        requires_api_key=True,
        description="OpenAI / OpenAI-compatible chat model (BYOK).",
    ),
    ModelSpec(
        provider="ollama",
        model="qwen2.5-coder:7b",
        kind="llm",
        recommended=False,
        requires_api_key=False,
        description="Local Ollama code LLM over HTTP.",
    ),
)

_DEFAULT_EMBEDDING_BY_PROVIDER: dict[str, str] = {
    "gemini": "gemini-embedding-001",
    "openai": "text-embedding-3-small",
    "mistral": "codestral-embed",
    "voyage": "voyage-code-3",
    "jina": "jina-embeddings-v3",
    "cohere": "embed-v4.0",
    "ollama": "qwen3-embedding:0.6b",
    "local-hf": "BAAI/bge-small-en-v1.5",
    "hash": "bow-128",
}

_SPECIALIZED_OPENAI_COMPAT: dict[str, tuple[str, str]] = {
    "mistral": ("MISTRAL_API_KEY", "https://api.mistral.ai/v1"),
    "voyage": ("VOYAGE_API_KEY", "https://api.voyageai.com/v1"),
    "jina": ("JINA_API_KEY", "https://api.jina.ai/v1"),
    "cohere": ("COHERE_API_KEY", "https://api.cohere.com/compatibility/v1"),
}

_DEFAULT_LLM_BY_PROVIDER: dict[str, str] = {
    "gemini": "gemini-3.6-flash",
    "openai": "gpt-4o-mini",
    "ollama": "qwen2.5-coder:7b",
}


def list_models() -> list[ModelSpec]:
    return list(MODEL_CATALOG)


def get_embedding_provider(
    provider: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    config: AppConfig | None = None,
) -> EmbeddingProvider:
    cfg = config or AppConfig.from_env()
    prov_name = (provider or cfg.embedding_provider).strip().lower()
    if is_offline_mode() and prov_name not in ("hash", "local-hf", "ollama"):
        raise ProviderError(
            f"Offline mode (--offline / GRAPHRAG_OFFLINE=1) blocks cloud embedding provider '{prov_name}'."
        )
    model_name = (model or _DEFAULT_EMBEDDING_BY_PROVIDER.get(prov_name) or cfg.embedding_model).strip()

    if prov_name == "gemini":
        key = api_key if api_key is not None else cfg.gemini_api_key
        if not key:
            raise ProviderError(
                "Gemini provider requires GEMINI_API_KEY (or GOOGLE_API_KEY) in environment/.env or --api-key."
            )
        return GeminiEmbeddingProvider(model=model_name, api_key=key)

    if prov_name in ("openai", "openai-compat"):
        key = api_key if api_key is not None else cfg.openai_api_key
        if not key:
            raise ProviderError(
                "OpenAI-compatible provider requires OPENAI_API_KEY in environment/.env or --api-key."
            )
        return OpenAICompatEmbeddingProvider(
            model=model_name,
            api_key=key,
            base_url=base_url or cfg.openai_base_url,
        )

    if prov_name in _SPECIALIZED_OPENAI_COMPAT:
        env_var, default_url = _SPECIALIZED_OPENAI_COMPAT[prov_name]
        key = api_key if api_key is not None else os.getenv(env_var, "").strip()
        if not key:
            raise ProviderError(f"{prov_name} provider requires {env_var} in .env or --api-key.")
        return OpenAICompatEmbeddingProvider(
            model=model_name,
            api_key=key,
            base_url=base_url or default_url,
            provider_tag=prov_name,
        )

    if prov_name == "ollama":
        return OllamaEmbeddingProvider(model=model_name, base_url=base_url or cfg.ollama_base_url)

    if prov_name == "local-hf":
        return SentenceTransformerEmbeddingProvider(model=model_name)

    if prov_name == "hash":
        return HashEmbeddingProvider()

    raise ProviderError(
        f"Unknown embedding provider '{prov_name}'. Supported: gemini, openai, mistral, voyage, jina, cohere, ollama, local-hf, hash."
    )


def get_llm_provider(
    provider: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    config: AppConfig | None = None,
) -> LLMProvider:
    cfg = config or AppConfig.from_env()
    prov_name = (provider or cfg.llm_provider).strip().lower()
    if is_offline_mode() and prov_name != "ollama":
        raise ProviderError(
            f"Offline mode (--offline / GRAPHRAG_OFFLINE=1) blocks cloud LLM provider '{prov_name}'."
        )
    model_name = (model or _DEFAULT_LLM_BY_PROVIDER.get(prov_name) or cfg.llm_model).strip()

    if prov_name == "gemini":
        key = api_key if api_key is not None else cfg.gemini_api_key
        if not key:
            raise ProviderError(
                "Gemini LLM requires GEMINI_API_KEY (or GOOGLE_API_KEY) in environment/.env or --api-key."
            )
        return GeminiLLMProvider(model=model_name, api_key=key)

    if prov_name in ("openai", "openai-compat"):
        key = api_key if api_key is not None else cfg.openai_api_key
        if not key:
            raise ProviderError("OpenAI-compatible LLM requires OPENAI_API_KEY.")
        return OpenAICompatLLMProvider(
            model=model_name,
            api_key=key,
            base_url=base_url or cfg.openai_base_url,
        )

    if prov_name == "ollama":
        return OllamaLLMProvider(model=model_name, base_url=base_url or cfg.ollama_base_url)

    raise ProviderError(f"Unknown LLM provider '{prov_name}'. Supported: gemini, openai, ollama.")
