from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("PRIVATE_KEY", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----")),
    ("ANTHROPIC_KEY", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b")),
    ("OPENAI_KEY", re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{20,}\b")),
    ("GITHUB_TOKEN", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("GOOGLE_API_KEY", re.compile(r"\b(?:AIza[0-9A-Za-z_-]{20,}|AQ\.[0-9A-Za-z_-]{20,})\b")),
    ("AWS_ACCESS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16,20}\b")),
    ("RESEND_KEY", re.compile(r"\bre_[A-Za-z0-9_]{20,}\b")),
    ("PROVIDER_KEY", re.compile(r"\b(?:pa-[A-Za-z0-9_-]{20,}|jina_[A-Za-z0-9_-]{20,}|mstrl_[A-Za-z0-9_-]{20,})\b")),
    (
        "GENERIC_ASSIGNMENT",
        re.compile(
            r"""((?:api_key|secret_key|password|passwd|private_key|access_token|client_secret)\s*[:=]\s*['"])([A-Za-z0-9_\-/+=.]{12,})(['"])""",
            re.IGNORECASE,
        ),
    ),
    (
        "ENV_SECRET",
        re.compile(
            r"""^([A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD)\s*=\s*)([^\s'"]{12,})$""",
            re.MULTILINE,
        ),
    ),
    ("BEARER_TOKEN", re.compile(r"(Bearer\s+)([A-Za-z0-9_\-.=]{20,})", re.IGNORECASE)),
)


def is_offline_mode() -> bool:
    """Return True when offline/air-gap mode is enabled via env or CLI flag."""
    return os.getenv("GRAPHRAG_OFFLINE", "0").strip().lower() in ("1", "true", "yes", "on")


def redact_secrets(
    text: str,
    *,
    file_path: str = "",
    audit_log_path: Path | None = None,
) -> tuple[str, list[str]]:
    """Mask known secrets/tokens in text with [REDACTED:<type>] before indexing or LLM/MCP output."""
    if not text:
        return text, []

    redacted = text
    found_types: list[str] = []

    for label, pattern in _SECRET_PATTERNS:
        if label == "GENERIC_ASSIGNMENT":
            if pattern.search(redacted):
                found_types.append(label)
                redacted = pattern.sub(rf"\1[REDACTED:{label}]\3", redacted)
        elif label in ("BEARER_TOKEN", "ENV_SECRET"):
            if pattern.search(redacted):
                found_types.append(label)
                redacted = pattern.sub(rf"\1[REDACTED:{label}]", redacted)
        else:
            if pattern.search(redacted):
                found_types.append(label)
                redacted = pattern.sub(f"[REDACTED:{label}]", redacted)

    if found_types and audit_log_path is not None:
        append_audit_event(
            audit_log_path,
            "preflight_secret_redacted",
            {"file_path": file_path, "secret_types": sorted(set(found_types))},
        )

    return redacted, sorted(set(found_types))


def append_audit_event(audit_path: Path, event_type: str, details: dict[str, Any]) -> None:
    """Append a hash-chained security event to .graphrag/audit.jsonl."""
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    prev_hash = "0" * 64
    if audit_path.is_file():
        try:
            lines = audit_path.read_text(encoding="utf-8", errors="replace").splitlines()
            for raw in reversed(lines):
                if raw.strip():
                    last = json.loads(raw)
                    prev_hash = str(last.get("entry_hash") or prev_hash)
                    break
        except Exception:
            pass

    payload = {
        "ts": round(time.time(), 3),
        "event": event_type,
        "details": details,
        "prev_hash": prev_hash,
    }
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    payload["entry_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False) + "\n")


def verify_audit_chain(audit_path: Path) -> tuple[bool, int]:
    """Verify hash-chain integrity of .graphrag/audit.jsonl. Returns (ok, entry_count)."""
    if not audit_path.is_file():
        return True, 0
    prev = "0" * 64
    count = 0
    for raw in audit_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            return False, count
        if str(obj.get("prev_hash") or "") != prev:
            return False, count
        entry_hash = str(obj.get("entry_hash") or "")
        check_obj = {k: v for k, v in obj.items() if k != "entry_hash"}
        canonical = json.dumps(check_obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if entry_hash != expected:
            return False, count
        prev = entry_hash
        count += 1
    return True, count


def ensure_in_jail(target: Path, root: Path) -> Path:
    """Resolve target and verify it stays strictly inside root (realpath jail)."""
    resolved_root = Path(root).resolve()
    resolved_target = Path(target).resolve()
    if not resolved_target.is_relative_to(resolved_root):
        raise ValueError(f"Path '{target}' escapes repository root '{resolved_root}'.")
    return resolved_target


def safe_git_cmd(*git_args: str) -> list[str]:
    """Build a hardened git command that disables fsmonitor, ext:: protocol, and submodule recursion."""
    return [
        "git",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "protocol.ext.allow=never",
        "-c",
        "submodule.recurse=false",
        *git_args,
    ]


def get_network_paths_manifest() -> dict[str, Any]:
    """Return machine-readable manifest of potential outbound network endpoints."""
    return {
        "offline_mode": is_offline_mode(),
        "endpoints": [
            {"host": "generativelanguage.googleapis.com", "purpose": "Gemini BYOK embeddings/LLM", "opt_in": True},
            {"host": "api.openai.com", "purpose": "OpenAI / compatible BYOK embeddings/LLM", "opt_in": True},
            {"host": "api.mistral.ai", "purpose": "Mistral Codestral Embed (BYOK)", "opt_in": True},
            {"host": "api.voyageai.com", "purpose": "Voyage Code-3 (BYOK)", "opt_in": True},
            {"host": "api.jina.ai", "purpose": "Jina Embeddings v3 (BYOK)", "opt_in": True},
            {"host": "api.cohere.com", "purpose": "Cohere Embed v4 (BYOK)", "opt_in": True},
            {"host": "api.resend.com", "purpose": "Transactional email verification/reset (Cloud)", "opt_in": True},
            {"host": "api.github.com / github.com", "purpose": "GitHub OAuth / HTTPS git clone", "opt_in": True},
            {"host": "oauth2.googleapis.com", "purpose": "Google OAuth 2.0", "opt_in": True},
            {"host": "cdn.paddle.com", "purpose": "Paddle Checkout (Web UI billing)", "opt_in": True},
        ],
    }


_ERROR_LINE_RE = re.compile(
    r"(?:^FAILED\b|^ERROR\b|\bTraceback\b|\bAssertionError\b|\bException\b|\bError:|\bsyntax error\b|^\s*E\s+)",
    re.IGNORECASE,
)


def distill_log(raw_log: str, max_lines: int = 80) -> dict[str, Any]:
    """Clean-room log distiller: preserve errors, tracebacks, and failed tests while stripping noise."""
    text = raw_log or ""
    lines = text.splitlines()
    kept: list[str] = []
    seen: set[str] = set()
    in_traceback = False

    for line in lines:
        stripped = line.strip()
        if not stripped:
            in_traceback = False
            continue
        if stripped.startswith("Traceback "):
            in_traceback = True
        is_important = in_traceback or bool(_ERROR_LINE_RE.search(line))
        if is_important and line not in seen:
            kept.append(line)
            seen.add(line)
            if len(kept) >= max_lines:
                break

    if not kept and lines:
        kept = lines[-min(15, len(lines)) :]

    distilled_text = "\n".join(kept)
    clean_text, _ = redact_secrets(distilled_text)
    saved_chars = max(0, len(text) - len(clean_text))
    saved_pct = round((saved_chars / len(text)) * 100.0, 1) if text else 0.0
    return {
        "distilled": clean_text,
        "original_lines": len(lines),
        "kept_lines": len(kept),
        "saved_chars": saved_chars,
        "saved_pct": saved_pct,
    }


class BudgetGuard:
    """Local hard cost-cap tracker with graceful drop-to-light-review fallback."""

    def __init__(self, state_path: Path | None = None, audit_path: Path | None = None) -> None:
        self.state_path = state_path
        self.audit_path = audit_path
        self.max_calls = int(os.getenv("GRAPHRAG_MAX_LLM_CALLS", "0") or 0)
        self.max_cost_usd = float(os.getenv("GRAPHRAG_MAX_COST_USD", "0") or 0.0)
        self.max_tokens = int(os.getenv("GRAPHRAG_MAX_TOKENS", "0") or 0)
        self.max_daily_summaries = int(os.getenv("GRAPHRAG_MAX_DAILY_SUMMARIES", "0") or 0)
        raw_blocked = os.getenv("GRAPHRAG_BLOCKED_MODELS", "")
        self.model_blocklist = {m.strip().lower() for m in raw_blocked.split(",") if m.strip()}

    @staticmethod
    def _today_iso() -> str:
        from datetime import UTC, datetime

        return datetime.now(UTC).strftime("%Y-%m-%d")

    def _load_state(self) -> dict[str, Any]:
        today = self._today_iso()
        default_state: dict[str, Any] = {
            "calls": 0,
            "cost_usd": 0.0,
            "wasted_spend_usd": 0.0,
            "input_tokens": 0,
            "output_tokens": 0,
            "thinking_tokens": 0,
            "cache_read_tokens": 0,
            "cache_creation_tokens": 0,
            "retries": 0,
            "daily_summaries": {"date": today, "count": 0},
        }
        if self.state_path and self.state_path.is_file():
            try:
                loaded = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    default_state.update(loaded)
            except Exception:
                pass
        ds = default_state.get("daily_summaries")
        if not isinstance(ds, dict) or ds.get("date") != today:
            default_state["daily_summaries"] = {"date": today, "count": 0}
        else:
            default_state["daily_summaries"] = {"date": today, "count": int(ds.get("count", 0) or 0)}
        default_state["wasted_spend_usd"] = float(default_state.get("wasted_spend_usd", 0.0) or 0.0)
        return default_state

    def _save_state(self, state: dict[str, Any]) -> None:
        if self.state_path:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")

    def can_spend_llm(self, *, model: str = "", is_summary: bool = False) -> tuple[bool, str]:
        if is_offline_mode():
            return False, "offline_mode"
        norm_model = model.strip().lower()
        if norm_model and any(b in norm_model for b in self.model_blocklist):
            if self.audit_path:
                append_audit_event(
                    self.audit_path,
                    "hard_cost_cap_triggered",
                    {"reason": "model_blocklist", "model": model},
                )
            return False, f"model_blocklist ({model})"
        state = self._load_state()
        if self.max_calls > 0 and int(state.get("calls", 0)) >= self.max_calls:
            if self.audit_path:
                append_audit_event(
                    self.audit_path,
                    "hard_cost_cap_triggered",
                    {"reason": "max_calls", "calls": state["calls"], "limit": self.max_calls},
                )
            return False, f"hard_cost_cap (calls {state['calls']}/{self.max_calls})"
        if self.max_cost_usd > 0.0 and float(state.get("cost_usd", 0.0)) >= self.max_cost_usd:
            if self.audit_path:
                append_audit_event(
                    self.audit_path,
                    "hard_cost_cap_triggered",
                    {"reason": "max_cost_usd", "cost_usd": state["cost_usd"], "limit": self.max_cost_usd},
                )
            return False, f"hard_cost_cap (${state['cost_usd']:.4f}/${self.max_cost_usd:.4f})"
        total_toks = (
            int(state.get("input_tokens", 0))
            + int(state.get("output_tokens", 0))
            + int(state.get("thinking_tokens", 0))
        )
        if self.max_tokens > 0 and total_toks >= self.max_tokens:
            if self.audit_path:
                append_audit_event(
                    self.audit_path,
                    "hard_cost_cap_triggered",
                    {"reason": "max_tokens", "tokens": total_toks, "limit": self.max_tokens},
                )
            return False, f"hard_cost_cap (tokens {total_toks}/{self.max_tokens})"
        if is_summary and self.max_daily_summaries > 0:
            ds_count = int(state["daily_summaries"].get("count", 0))
            if ds_count >= self.max_daily_summaries:
                if self.audit_path:
                    append_audit_event(
                        self.audit_path,
                        "hard_cost_cap_triggered",
                        {"reason": "max_daily_summaries", "count": ds_count, "limit": self.max_daily_summaries},
                    )
                return False, f"daily_summary_cap ({ds_count}/{self.max_daily_summaries})"
        return True, "ok"

    def record_llm_call(
        self,
        estimated_cost_usd: float = 0.01,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        thinking_tokens: int = 0,
        cache_read_tokens: int = 0,
        cache_creation_tokens: int = 0,
        retries: int = 0,
        wasted_usd: float = 0.0,
        is_summary: bool = False,
    ) -> dict[str, Any]:
        state = self._load_state()
        state["calls"] = int(state.get("calls", 0)) + 1
        state["cost_usd"] = round(float(state.get("cost_usd", 0.0)) + max(0.0, estimated_cost_usd), 6)
        state["wasted_spend_usd"] = round(float(state.get("wasted_spend_usd", 0.0)) + max(0.0, wasted_usd), 6)
        state["input_tokens"] = int(state.get("input_tokens", 0)) + max(0, int(input_tokens))
        state["output_tokens"] = int(state.get("output_tokens", 0)) + max(0, int(output_tokens))
        state["thinking_tokens"] = int(state.get("thinking_tokens", 0)) + max(0, int(thinking_tokens))
        state["cache_read_tokens"] = int(state.get("cache_read_tokens", 0)) + max(0, int(cache_read_tokens))
        state["cache_creation_tokens"] = int(state.get("cache_creation_tokens", 0)) + max(0, int(cache_creation_tokens))
        state["retries"] = int(state.get("retries", 0)) + max(0, int(retries))
        if is_summary:
            state["daily_summaries"]["count"] = int(state["daily_summaries"].get("count", 0)) + 1
        self._save_state(state)
        return state

