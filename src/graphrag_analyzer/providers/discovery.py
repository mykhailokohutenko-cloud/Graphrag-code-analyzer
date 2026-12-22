from __future__ import annotations

from typing import Any

import httpx


def detect_provider_from_key(api_key: str) -> dict[str, Any]:
    """Identify AI provider from API key prefix, with safe fallback to custom OpenAI-compatible."""
    key = (api_key or "").strip()
    if key.startswith("AIza"):
        return {
            "provider": "gemini",
            "label": "Google Gemini",
            "needs_base_url": False,
            "default_base_url": "https://generativelanguage.googleapis.com",
            "download_required": False,
        }
    if key.startswith("sk-or-"):
        return {
            "provider": "openai",
            "label": "OpenRouter (OpenAI-compatible)",
            "needs_base_url": False,
            "default_base_url": "https://openrouter.ai/api/v1",
            "download_required": False,
        }
    if key.startswith("sk-proj-") or key.startswith("sk-"):
        return {
            "provider": "openai",
            "label": "OpenAI",
            "needs_base_url": False,
            "default_base_url": "https://api.openai.com/v1",
            "download_required": False,
        }
    if key.startswith("pa-"):
        return {
            "provider": "openai",
            "label": "Voyage AI (OpenAI-compatible)",
            "needs_base_url": False,
            "default_base_url": "https://api.voyageai.com/v1",
            "download_required": False,
        }
    if key.startswith("gsk_"):
        return {
            "provider": "openai",
            "label": "Groq (OpenAI-compatible)",
            "needs_base_url": False,
            "default_base_url": "https://api.groq.com/openai/v1",
            "download_required": False,
        }
    return {
        "provider": "custom_openai",
        "label": "Custom OpenAI-Compatible Provider",
        "needs_base_url": True,
        "default_base_url": "",
        "download_required": False,
    }


def _classify_model_name(model_id: str) -> str:
    low = model_id.lower()
    if "embed" in low or "bge" in low or "e5-" in low or "voyage" in low:
        return "embedding"
    return "chat"


def discover_provider_models(
    api_key: str,
    base_url: str | None = None,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Detect provider from API key and query live available embedding/chat models over HTTPS."""
    key = (api_key or "").strip()
    if len(key) < 10:
        return {
            "ok": False,
            "error": "Ключ слишком короткий. Вставьте полный API-ключ провайдера.",
            "detected": None,
            "embedding_models": [],
            "chat_models": [],
        }

    detected = detect_provider_from_key(key)
    effective_base = (base_url or detected["default_base_url"]).strip().rstrip("/")
    if not effective_base:
        return {
            "ok": False,
            "needs_base_url": True,
            "detected": detected,
            "error": (
                "Незнакомый формат ключа. Укажите Base URL провайдера (OpenAI-совместимый /v1), "
                "чтобы автоматически загрузить список его актуальных моделей."
            ),
            "embedding_models": [],
            "chat_models": [],
        }

    try:
        embedding_models: list[dict[str, Any]] = []
        chat_models: list[dict[str, Any]] = []

        if detected["provider"] == "gemini" and not base_url:
            resp = httpx.get(
                f"{effective_base}/v1beta/models",
                params={"key": key},
                timeout=timeout,
            )
            if resp.status_code in (400, 401, 403):
                return {
                    "ok": False,
                    "detected": detected,
                    "error": "Google Gemini отклонил API-ключ. Проверьте, что ключ активен в Google AI Studio.",
                    "embedding_models": [],
                    "chat_models": [],
                }
            resp.raise_for_status()
            for item in resp.json().get("models", []):
                mid = str(item.get("name", "")).removeprefix("models/")
                methods = item.get("supportedGenerationMethods") or []
                if "embedContent" in methods or "embed" in mid.lower():
                    embedding_models.append({"id": mid, "label": mid, "recommended": "embedding-001" in mid})
                elif "generateContent" in methods:
                    chat_models.append({"id": mid, "label": mid, "recommended": "flash" in mid})
        else:
            resp = httpx.get(
                f"{effective_base}/models",
                headers={"Authorization": f"Bearer {key}"},
                timeout=timeout,
            )
            if resp.status_code in (401, 403):
                return {
                    "ok": False,
                    "detected": detected,
                    "error": f"Провайдер {detected['label']} отклонил API-ключ (401/403). Проверьте ключ и баланс.",
                    "embedding_models": [],
                    "chat_models": [],
                }
            resp.raise_for_status()
            payload = resp.json()
            items = payload.get("data", []) if isinstance(payload, dict) else []
            for item in items:
                mid = str(item.get("id", ""))
                if not mid:
                    continue
                kind = _classify_model_name(mid)
                if kind == "embedding":
                    embedding_models.append({"id": mid, "label": mid, "recommended": "small" in mid or "3" in mid})
                else:
                    chat_models.append({"id": mid, "label": mid, "recommended": "mini" in mid or "flash" in mid})

        embedding_models.sort(key=lambda m: (not m["recommended"], m["id"]))
        chat_models.sort(key=lambda m: (not m["recommended"], m["id"]))

        return {
            "ok": True,
            "detected": detected,
            "base_url": effective_base,
            "download_required": False,
            "embedding_models": embedding_models[:30],
            "chat_models": chat_models[:30],
        }
    except httpx.HTTPError as exc:
        return {
            "ok": False,
            "detected": detected,
            "error": f"Не удалось подключиться к {effective_base}: {exc}",
            "embedding_models": [],
            "chat_models": [],
        }
