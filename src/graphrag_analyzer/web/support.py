from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

_TOKEN_RE = re.compile(r"[a-zA-Zа-яА-ЯёЁ0-9_]{2,}")

ALLOWED_TEXT_EXTS: frozenset[str] = frozenset(
    {".md", ".txt", ".py", ".log", ".json", ".yaml", ".yml", ".toml", ".ini", ".csv"}
)
ALLOWED_IMAGE_EXTS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif"})
MAX_TEXT_BYTES = 1 * 1024 * 1024  # 1 MB
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB

STARTER_QUESTIONS: list[str] = [
    "Как подключить MCP к Cursor или Antigravity?",
    "Как загрузить свой GitHub или локальный проект?",
    "Почему не видно методы на графе?",
    "Чем отличаются тарифы Free и Pro?",
]

_TOPIC_SYNONYMS: dict[str, tuple[str, ...]] = {
    "mcp": ("mcp", "cursor", "antigravity", "claude", "агент", "конфиг", "json", "ide", "инструмент"),
    "upload": ("github", "git", "zip", "папк", "подключ", "загруз", "проект", "watcher", "слежен", "клон"),
    "graph": ("граф", "зум", "zoom", "lod", "метод", "подпис", "pagerank", "спагетти", "тест", "tests", "приблиз"),
    "models": ("эмбед", "embed", "модел", "gemini", "openai", "ollama", "hash", "ключ", "byok", "api"),
    "billing": ("тариф", "подпис", "оплат", "free", "pro", "аккаунт", "войти", "регистр", "stripe", "цена", "стоит"),
    "about": ("что такое", "зачем", "отлича", "rag", "graphrag", "как работа", "сжатие", "контекст"),
    "trouble": ("ошибк", "не работа", "пустой", "проблем", "почему", "язык", "javascript", "typescript", "python", "traceback"),
}


@dataclass(frozen=True)
class KBSection:
    title: str
    body: str
    tokens: frozenset[str]


@dataclass(frozen=True)
class SupportAttachment:
    filename: str
    content_type: str
    data: bytes
    kind: str  # "image" | "text"


