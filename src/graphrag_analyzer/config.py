from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_EMBEDDING_PROVIDER = "gemini"
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
DEFAULT_LLM_PROVIDER = "gemini"
DEFAULT_LLM_MODEL = "gemini-3.6-flash"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
DEFAULT_INDEX_RELATIVE_PATH = Path(".graphrag") / "index.db"


def _mask(secret: str | None) -> str:
    if not secret:
        return "None"
    return "***"


@dataclass
class AppConfig:
    """Application configuration with BYOK cloud keys and local provider endpoints."""

    embedding_provider: str = DEFAULT_EMBEDDING_PROVIDER
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    llm_provider: str = DEFAULT_LLM_PROVIDER
    llm_model: str = DEFAULT_LLM_MODEL
    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    openai_base_url: str = DEFAULT_OPENAI_BASE_URL
    ollama_base_url: str = DEFAULT_OLLAMA_BASE_URL

    def __repr__(self) -> str:
        return (
            "AppConfig("
            f"embedding_provider={self.embedding_provider!r}, "
            f"embedding_model={self.embedding_model!r}, "
            f"llm_provider={self.llm_provider!r}, "
            f"llm_model={self.llm_model!r}, "
            f"gemini_api_key={_mask(self.gemini_api_key)}, "
            f"openai_api_key={_mask(self.openai_api_key)}, "
            f"openai_base_url={self.openai_base_url!r}, "
            f"ollama_base_url={self.ollama_base_url!r})"
        )

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> AppConfig:
        """Load configuration from environment variables and optional .env file."""
        if env_file is not None:
            load_dotenv(dotenv_path=env_file, override=False)
        else:
            load_dotenv(override=False)

        gemini_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip() or None
        openai_key = (os.getenv("OPENAI_API_KEY") or "").strip() or None

        return cls(
            embedding_provider=(os.getenv("GRAPHRAG_EMBEDDING_PROVIDER") or DEFAULT_EMBEDDING_PROVIDER).strip(),
            embedding_model=(os.getenv("GRAPHRAG_EMBEDDING_MODEL") or DEFAULT_EMBEDDING_MODEL).strip(),
            llm_provider=(os.getenv("GRAPHRAG_LLM_PROVIDER") or DEFAULT_LLM_PROVIDER).strip(),
            llm_model=(os.getenv("GRAPHRAG_LLM_MODEL") or DEFAULT_LLM_MODEL).strip(),
            gemini_api_key=gemini_key,
            openai_api_key=openai_key,
            openai_base_url=(os.getenv("OPENAI_BASE_URL") or DEFAULT_OPENAI_BASE_URL).strip(),
            ollama_base_url=(os.getenv("OLLAMA_BASE_URL") or DEFAULT_OLLAMA_BASE_URL).strip(),
        )