def _check_image_magic(data: bytes) -> bool:
    if len(data) < 8:
        return False
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if data.startswith(b"\xff\xd8\xff"):
        return True
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return True
    return bool(data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WEBP")


def validate_support_attachment(
    filename: str,
    data: bytes,
    content_type: str = "",
) -> SupportAttachment:
    """Validate uploaded support attachment (extension, size cap, and image magic bytes)."""
    safe_name = Path((filename or "file.txt").replace("\\", "/")).name.strip()
    if not safe_name or safe_name in (".", ".."):
        raise ValueError("Некорректное имя файла.")
    ext = Path(safe_name).suffix.lower()

    if not data:
        raise ValueError("Прикреплённый файл пуст.")

    if ext in ALLOWED_IMAGE_EXTS:
        if len(data) > MAX_IMAGE_BYTES:
            raise ValueError("Изображение превышает лимит 5 МБ.")
        if not _check_image_magic(data):
            raise ValueError(f"Файл '{safe_name}' не является корректным изображением (magic bytes mismatch).")
        mime = content_type or f"image/{ext.lstrip('.')}"
        return SupportAttachment(filename=safe_name, content_type=mime, data=data, kind="image")

    if ext in ALLOWED_TEXT_EXTS:
        if len(data) > MAX_TEXT_BYTES:
            raise ValueError("Текстовый файл превышает лимит 1 МБ.")
        mime = content_type or "text/plain; charset=utf-8"
        return SupportAttachment(filename=safe_name, content_type=mime, data=data, kind="text")

    allowed = ", ".join(sorted(ALLOWED_IMAGE_EXTS | ALLOWED_TEXT_EXTS))
    raise ValueError(f"Неподдерживаемый формат файла '{ext}'. Разрешены: {allowed}.")


def _tokenize(text: str) -> set[str]:
    raw = _TOKEN_RE.findall((text or "").lower())
    out: set[str] = set()
    for tok in raw:
        out.add(tok)
        if len(tok) >= 5:
            out.add(tok[:5])
    return out


def _load_kb_sections(kb_path: Path) -> list[KBSection]:
    if not kb_path.is_file():
        return []
    text = kb_path.read_text(encoding="utf-8")
    sections: list[KBSection] = []
    current_title = ""
    buf: list[str] = []

    for line in text.splitlines():
        if line.startswith("## "):
            if current_title and buf:
                body = "\n".join(buf).strip()
                sections.append(
                    KBSection(
                        title=current_title,
                        body=body,
                        tokens=frozenset(_tokenize(current_title + " " + body)),
                    )
                )
            current_title = line[3:].strip()
            buf = []
        elif current_title:
            buf.append(line)

    if current_title and buf:
        body = "\n".join(buf).strip()
        sections.append(
            KBSection(
                title=current_title,
                body=body,
                tokens=frozenset(_tokenize(current_title + " " + body)),
            )
        )
    return sections


class SupportAssistant:
    """Site AI Support gateway: proxies to ai_assistant_rag (/api/v1/simulate) with built-in KB fallback."""

    def __init__(
        self,
        kb_path: Path,
        upstream_url: str | None = None,
        upstream_api_key: str | None = None,
        timeout_sec: float = 6.0,
    ) -> None:
        self.kb_path = Path(kb_path)
        self.upstream_url = (
            upstream_url
            if upstream_url is not None
            else os.getenv("GRAPHRAG_SUPPORT_UPSTREAM_URL", "").strip()
        )
        self.upstream_api_key = (
            upstream_api_key
            if upstream_api_key is not None
            else os.getenv("GRAPHRAG_SUPPORT_API_KEY", "").strip()
        )
        self.timeout_sec = timeout_sec
        self._sections = _load_kb_sections(self.kb_path)

    @property
    def mode(self) -> str:
        return "ai_assistant_rag" if self.upstream_url else "builtin_kb"

    def get_info(self, lang: str = "ru") -> dict[str, Any]:
        norm = (lang or "ru").strip().lower()
        if norm == "en":
            welcome = (
                "Hi! I am the GraphRAG Code Analyzer AI assistant. "
                "I can help with the code graph, MCP setup, embedding models, and plans. "
                "You can attach a screenshot or file (.md, .txt, .py, .log, .json) via 📎."
            )
            suggestions = [
                "How do I connect Cursor or Antigravity via MCP?",
                "Which embedding model should I pick for local work?",
                "What is the difference between Free Local and Solo Pro?",
            ]
        elif norm == "uk":
            welcome = (
                "Привіт! Я AI-помічник GraphRAG Code Analyzer. "
                "Підкажу щодо графа коду, налаштування MCP, моделей та тарифів. "
                "Можна прикріпити скриншот або файл (.md, .txt, .py, .log, .json) через 📎."
            )
            suggestions = [
                "Як підключити Cursor або Antigravity через MCP?",
                "Яку модель ембедингів краще обрати локально?",
                "У чому різниця між Free Local та Solo Pro?",
            ]
        else:
            welcome = (
                "Привет! Я AI-помощник GraphRAG Code Analyzer. "
                "Подскажу по графу, MCP, моделям и тарифам. "
                "Можно прикрепить скриншот или файл (.md, .txt, .py, .log, .json) через 📎."
            )
            suggestions = list(STARTER_QUESTIONS)
        return {
            "mode": self.mode,
            "upstream_configured": bool(self.upstream_url),
            "kb_sections": len(self._sections),
            "accepted_extensions": sorted(ALLOWED_IMAGE_EXTS | ALLOWED_TEXT_EXTS),
            "welcome": welcome,
            "suggestions": suggestions,
        }

    def _query_upstream(
        self,
        message: str,
        session_id: str,
        user_id: str,
        attachments: list[SupportAttachment] | None = None,
    ) -> str | None:
        if not self.upstream_url:
            return None
        headers: dict[str, str] = {}
        if self.upstream_api_key:
            headers["X-Api-Key"] = self.upstream_api_key
        data = {
            "text": message,
            "channel": "web",
            "chat_id": session_id or "graphrag-web",
            "user_id": user_id or "guest",
        }
        files_payload = [
            ("files", (att.filename, att.data, att.content_type))
            for att in (attachments or [])
        ]
        try:
            with httpx.Client(timeout=self.timeout_sec) as client:
                if files_payload:
                    resp = client.post(self.upstream_url, data=data, files=files_payload, headers=headers)
                else:
                    resp = client.post(self.upstream_url, data=data, headers=headers)
            if resp.status_code != 200:
                return None
            payload = resp.json()
            for key in ("reply", "answer", "response", "text", "message"):
                val = payload.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
            return None
        except Exception:
            return None

    def _summarize_attachments(self, attachments: list[SupportAttachment]) -> tuple[str, str]:
        """Return (user_visible_notes, extra_query_text) for built-in fallback analysis."""
        notes: list[str] = []
        extra_text: list[str] = []

        for att in attachments:
            size_kb = max(1, round(len(att.data) / 1024))
            if att.kind == "text":
                decoded = att.data[:8000].decode("utf-8", errors="replace")
                lines = decoded.splitlines()
                extra_text.append(decoded[:1500])
                err_lines = [
                    ln.strip()
                    for ln in lines
                    if any(k in ln.lower() for k in ("error", "exception", "traceback", "failed", "ошибк"))
                ]
                note = f"📎 Файл `{att.filename}` ({len(lines)} строк, {size_kb} КБ) прочитан."
                if err_lines:
                    note += f" Найдена ключевая строка: `{err_lines[-1][:140]}`."
                notes.append(note)
            else:
                notes.append(
                    f"📎 Изображение `{att.filename}` ({size_kb} КБ) принято. "
                    "Для полного визуального разбора скриншотов подключите `ai_assistant_rag` (`GRAPHRAG_SUPPORT_UPSTREAM_URL`)."
                )
        return "\n".join(notes), "\n".join(extra_text)

    def _answer_from_kb(self, message: str, lang: str = "ru") -> tuple[str, list[str], list[str]]:
        norm = (lang or "ru").strip().lower()
        q_lower = (message or "").lower()
        q_tokens = _tokenize(message)

        scored: list[tuple[float, KBSection]] = []
        for sec in self._sections:
            overlap = len(q_tokens & sec.tokens)
            title_tokens = _tokenize(sec.title)
            title_hits = len(q_tokens & title_tokens)
            syn_bonus = 0.0
            sec_lower = (sec.title + " " + sec.body).lower()
            for hints in _TOPIC_SYNONYMS.values():
                q_hit = any(h in q_lower for h in hints)
                s_hit = any(h in sec_lower for h in hints)
                if q_hit and s_hit:
                    syn_bonus += 2.5
            score = overlap + title_hits * 2.0 + syn_bonus
            if score > 0:
                scored.append((score, sec))

        scored.sort(key=lambda item: item[0], reverse=True)
        suggestions_pool = self.get_info(lang=norm)["suggestions"]
        if not scored:
            if norm == "en":
                fallback = (
                    "I specialize in GraphRAG Code Analyzer. Try asking about:\n"
                    "• connecting GitHub / ZIP / local folder;\n"
                    "• setting up the MCP server for Cursor, Antigravity, or Claude Code;\n"
                    "• Semantic Zoom (LOD) and graph navigation;\n"
                    "• choosing embedding models (Gemini, OpenAI, Ollama, Hash) or Free / Pro plans."
                )
            elif norm == "uk":
                fallback = (
                    "Я спеціалізуюсь на GraphRAG Code Analyzer. Спробуйте запитати про:\n"
                    "• підключення GitHub / ZIP / локальної папки;\n"
                    "• налаштування MCP-сервера для Cursor, Antigravity або Claude Code;\n"
                    "• Semantic Zoom (LOD) і навігацію графом;\n"
                    "• вибір моделей ембедингів (Gemini, OpenAI, Ollama, Hash) або тарифи Free / Pro."
                )
            else:
                fallback = (
                    "Я специализируюсь на GraphRAG Code Analyzer. Попробуйте спросить про:\n"
                    "• подключение GitHub / ZIP / локальной папки;\n"
                    "• настройку MCP-сервера для Cursor, Antigravity или Claude Code;\n"
                    "• Semantic Zoom (LOD) и навигацию по графу;\n"
                    "• выбор моделей эмбеддингов (Gemini, OpenAI, Ollama, Hash) или тарифы Free / Pro."
                )
            return fallback, [], list(suggestions_pool[:3])

        top_sec = scored[0][1]
        matched = [top_sec.title]
        reply = f"**{top_sec.title}**\n\n{top_sec.body}"

        if len(scored) >= 2 and scored[1][0] >= scored[0][0] * 0.72:
            second = scored[1][1]
            matched.append(second.title)

        next_suggestions = [q for q in suggestions_pool if q.lower() not in q_lower][:3]
        return reply, matched, next_suggestions

    def answer(
        self,
        message: str,
        session_id: str = "graphrag-web",
        user_id: str = "guest",
        attachments: list[SupportAttachment] | None = None,
        lang: str = "ru",
    ) -> dict[str, Any]:
        norm = (lang or "ru").strip().lower()
        cleaned = (message or "").strip()
        atts = attachments or []
        if not cleaned and not atts:
            raise ValueError("Сообщение не может быть пустым.")
        if not cleaned:
            cleaned = "Analyze attached file" if norm == "en" else ("Проаналізуй прикріплений файл" if norm == "uk" else "Проанализируй прикреплённый файл")

        lang_hint = ""
        if norm == "en":
            lang_hint = "[Reply in English]\n"
        elif norm == "uk":
            lang_hint = "[Відповідай українською мовою]\n"

        upstream_reply = self._query_upstream(
            f"{lang_hint}{cleaned}",
            session_id=session_id,
            user_id=user_id,
            attachments=atts,
        )
        if upstream_reply:
            return {
                "reply": upstream_reply,
                "source": "ai_assistant_rag",
                "matched_topics": [],
                "attachments_received": [a.filename for a in atts],
                "suggestions": list(self.get_info(lang=norm)["suggestions"][:3]),
            }

        att_notes, extra_query = self._summarize_attachments(atts)
        combined_query = f"{cleaned}\n{extra_query}".strip()
        kb_reply, topics, suggestions = self._answer_from_kb(combined_query, lang=norm)
        full_reply = f"{att_notes}\n\n{kb_reply}" if att_notes else kb_reply
        return {
            "reply": full_reply,
            "source": "builtin_kb",
            "matched_topics": topics,
            "attachments_received": [a.filename for a in atts],
            "suggestions": suggestions,
        }
