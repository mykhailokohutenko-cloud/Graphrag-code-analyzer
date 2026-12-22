from __future__ import annotations

import hashlib
import hmac
import json
import os
import socket
import subprocess
import sys
import time
from dataclasses import asdict
from email import policy
from email.parser import BytesParser
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from graphrag_analyzer import __version__
from graphrag_analyzer.analysis import (
    add_ignored_rule,
    analyze_architecture_health,
    analyze_git_diff_impact,
    build_pr_review_report,
    generate_unit_tests_for_node,
    run_deep_llm_audit,
    run_static_and_graph_audit,
    simulate_what_if_change,
)
from graphrag_analyzer.graph.builder import summarize_graph
from graphrag_analyzer.providers.base import ProviderError
from graphrag_analyzer.providers.discovery import discover_provider_models
from graphrag_analyzer.providers.registry import get_embedding_provider, get_llm_provider, list_models
from graphrag_analyzer.retrieval.diagrams import build_diagram
from graphrag_analyzer.retrieval.engine import (
    collect_graph_neighborhood,
    get_impact,
    get_node_details,
    index_repository,
    query_repository,
    resolve_db_path,
)
from graphrag_analyzer.retrieval.flow import synthesize_business_flow
from graphrag_analyzer.retrieval.humanizer import (
    build_llm_context_pack,
    build_mermaid_diagram,
    build_project_brief,
    humanize_node,
)
from graphrag_analyzer.storage.sqlite_store import SQLiteIndexStore
from graphrag_analyzer.web.auth import (
    SESSION_COOKIE_NAME,
    AuthConflictError,
    AuthError,
    AuthManager,
    UserRecord,
    normalize_plan_id,
)
from graphrag_analyzer.web.jobs import IndexJobManager
from graphrag_analyzer.web.projects import ProjectError, ProjectManager, _is_forbidden_ip
from graphrag_analyzer.web.security import SlidingWindowRateLimiter
from graphrag_analyzer.web.support import SupportAssistant, SupportAttachment, validate_support_attachment
from graphrag_analyzer.web.watcher import LocalFileWatcher

WEB_DIR = Path(__file__).resolve().parent
SITE_DIR = WEB_DIR / "site"
DESKTOP_UI_DIR = WEB_DIR / "desktop_ui"
SHARED_DIR = WEB_DIR / "shared"
SUPPORT_KB_PATH = Path(__file__).resolve().parents[3] / "docs" / "support_kb.md"


class IndexRequest(BaseModel):
    provider: str | None = None
    model: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    force: bool = False
    async_mode: bool = False


class LocalProjectRequest(BaseModel):
    path: str = Field(..., min_length=1)
    name: str | None = None
    provider: str | None = None
    model: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    watch: bool = False
    parse_mode: str = "auto"


class GitProjectRequest(BaseModel):
    url: str = Field(..., min_length=1)
    name: str | None = None
    provider: str | None = None
    model: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    parse_mode: str = "auto"


class WatchRequest(BaseModel):
    enabled: bool = True
    provider: str | None = None
    model: str | None = None
    api_key: str | None = None
    base_url: str | None = None


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3)
    password: str = Field(..., min_length=1)
    display_name: str = ""
    accept_terms: bool = True


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3)
    password: str = Field(..., min_length=1)


class CheckoutPreviewRequest(BaseModel):
    plan_id: str = Field(default="pro", min_length=1)


class VerifyEmailRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=6)


class ProviderDetectRequest(BaseModel):
    api_key: str = Field(..., min_length=6)
    base_url: str | None = None


class DeepAuditRequest(BaseModel):
    lang: str = "ru"
    llm_provider: str | None = None
    llm_model: str | None = None
    api_key: str | None = None
    base_url: str | None = None


class IgnoreRuleRequest(BaseModel):
    rule_id: str = Field(..., min_length=2, max_length=40)
    node_id: str = Field(..., min_length=1, max_length=300)
    reason: str = ""


class GenerateTestsRequest(BaseModel):
    node_id: str = Field(..., min_length=1)
    lang: str = "ru"
    llm_provider: str | None = None
    llm_model: str | None = None
    api_key: str | None = None
    base_url: str | None = None


class SupportChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    session_id: str = Field(default="graphrag-web", max_length=120)
    lang: str = Field(default="ru", max_length=16)


class FlowRequest(BaseModel):
    query: str = Field(..., min_length=1)
    provider: str | None = None
    model: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    lang: str = Field(default="ru")
    hops: int = Field(default=1, ge=0, le=3)
    max_nodes: int = Field(default=7, ge=1, le=20)
    generate: bool = False
    llm_provider: str | None = None
    llm_model: str | None = None


class DiagramRequest(BaseModel):
    diagram_type: str = Field(default="flowchart")
    direction: str = Field(default="TD")
    query: str = Field(default="", max_length=500)
    lang: str = Field(default="ru")
    mode: str = Field(default="human")
    max_nodes: int = Field(default=18, ge=4, le=120)
    provider: str | None = None
    model: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    generate: bool = False
    llm_provider: str | None = None
    llm_model: str | None = None
    use_cache: bool = True


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=1)
    provider: str | None = None
    model: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    top_k_seeds: int = Field(default=3, ge=1, le=20)
    hops: int = Field(default=1, ge=0, le=3)
    max_nodes: int = Field(default=8, ge=1, le=40)
    alpha: float = Field(default=0.7, ge=0.0, le=1.0)
    generate: bool = False
    llm_provider: str | None = None
    llm_model: str | None = None


class ProfileUpdateRequest(BaseModel):
    display_name: str = Field(..., min_length=1)


class ChangePasswordRequest(BaseModel):
    current_password: str = ""
    new_password: str = Field(..., min_length=1)


class DeleteAccountRequest(BaseModel):
    confirm_email: str = Field(..., min_length=3)
    cancel_subscription_mode: str = "end_of_period"


class SudoVerifyRequest(BaseModel):
    password: str = ""
    code: str = ""


class McpInstallRequest(BaseModel):
    ide: str = "cursor"
    provider: str | None = None
    model: str | None = None
    dry_run: bool = False


class OpenInIdeRequest(BaseModel):
    file_path: str
    line: int = 1
    preferred_ide: str = "auto"
    override_exe: str | None = None


class PreferencesUpdateRequest(BaseModel):
    cost_cap_80_email: bool | None = None
    marketing_opt_in: bool | None = None
    telemetry_opt_in: bool | None = None


class CreatePatRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=60)
    scopes: list[str] = Field(default_factory=lambda: ["graph:read"])
    ttl_days: int = 90
    project_scope: str = "all"
    kind: str = "cli"


class VerifyByokRequest(BaseModel):
    provider: str = "gemini"
    api_key: str = ""
    base_url: str = ""


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)


class ResetPasswordRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    code: str = Field(..., min_length=4, max_length=12)
    new_password: str = Field(..., min_length=8, max_length=128)


class LicenseVerifyRequest(BaseModel):
    license_key: str = Field(..., min_length=10, max_length=512)


async def _parse_zip_upload(request: Request) -> tuple[str, bytes, dict[str, str]]:
    """Parse multipart/form-data or raw application/zip without external python-multipart."""
    body = await request.body()
    content_type = request.headers.get("content-type", "")
    fields: dict[str, str] = {}

    if "multipart/form-data" in content_type.lower():
        raw_msg = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1") + body
        msg = BytesParser(policy=policy.default).parsebytes(raw_msg)
        filename = "archive.zip"
        file_bytes = b""
        for part in msg.iter_parts():
            field_name = part.get_param("name", header="content-disposition")
            part_filename = part.get_filename()
            if part_filename or field_name == "file":
                filename = part_filename or filename
                payload = part.get_payload(decode=True)
                file_bytes = payload if isinstance(payload, bytes) else b""
            elif field_name:
                val = part.get_payload(decode=True)
                if isinstance(val, bytes):
                    fields[str(field_name)] = val.decode("utf-8", errors="replace").strip()
        return filename, file_bytes, fields

    filename = request.query_params.get("filename") or request.headers.get("x-filename") or "archive.zip"
    for k, v in request.query_params.items():
        fields[k] = v
    return filename, body, fields


def create_app(
    repo_path: Path,
    db_path: Path | None = None,
    default_provider: str = "gemini",
    workspaces_dir: Path | None = None,
    cloud_mode: bool | None = None,
    auth_rate_limit: int = 30,
) -> FastAPI:
    """Create FastAPI application serving GraphRAG API and interactive Obsidian/Ivory Gold UI."""
    resolved_repo = Path(repo_path).resolve()
    resolved_db = resolve_db_path(resolved_repo, db_path)
    resolved_ws = (
        Path(workspaces_dir).resolve()
        if workspaces_dir is not None
        else (resolved_repo / ".graphrag" / "workspaces").resolve()
    )
    is_cloud_mode = (
        cloud_mode
        if cloud_mode is not None
        else os.getenv("GRAPHRAG_CLOUD_MODE", "").strip().lower() in ("1", "true", "yes")
    )

    projects = ProjectManager(
        workspaces_dir=resolved_ws,
        initial_repo=resolved_repo,
        initial_db=resolved_db,
    )
    from graphrag_analyzer.limit_sentinel import LimitSentinel

    auth = AuthManager(resolved_ws / "auth.db")
    support = SupportAssistant(kb_path=SUPPORT_KB_PATH)
    jobs = IndexJobManager()
    sentinel = LimitSentinel(
        audit_path=resolved_ws / "audit.jsonl",
        alert_state_path=resolved_ws / "sentinel_alerts.json",
    )
    auth_limiter = SlidingWindowRateLimiter(max_requests=auth_rate_limit, window_sec=60.0)
    chat_limiter = SlidingWindowRateLimiter(max_requests=45, window_sec=60.0)
    project_limiter = SlidingWindowRateLimiter(max_requests=15, window_sec=60.0)
    watch_provider_cfg: dict[str, dict[str, str | None]] = {}

    def _validate_base_url(base_url: str | None) -> str | None:
        if not base_url:
            return None
        cleaned = base_url.strip()
        if not is_cloud_mode:
            return cleaned
        parsed = urlparse(cleaned)
        host = (parsed.hostname or "").strip().lower()
        if parsed.scheme.lower() != "https" or not host or host == "localhost" or host.endswith((".local", ".internal")):
            raise HTTPException(status_code=400, detail="В облачном режиме разрешены только публичные HTTPS base_url.")
        if _is_forbidden_ip(host):
            raise HTTPException(status_code=400, detail="Внутренние IP-адреса запрещены в base_url (SSRF protection).")
        try:
            infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
            for info in infos:
                if _is_forbidden_ip(str(info[4][0])):
                    raise HTTPException(status_code=400, detail="Домен base_url указывает на внутренний IP (SSRF protection).")
        except socket.gaierror:
            pass
        return cleaned

    def _enforce_body_limit(request: Request, max_bytes: int) -> None:
        raw_len = request.headers.get("content-length")
        if raw_len and raw_len.isdigit() and int(raw_len) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"Размер запроса превышает допустимый лимит ({max_bytes // (1024 * 1024)} МБ).",
            )

    def _oauth_callback_url(request: Request, provider: str) -> str:
        pub = os.getenv("GRAPHRAG_PUBLIC_URL", "").strip().rstrip("/")
        if pub:
            return f"{pub}/api/auth/oauth/{provider}/callback"
        return str(request.url_for("api_oauth_callback", provider=provider))

    def _client_ip(request: Request) -> str:
        if is_cloud_mode:
            cf_ip = request.headers.get("cf-connecting-ip", "").strip()
            if cf_ip:
                return cf_ip
            xff = request.headers.get("x-forwarded-for", "").strip()
            if xff:
                first = xff.split(",")[0].strip()
                if first:
                    return first
        return (request.client.host if request.client else "") or "local"

    def _require_cloud_user(request: Request) -> UserRecord | None:
        user = _current_user(request)
        if is_cloud_mode and user is None:
            raise HTTPException(status_code=401, detail="В облачном режиме для этого действия необходимо войти в аккаунт.")
        return user

    def _check_rate_limit(limiter: SlidingWindowRateLimiter, bucket: str, request: Request) -> None:
        ok, retry_after = limiter.allow(f"{bucket}:{_client_ip(request)}")
        if not ok:
            raise HTTPException(
                status_code=429,
                detail="Слишком много запросов. Повторите попытку позже.",
                headers={"Retry-After": str(retry_after)},
            )

    def _current_user(request: Request) -> UserRecord | None:
        return auth.get_user_by_token(request.cookies.get(SESSION_COOKIE_NAME))

    def _owner_id(request: Request) -> str:
        user = _current_user(request)
        return user.id if user is not None else ""

    def _enforce_project_quota(request: Request, extra_bytes: int = 0) -> None:
        user = _current_user(request)
        if user is None:
            if is_cloud_mode:
                raise HTTPException(
                    status_code=401,
                    detail="В облачном режиме для подключения проектов необходимо войти в аккаунт.",
                )
            return
        owned = [p for p in projects.list_projects(owner_id=user.id) if p.get("owner_id") == user.id]
        if is_cloud_mode:
            quotas = auth.get_cloud_quotas(user.plan)
            max_spaces = quotas["max_spaces"]
            max_bytes = quotas["max_storage_bytes"]
            if max_spaces <= 0 or len(owned) >= max_spaces:
                raise HTTPException(
                    status_code=403,
                    detail=(
                        f"Достигнут лимит облачных пространств тарифа {user.plan.upper()} ({max_spaces}). "
                        "Перейдите на Solo Pro или Cloud & Freelance для расширения лимита."
                    ),
                )
            if extra_bytes > 0 and max_bytes > 0 and extra_bytes > max_bytes:
                raise HTTPException(
                    status_code=403,
                    detail=f"Размер архива превышает лимит облачного хранилища тарифа ({max_bytes // (1024 * 1024)} МБ).",
                )
            return
        max_proj = auth.get_plan_max_projects(user.plan)
        if len(owned) >= max_proj:
            raise HTTPException(
                status_code=403,
                detail=(
                    f"Достигнут лимит тарифа {user.plan.upper()} ({max_proj} личных проектов). "
                    "Перейдите на Solo Pro для расширения лимита."
                ),
            )

    def _oauth_cfg(provider: str) -> tuple[str, str]:
        p = provider.lower()
        if p == "github":
            return (
                os.getenv("GITHUB_OAUTH_CLIENT_ID", "").strip(),
                os.getenv("GITHUB_OAUTH_CLIENT_SECRET", "").strip(),
            )
        if p == "google":
            return (
                os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip(),
                os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip(),
            )
        return "", ""

    def _on_watched_change(project_id: str) -> None:
        try:
            rec = projects.get_project(project_id)
            cfg = watch_provider_cfg.get(project_id, {})
            prov = get_embedding_provider(
                provider=cfg.get("provider") or default_provider,
                model=cfg.get("model"),
                api_key=cfg.get("api_key"),
                base_url=cfg.get("base_url"),
            )
            jobs.start_job(rec, prov, force=False)
        except Exception:
            pass

    watcher = LocalFileWatcher(on_change=_on_watched_change)

    app = FastAPI(
        title="GraphRAG Code Analyzer",
        version=__version__,
        docs_url=None if is_cloud_mode else "/docs",
        redoc_url=None if is_cloud_mode else "/redoc",
        openapi_url=None if is_cloud_mode else "/openapi.json",
    )

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next: Any):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if is_cloud_mode:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path in {"/docs", "/redoc"}:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "img-src 'self' data: blob: https://fastapi.tiangolo.com; "
                "frame-ancestors 'none'; base-uri 'self'"
            )
        else:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' https://cdn.paddle.com; "
                "style-src 'self' 'unsafe-inline' https://cdn.paddle.com; "
                "img-src 'self' data: blob:; "
                "connect-src 'self' https://*.paddle.com; "
                "frame-src 'self' https://*.paddle.com; "
                "frame-ancestors 'none'; "
                "base-uri 'self'; form-action 'self'"
            )
        return response

    @app.get("/api/sentinel/status")
    def api_sentinel_status(request: Request) -> dict[str, Any]:
        user = _current_user(request)
        plan = user.plan if user else "free"
        quotas = auth.get_cloud_quotas(plan) if hasattr(auth, "get_cloud_quotas") else {"max_spaces": 0, "max_storage_bytes": 0, "webhook_rpm": 0}
        findings = [
            sentinel.check_plan_quota_sync(
                plan,
                max_spaces=int(quotas.get("max_spaces", 0)),
                max_storage_bytes=int(quotas.get("max_storage_bytes", 0)),
                webhook_rpm=int(quotas.get("webhook_rpm", 0)),
                user_id=user.id if user else "",
            ),
            sentinel.check_clock_skew(),
        ]
        return sentinel.evaluate_all(findings, dry_run=not is_cloud_mode)

    @app.get("/api/health")
    def api_health(request: Request) -> dict[str, Any]:
        oid = _owner_id(request)
        active = projects.get_active(owner_id=oid)
        store = SQLiteIndexStore(active.db_file)
        graph = store.load_graph()
        return {
            "status": "ok",
            "version": __version__,
            "project_id": active.id,
            "repo_path": "" if is_cloud_mode else active.repo_path,
            "repo_name": active.name,
            "source_type": active.source_type,
            "watching": watcher.is_watching(active.id),
            "db_path": "" if is_cloud_mode else active.db_path,
            "default_provider": default_provider,
            "meta": store.get_meta(),
            "summary": summarize_graph(graph),
            "latest_job": jobs.latest_for_project(active.id),
        }

    @app.get("/api/models")
    def api_models() -> dict[str, Any]:
        return {"models": [asdict(m) for m in list_models()]}

    @app.get("/api/providers/health")
    def api_providers_health(request: Request, probe: bool = Query(default=False)) -> dict[str, Any]:
        _check_rate_limit(chat_limiter, "provider_health", request)
        from graphrag_analyzer.config import AppConfig
        from graphrag_analyzer.providers.gemini import get_cached_gemini_model

        cfg = AppConfig.from_env()
        cached_llm = get_cached_gemini_model(cfg.llm_model)
        active_llm = cached_llm or cfg.llm_model
        providers_status: list[dict[str, Any]] = [
            {
                "id": "gemini_llm",
                "kind": "llm",
                "configured": bool(cfg.gemini_api_key),
                "requested_model": cfg.llm_model,
                "active_model": active_llm,
                "fallback_active": bool(cached_llm and cached_llm != cfg.llm_model),
            },
            {
                "id": "gemini_embedding",
                "kind": "embedding",
                "configured": bool(cfg.gemini_api_key),
                "model": cfg.embedding_model,
            },
            {
                "id": "cohere",
                "kind": "embedding",
                "configured": bool(os.getenv("COHERE_API_KEY", "").strip()),
                "model": "embed-v4.0",
            },
            {
                "id": "voyage",
                "kind": "embedding",
                "configured": bool(os.getenv("VOYAGE_API_KEY", "").strip()),
                "model": "voyage-code-3",
            },
            {
                "id": "jina",
                "kind": "embedding",
                "configured": bool(os.getenv("JINA_API_KEY", "").strip()),
                "model": "jina-embeddings-v3",
            },
            {
                "id": "ollama",
                "kind": "local",
                "configured": True,
                "base_url": cfg.ollama_base_url,
            },
        ]
        if probe and cfg.gemini_api_key and not is_cloud_mode:
            try:
                llm = get_llm_provider("gemini", model=cfg.llm_model, api_key=cfg.gemini_api_key)
                llm.generate("OK")
                providers_status[0]["live_status"] = "ok"
                providers_status[0]["active_model"] = llm.model_key.split(":", 1)[-1]
            except Exception as exc:
                providers_status[0]["live_status"] = f"error:{type(exc).__name__}"
        return {"providers": providers_status}

    # ── Stage 5.2: Auth & Billing Foundation ─────────────────────────────

    @app.get("/api/auth/me")
    def api_auth_me(request: Request) -> dict[str, Any]:
        user = _current_user(request)
        quota = None
        if user is not None:
            owned = [p for p in projects.list_projects(owner_id=user.id) if p.get("owner_id") == user.id]
            quota = auth.get_quota_status(user.id, user.plan, len(owned))
        return {
            "authenticated": user is not None,
            "user": user.to_public_dict() if user is not None else None,
            "quota": quota,
        }

    @app.post("/api/auth/register")
    def api_auth_register(req: RegisterRequest, request: Request, response: Response) -> dict[str, Any]:
        _check_rate_limit(auth_limiter, "auth", request)
        try:
            user, token = auth.register(req.email, req.password, req.display_name, accept_terms=req.accept_terms)
        except AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            secure=is_cloud_mode,
            max_age=14 * 24 * 3600,
        )
        vcode = auth.issue_verification_code(user.id)
        email_sent = _send_verification_email(user.email, vcode)
        out: dict[str, Any] = {
            "user": user.to_public_dict(),
            "verification_required": True,
            "email_sent": email_sent,
        }
        if not is_cloud_mode and not email_sent:
            out["dev_verification_code"] = vcode
        return out

    def _send_email(to_email: str, subject: str, text: str) -> bool:
        resend_key = os.getenv("RESEND_API_KEY", "").strip()
        from_addr = (
            os.getenv("RESEND_FROM_EMAIL", "").strip()
            or os.getenv("EMAIL_FROM", "").strip()
            or "GraphRAG <noreply@graphrag.app>"
        )
        if not resend_key or not to_email:
            return False
        try:
            resp = httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {resend_key}", "Content-Type": "application/json"},
                json={
                    "from": from_addr,
                    "to": [to_email],
                    "subject": subject,
                    "text": text,
                },
                timeout=6.0,
            )
            return resp.status_code in (200, 201)
        except httpx.HTTPError:
            return False

    def _send_verification_email(to_email: str, code: str) -> bool:
        return _send_email(
            to_email=to_email,
            subject=f"GraphRAG verification code: {code}",
            text=f"Your 6-digit GraphRAG verification code is: {code}\nValid for 15 minutes.",
        )

    @app.post("/api/auth/verify-email")
    def api_auth_verify_email(req: VerifyEmailRequest, request: Request) -> dict[str, Any]:
        _check_rate_limit(auth_limiter, "auth", request)
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Войдите в аккаунт для подтверждения email.")
        try:
            auth.verify_email_code(user.id, req.code)
        except AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        refreshed = _current_user(request)
        return {"ok": True, "user": refreshed.to_public_dict() if refreshed else user.to_public_dict()}

    @app.post("/api/auth/resend-code")
    def api_auth_resend_code(request: Request) -> dict[str, Any]:
        _check_rate_limit(auth_limiter, "auth", request)
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Войдите в аккаунт.")
        vcode = auth.issue_verification_code(user.id)
        email_sent = _send_verification_email(user.email, vcode)
        out: dict[str, Any] = {"ok": True, "email_sent": email_sent}
        if not is_cloud_mode and not email_sent:
            out["dev_verification_code"] = vcode
        return out

    @app.post("/api/auth/login")
    def api_auth_login(req: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
        _check_rate_limit(auth_limiter, "auth", request)
        try:
            user, token = auth.login(req.email, req.password)
        except AuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            secure=is_cloud_mode,
            max_age=14 * 24 * 3600,
        )
        return {"user": user.to_public_dict()}

    @app.get("/api/auth/oauth/providers")
    def api_oauth_providers() -> dict[str, Any]:
        gh_id, gh_sec = _oauth_cfg("github")
        g_id, g_sec = _oauth_cfg("google")
        return {
            "providers": [
                {"id": "github", "name": "GitHub", "configured": bool(gh_id and gh_sec)},
                {"id": "google", "name": "Google", "configured": bool(g_id and g_sec)},
            ]
        }

    @app.get("/api/auth/oauth/{provider}/start")
    def api_oauth_start(provider: str, request: Request) -> RedirectResponse:
        _check_rate_limit(auth_limiter, "oauth", request)
        prov = provider.lower()
        if prov not in ("github", "google"):
            raise HTTPException(status_code=404, detail=f"Неизвестный OAuth-провайдер: {provider}")
        client_id, client_secret = _oauth_cfg(prov)
        if not client_id or not client_secret:
            env_prefix = "GITHUB_OAUTH" if prov == "github" else "GOOGLE_OAUTH"
            raise HTTPException(
                status_code=503,
                detail=(
                    f"Вход через {prov.title()} пока не настроен на сервере. "
                    f"Добавьте {env_prefix}_CLIENT_ID и {env_prefix}_CLIENT_SECRET в .env."
                ),
            )

        state = auth.create_oauth_state(prov)
        callback_url = _oauth_callback_url(request, prov)
        if prov == "github":
            qs = urlencode(
                {
                    "client_id": client_id,
                    "redirect_uri": callback_url,
                    "scope": "read:user user:email",
                    "state": state,
                }
            )
            return RedirectResponse(url=f"https://github.com/login/oauth/authorize?{qs}", status_code=302)

        qs = urlencode(
            {
                "client_id": client_id,
                "redirect_uri": callback_url,
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
                "access_type": "online",
                "prompt": "select_account",
            }
        )
        return RedirectResponse(url=f"https://accounts.google.com/o/oauth2/v2/auth?{qs}", status_code=302)

    @app.get("/api/auth/oauth/{provider}/callback")
    def api_oauth_callback(
        provider: str,
        request: Request,
        code: str = Query(default=""),
        state: str = Query(default=""),
    ) -> RedirectResponse:
        prov = provider.lower()
        if prov not in ("github", "google"):
            raise HTTPException(status_code=404, detail="Unknown OAuth provider.")
        if not code or not auth.consume_oauth_state(state, prov):
            raise HTTPException(status_code=400, detail="Недействительный или истёкший OAuth state.")
        client_id, client_secret = _oauth_cfg(prov)
        if not client_id or not client_secret:
            raise HTTPException(status_code=503, detail="OAuth credentials not configured.")

        callback_url = _oauth_callback_url(request, prov)
        try:
            with httpx.Client(timeout=10.0) as client:
                if prov == "github":
                    tok_resp = client.post(
                        "https://github.com/login/oauth/access_token",
                        data={
                            "client_id": client_id,
                            "client_secret": client_secret,
                            "code": code,
                            "redirect_uri": callback_url,
                        },
                        headers={"Accept": "application/json"},
                    )
                    access_token = tok_resp.json().get("access_token", "")
                    if not access_token:
                        raise AuthError("GitHub не вернул access_token.")
                    gh_headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
                    profile = client.get("https://api.github.com/user", headers=gh_headers).json()
                    email = str(profile.get("email") or "")
                    if not email:
                        emails = client.get("https://api.github.com/user/emails", headers=gh_headers).json()
                        if isinstance(emails, list):
                            primary = next((e for e in emails if e.get("primary") and e.get("verified")), None)
                            fallback = next((e for e in emails if e.get("verified")), None)
                            picked = primary or fallback
                            if picked:
                                email = str(picked.get("email") or "")
                    sub = str(profile.get("id") or "")
                    name = str(profile.get("name") or profile.get("login") or "")
                else:
                    tok_resp = client.post(
                        "https://oauth2.googleapis.com/token",
                        data={
                            "client_id": client_id,
                            "client_secret": client_secret,
                            "code": code,
                            "redirect_uri": callback_url,
                            "grant_type": "authorization_code",
                        },
                    )
                    access_token = tok_resp.json().get("access_token", "")
                    if not access_token:
                        raise AuthError("Google не вернул access_token.")
                    profile = client.get(
                        "https://openidconnect.googleapis.com/v1/userinfo",
                        headers={"Authorization": f"Bearer {access_token}"},
                    ).json()
                    sub = str(profile.get("sub") or "")
                    email = str(profile.get("email") or "")
                    if not profile.get("email_verified"):
                        raise AuthError("Email в Google-аккаунте не подтверждён.")
                    name = str(profile.get("name") or "")

            _, session_token = auth.oauth_login_or_create(prov, sub, email, name)
        except (AuthError, httpx.HTTPError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"Ошибка OAuth ({prov}): {exc}") from exc

        redir = RedirectResponse(url="/", status_code=302)
        redir.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=session_token,
            httponly=True,
            samesite="lax",
            secure=is_cloud_mode,
            max_age=14 * 24 * 3600,
        )
        return redir

    @app.post("/api/auth/logout")
    def api_auth_logout(request: Request, response: Response) -> dict[str, Any]:
        auth.logout(request.cookies.get(SESSION_COOKIE_NAME))
        response.delete_cookie(key=SESSION_COOKIE_NAME)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Clear-Site-Data"] = '"cookies", "storage"'
        return {"ok": True}

    @app.patch("/api/auth/profile")
    def api_auth_update_profile(req: ProfileUpdateRequest, request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        try:
            updated = auth.update_display_name(user.id, req.display_name)
        except AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "user": updated.to_public_dict()}

    @app.post("/api/auth/change-password")
    def api_auth_change_password(req: ChangePasswordRequest, request: Request) -> dict[str, Any]:
        _check_rate_limit(auth_limiter, "auth", request)
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        try:
            auth.change_password(
                user.id,
                req.current_password,
                req.new_password,
                keep_token=request.cookies.get(SESSION_COOKIE_NAME),
            )
        except AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "message": "Пароль обновлён. Остальные сессии завершены."}

    @app.get("/api/auth/methods")
    def api_auth_methods(request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        return auth.get_auth_methods(user.id)

    @app.delete("/api/auth/oauth/{provider}")
    def api_auth_unlink_oauth(provider: str, request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        try:
            return {"ok": True, "methods": auth.unlink_oauth_provider(user.id, provider)}
        except AuthConflictError as exc:
            raise HTTPException(
                status_code=409,
                detail="Нельзя отвязать единственный способ входа. Задайте пароль или привяжите второй OAuth-провайдер.",
            ) from exc
        except AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/auth/delete-account")
    def api_auth_delete_account(req: DeleteAccountRequest, request: Request, response: Response) -> dict[str, Any]:
        _check_rate_limit(auth_limiter, "auth", request)
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        try:
            auth.revoke_licenses_and_downgrade(user.email)
            auth.delete_account(user.id, req.confirm_email)
        except AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        from graphrag_analyzer.security_gate import append_audit_event

        append_audit_event(
            resolved_ws / "audit.jsonl",
            "account_deleted_gdpr",
            {"user_id": user.id, "plan": user.plan, "sub_mode": req.cancel_subscription_mode},
        )
        response.delete_cookie(key=SESSION_COOKIE_NAME)
        response.headers["Cache-Control"] = "no-store"
        return {"ok": True}

    # ── Stage 15.46: Sudo, Sessions, Preferences, PAT, BYOK Verify & GDPR ──

    @app.get("/api/auth/sudo")
    def api_auth_sudo_status(request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        return auth.get_sudo_status(request.cookies.get(SESSION_COOKIE_NAME))

    @app.post("/api/auth/sudo/verify")
    def api_auth_sudo_verify(req: SudoVerifyRequest, request: Request) -> dict[str, Any]:
        _check_rate_limit(auth_limiter, "auth", request)
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        try:
            return auth.verify_sudo(request.cookies.get(SESSION_COOKIE_NAME), user.id, password=req.password, code=req.code)
        except AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/auth/sudo/exit")
    def api_auth_sudo_exit(request: Request) -> dict[str, Any]:
        auth.clear_sudo(request.cookies.get(SESSION_COOKIE_NAME))
        return {"sudo_active": False}

    @app.get("/api/auth/sessions")
    def api_auth_sessions(request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        return {"sessions": auth.list_sessions(user.id, request.cookies.get(SESSION_COOKIE_NAME))}

    @app.delete("/api/auth/sessions/{session_id}")
    def api_auth_revoke_session(session_id: str, request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        ok = auth.revoke_session(user.id, session_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Сессия не найдена.")
        return {"ok": True}

    @app.post("/api/auth/sessions/revoke-others")
    def api_auth_revoke_other_sessions(request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        sudo = auth.get_sudo_status(request.cookies.get(SESSION_COOKIE_NAME))
        if not sudo.get("sudo_active"):
            raise HTTPException(
                status_code=403,
                detail="Сначала подтвердите доступ паролем в разделе «Безопасность и сессии» (15 мин).",
            )
        revoked = auth.revoke_other_sessions(user.id, request.cookies.get(SESSION_COOKIE_NAME))
        return {"ok": True, "revoked": revoked}

    @app.get("/api/auth/preferences")
    def api_auth_get_prefs(request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        return auth.get_preferences(user.id)

    @app.patch("/api/auth/preferences")
    def api_auth_patch_prefs(req: PreferencesUpdateRequest, request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        return auth.update_preferences(
            user.id,
            cost_cap_80_email=req.cost_cap_80_email,
            marketing_opt_in=req.marketing_opt_in,
            telemetry_opt_in=req.telemetry_opt_in,
        )

    @app.get("/api/auth/tokens")
    def api_auth_list_tokens(request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        return {"tokens": auth.list_personal_tokens(user.id)}

    @app.post("/api/auth/tokens")
    def api_auth_create_token(req: CreatePatRequest, request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        try:
            return auth.create_personal_token(
                user.id,
                name=req.name,
                scopes=req.scopes,
                ttl_days=req.ttl_days,
                project_scope=req.project_scope,
                kind=req.kind,
            )
        except AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/auth/tokens/{token_id}")
    def api_auth_revoke_token(token_id: str, request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        if not auth.revoke_personal_token(user.id, token_id):
            raise HTTPException(status_code=404, detail="Токен не найден.")
        return {"ok": True}

    @app.post("/api/auth/tokens/revoke-all")
    def api_auth_revoke_all_tokens(request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        sudo = auth.get_sudo_status(request.cookies.get(SESSION_COOKIE_NAME))
        if not sudo.get("sudo_active"):
            raise HTTPException(
                status_code=403,
                detail="Сначала подтвердите доступ паролем в разделе «Безопасность и сессии» (15 мин).",
            )
        return {"ok": True, "revoked": auth.revoke_all_personal_tokens(user.id)}

    @app.post("/api/providers/verify")
    def api_providers_verify(req: VerifyByokRequest, request: Request) -> dict[str, Any]:
        clean_key = (req.api_key or "").strip().strip('"').strip("'")
        _enforce_byok_access(request, clean_key)
        prov = (req.provider or "gemini").strip().lower()
        if prov == "ollama":
            return {"ok": True, "provider": prov, "error_code": "", "message": "Ollama работает локально без API-ключа."}
        if not clean_key:
            raise HTTPException(status_code=400, detail="Укажите API-ключ.")

        # Check sk-ant- BEFORE sk-
        detected = "custom"
        if clean_key.startswith("sk-ant-"):
            detected = "anthropic"
        elif clean_key.startswith("sk-"):
            detected = "openai"
        elif clean_key.startswith("AIza"):
            detected = "gemini"
        elif clean_key.startswith("pa-"):
            detected = "voyage"
        elif clean_key.startswith("jina_"):
            detected = "jina"

        expected_prefixes = {"gemini": "AIza", "openai": "sk-", "voyage": "pa-", "jina": "jina_"}
        exp_pref = expected_prefixes.get(prov)
        if exp_pref and not clean_key.startswith(exp_pref):
            return {
                "ok": False,
                "provider": prov,
                "detected": detected,
                "error_code": "bad_prefix",
                "expected_prefix": exp_pref,
                "message": f"Ожидается ключ с префиксом {exp_pref} для {prov}.",
            }
        min_len = 10 if prov == "openai-compat" else 20
        if len(clean_key) < min_len:
            return {
                "ok": False,
                "provider": prov,
                "detected": detected,
                "error_code": "too_short",
                "min_len": min_len,
                "message": f"Ключ слишком короткий (минимум {min_len} символов).",
            }
        return {
            "ok": True,
            "provider": prov,
            "detected": detected,
            "error_code": "",
            "message": "Формат ключа корректен.",
        }

    @app.get("/api/billing/customer-portal")
    def api_billing_customer_portal(request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        paddle_key = os.getenv("PADDLE_API_KEY", "").strip()
        if not paddle_key:
            return {
                "configured": False,
                "url": "",
                "message": "Customer Portal Paddle будет доступен после подключения боевого PADDLE_API_KEY.",
            }
        return {
            "configured": True,
            "url": "https://customer-portal.paddle.com/",
            "message": "Портал управления подпиской и инвойсами Paddle готов.",
        }

    @app.get("/api/auth/gdpr-export")
    def api_auth_gdpr_export(request: Request) -> Response:
        import io
        import zipfile
        from datetime import UTC, datetime

        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Требуется вход в аккаунт.")
        data = auth.build_gdpr_export_data(user.id)
        projs = [
            {"id": p.get("id"), "name": p.get("name"), "source_type": p.get("source_type")}
            for p in projects.list_projects(owner_id=user.id)
            if p.get("owner_id") == user.id
        ]
        audit_file = resolved_ws / "audit.jsonl"
        audit_lines = []
        if audit_file.is_file():
            for line in audit_file.read_text(encoding="utf-8", errors="replace").splitlines()[-100:]:
                if user.id in line:
                    audit_lines.append(line)

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("account.json", json.dumps(data["account"], ensure_ascii=False, indent=2))
            zf.writestr("billing_summary.json", json.dumps(data["billing_summary"], ensure_ascii=False, indent=2))
            zf.writestr("workspaces_and_clients.json", json.dumps({"projects": projs}, ensure_ascii=False, indent=2))
            zf.writestr("security_audit_excerpt.jsonl", "\n".join(audit_lines))
            zf.writestr(
                "README_GDPR_ART15.txt",
                "GraphRAG Code Analyzer — GDPR Art. 15 & Art. 20 Data Export.\n"
                "Password hashes, session IDs, OAuth refresh tokens, raw BYOK keys, and source code are excluded.\n",
            )
        date_str = datetime.now(UTC).strftime("%Y-%m-%d")
        fname = f"graphrag-export-{user.id}-{date_str}.zip"
        return Response(
            content=buf.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{fname}"',
                "Cache-Control": "no-store",
            },
        )

    def _send_password_reset_email(to_email: str, code: str) -> bool:
        return _send_email(
            to_email=to_email,
            subject="Сброс пароля GraphRAG Code Analyzer",
            text=(
                f"Ваш одноразовый код для сброса пароля: {code}\n\n"
                "Код действует 15 минут. Если вы не запрашивали сброс пароля, просто проигнорируйте это письмо."
            ),
        )

    @app.post("/api/auth/forgot-password")
    def api_auth_forgot_password(req: ForgotPasswordRequest, request: Request) -> dict[str, Any]:
        _check_rate_limit(auth_limiter, "auth", request)
        try:
            code = auth.create_password_reset_code(req.email)
        except AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        email_sent = _send_password_reset_email(req.email.strip().lower(), code) if code else False
        out: dict[str, Any] = {
            "ok": True,
            "email_sent": email_sent,
            "message": "Если аккаунт существует, 6-значный код сброса отправлен на почту.",
        }
        if code and not is_cloud_mode and not email_sent:
            out["dev_reset_code"] = code
        return out

    @app.post("/api/auth/reset-password")
    def api_auth_reset_password(req: ResetPasswordRequest, request: Request) -> dict[str, Any]:
        _check_rate_limit(auth_limiter, "auth", request)
        try:
            auth.confirm_password_reset(req.email, req.code, req.new_password)
        except AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "message": "Пароль успешно обновлён. Теперь можно войти с новым паролем."}

    @app.post("/api/license/verify")
    def api_license_verify(req: LicenseVerifyRequest, request: Request) -> dict[str, Any]:
        _check_rate_limit(auth_limiter, "auth", request)
        user = _current_user(request)
        try:
            res = auth.verify_and_activate_license(
                req.license_key,
                user_id=user.id if user is not None else None,
            )
        except AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return res

    @app.get("/api/billing/plans")
    def api_billing_plans() -> dict[str, Any]:
        return {"plans": auth.list_plans()}

    @app.post("/api/billing/checkout-preview")
    def api_billing_checkout_preview(req: CheckoutPreviewRequest, request: Request) -> dict[str, Any]:
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Для оформления подписки необходимо войти в аккаунт.")
        if is_cloud_mode and not user.email_verified:
            raise HTTPException(status_code=403, detail="Подтвердите email (6-значным кодом) перед оформлением подписки.")
        norm_plan = normalize_plan_id(req.plan_id)
        valid_ids = {p["id"] for p in auth.list_plans()}
        if norm_plan not in valid_ids:
            raise HTTPException(status_code=400, detail=f"Неизвестный тариф: {req.plan_id}")
        paddle_token = os.getenv("PADDLE_CLIENT_TOKEN", "").strip()
        paddle_env = os.getenv("PADDLE_ENV", "sandbox").strip().lower()
        if norm_plan == "solo_pro":
            price_id = (
                os.getenv("PADDLE_PRICE_ID_SOLO_PRO")
                or os.getenv("PADDLE_PRICE_ID_PRO")
                or os.getenv("PADDLE_PRICE_PRO")
                or os.getenv("PADDLE_PRICE_ID_LOCAL")
                or ""
            ).strip()
        elif norm_plan == "cloud_freelance":
            price_id = (
                os.getenv("PADDLE_PRICE_ID_CLOUD_FREELANCE")
                or os.getenv("PADDLE_PRICE_ID_SCALE")
                or os.getenv("PADDLE_PRICE_SCALE")
                or ""
            ).strip()
        elif norm_plan == "small_team":
            price_id = (os.getenv("PADDLE_PRICE_ID_SMALL_TEAM") or "").strip()
        else:
            price_id = ""
        configured = bool(paddle_token and price_id)
        return {
            "status": "paddle_ready" if configured else "payment_gateway_pending",
            "provider": "paddle",
            "environment": "production" if paddle_env == "production" else "sandbox",
            "client_token": paddle_token or None,
            "payment_methods": ["apple_pay", "google_pay", "card"],
            "plan_id": norm_plan,
            "price_id": price_id or None,
            "user_email": user.email,
            "message": (
                "Paddle Checkout готов (Apple Pay / Google Pay / Visa / Mastercard)."
                if configured
                else "Paddle Billing подключён на бэкенде. Добавьте PADDLE_CLIENT_TOKEN, PADDLE_PRICE_ID_SOLO_PRO / PADDLE_PRICE_ID_CLOUD_FREELANCE и PADDLE_WEBHOOK_SECRET в .env."
            ),
        }

    @app.post("/api/billing/paddle/webhook")
    async def api_paddle_webhook(request: Request) -> dict[str, Any]:
        secret = os.getenv("PADDLE_WEBHOOK_SECRET", "").strip()
        if not secret:
            raise HTTPException(status_code=503, detail="PADDLE_WEBHOOK_SECRET not configured.")
        raw_body = await request.body()
        sig_header = request.headers.get("paddle-signature", "")
        parts = dict(p.split("=", 1) for p in sig_header.split(";") if "=" in p)
        ts = parts.get("ts", "")
        h1 = parts.get("h1", "")
        if not ts or not h1:
            raise HTTPException(status_code=401, detail="Missing Paddle-Signature.")
        try:
            ts_int = int(ts)
        except ValueError as exc:
            raise HTTPException(status_code=401, detail="Invalid Paddle-Signature timestamp.") from exc
        if abs(time.time() - ts_int) > 600:
            raise HTTPException(status_code=401, detail="Expired Paddle-Signature timestamp.")
        raw_text = raw_body.decode("utf-8", errors="replace")
        expected = hmac.new(secret.encode(), f"{ts}:{raw_text}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, h1):
            raise HTTPException(status_code=401, detail="Invalid Paddle-Signature.")

        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON payload.") from exc
        event_id = str(payload.get("event_id") or "")
        event_type = str(payload.get("event_type", ""))
        if event_id and not auth.claim_webhook_event(event_id, event_type):
            return {"ok": True, "duplicate": True, "event_type": event_type}

        data = payload.get("data") or {}
        custom = data.get("custom_data") or {}
        target_id = str(custom.get("user_id") or "")
        target_email = str(custom.get("user_email") or "")
        target = target_id or target_email
        tx_id = str(data.get("transaction_id") or data.get("id") or "")
        cust_id = str(data.get("customer_id") or "")
        plan_id = normalize_plan_id(custom.get("plan_id") or "solo_pro")

        if event_type == "transaction.completed":
            auth.record_billing_transaction(
                transaction_id=tx_id,
                customer_id=cust_id,
                user_id=target_id,
                email=target_email,
                plan_id=plan_id,
            )
            if str(custom.get("product") or "").lower() == "local":
                email_for_key = target_email or (target if "@" in target else "")
                if email_for_key:
                    lic_key = auth.generate_license_key(email=email_for_key, plan=plan_id)
                    auth.verify_and_activate_license(lic_key, user_id=target_id or None)
                    _send_email(
                        to_email=email_for_key,
                        subject="Your GraphRAG Local License Key",
                        text=(
                            f"Thank you for purchasing GraphRAG ({plan_id})!\n\n"
                            f"Your license key:\n{lic_key}\n\n"
                            f"Activate it in the Web UI or via POST /api/license/verify."
                        ),
                    )
            elif target:
                auth.set_user_plan(target, plan_id)
        elif event_type in ("subscription.activated", "subscription.updated") and target:
            auth.record_billing_transaction(
                transaction_id=tx_id,
                customer_id=cust_id,
                user_id=target_id,
                email=target_email,
                plan_id=plan_id,
            )
            auth.set_user_plan(target, plan_id)
        elif event_type in ("subscription.canceled", "subscription.past_due"):
            owners = [x for x in (target_id, target_email) if x]
            if not owners:
                owners = auth.resolve_transaction_owner(transaction_id=tx_id, customer_id=cust_id)
            for oid in owners:
                auth.set_user_plan(oid, "free")
        elif (
            event_type == "transaction.refunded"
            or (
                event_type in ("adjustment.created", "adjustment.updated")
                and str(data.get("action") or "").lower() in ("refund", "chargeback", "credit", "reversal")
            )
        ):
            owners: list[str] = []
            for cand in (target_id, target_email):
                if cand and cand not in owners:
                    owners.append(cand)
            if not owners:
                owners = auth.resolve_transaction_owner(transaction_id=tx_id, customer_id=cust_id)
            revoked_count = 0
            for oid in owners:
                revoked_count += auth.revoke_licenses_and_downgrade(oid)
            return {"ok": True, "event_type": event_type, "downgraded": bool(owners), "revoked_licenses": revoked_count}
        return {"ok": True, "event_type": event_type}

    def _enforce_byok_access(request: Request, api_key: str | None) -> None:
        if not api_key or not is_cloud_mode:
            return
        user = _current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Для использования своего API-ключа войдите в аккаунт (Solo Pro / Cloud & Freelance).")
        if not auth.can_use_byok(user.plan):
            raise HTTPException(
                status_code=403,
                detail="Подключение собственных API-ключей (BYOK) доступно начиная с тарифа Solo Pro ($15/мес).",
            )

    @app.post("/api/providers/detect")
    def api_detect_provider(req: ProviderDetectRequest, request: Request) -> dict[str, Any]:
        _check_rate_limit(chat_limiter, "detect", request)
        _enforce_byok_access(request, req.api_key)
        safe_base = _validate_base_url(req.base_url)
        return discover_provider_models(api_key=req.api_key, base_url=safe_base)

    # ── Stage 5.3: Site AI Support Widget Gateway ─────────────────────────

    @app.get("/api/support/info")
    def api_support_info(lang: str = "ru") -> dict[str, Any]:
        return support.get_info(lang=lang)

    @app.post("/api/support/chat")
    async def api_support_chat(request: Request) -> dict[str, Any]:
        _check_rate_limit(chat_limiter, "support", request)
        _enforce_body_limit(request, 10 * 1024 * 1024)
        user = _current_user(request)
        uid = user.id if user is not None else "guest"
        content_type = request.headers.get("content-type", "").lower()
        attachments: list[SupportAttachment] = []
        lang = "ru"

        try:
            if "multipart/form-data" in content_type:
                body = await request.body()
                raw_msg = (
                    f"Content-Type: {request.headers.get('content-type', '')}\r\n"
                    "MIME-Version: 1.0\r\n\r\n"
                ).encode("latin-1") + body
                msg = BytesParser(policy=policy.default).parsebytes(raw_msg)
                message = ""
                session_id = "graphrag-web"
                for part in msg.iter_parts():
                    field_name = part.get_param("name", header="content-disposition")
                    part_filename = part.get_filename()
                    payload = part.get_payload(decode=True)
                    raw_bytes = payload if isinstance(payload, bytes) else b""
                    if part_filename or field_name in ("file", "files"):
                        if raw_bytes:
                            attachments.append(
                                validate_support_attachment(
                                    filename=part_filename or "attachment.txt",
                                    data=raw_bytes,
                                    content_type=part.get_content_type() or "",
                                )
                            )
                    elif field_name == "message":
                        message = raw_bytes.decode("utf-8", errors="replace").strip()
                    elif field_name == "session_id":
                        session_id = raw_bytes.decode("utf-8", errors="replace").strip() or "graphrag-web"
                    elif field_name == "lang":
                        lang = raw_bytes.decode("utf-8", errors="replace").strip() or "ru"
            else:
                data = await request.json()
                req = SupportChatRequest(**data)
                message = req.message
                session_id = req.session_id
                lang = req.lang or "ru"

            return support.answer(
                message,
                session_id=session_id,
                user_id=uid,
                attachments=attachments,
                lang=lang,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ── Sprint 4A: Project Management & Background Jobs ───────────────────

    @app.get("/api/projects")
    def api_list_projects(request: Request) -> dict[str, Any]:
        oid = _owner_id(request)
        active = projects.get_active(owner_id=oid)
        items = projects.list_projects(owner_id=oid)
        for item in items:
            item["watching"] = watcher.is_watching(item["id"])
        return {"active_id": active.id, "projects": items}

    @app.get("/api/system/ides")
    def api_system_ides() -> dict[str, Any]:
        if is_cloud_mode:
            return {"ides": []}
        from graphrag_analyzer.web.ide_integration import detect_installed_ides

        return {"ides": detect_installed_ides()}

    @app.post("/api/system/open-in-ide")
    def api_open_in_ide(req: OpenInIdeRequest, request: Request) -> dict[str, Any]:
        if is_cloud_mode:
            raise HTTPException(status_code=403, detail="Open-in-IDE is only available locally.")
        from graphrag_analyzer.web.ide_integration import open_in_ide

        active = projects.get_active(owner_id=_owner_id(request))
        try:
            return open_in_ide(
                repo_root=active.repo_dir,
                rel_path=req.file_path,
                line=req.line,
                preferred_ide=req.preferred_ide,
                override_exe=req.override_exe,
            )
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/system/pick-folder")
    def api_pick_folder() -> dict[str, Any]:
        if is_cloud_mode:
            raise HTTPException(
                status_code=403,
                detail="Системный проводник недоступен в облачном режиме.",
            )
        try:
            if sys.platform == "win32":
                ps_cmd = (
                    "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                    "Add-Type -TypeDefinition 'using System.Runtime.InteropServices; "
                    "public static class DpiFix { "
                    "[DllImport(\"shcore.dll\")] public static extern int SetProcessDpiAwareness(int v); "
                    "[DllImport(\"user32.dll\")] public static extern bool SetProcessDPIAware(); }' -ErrorAction SilentlyContinue; "
                    "try { [DpiFix]::SetProcessDpiAwareness(2) | Out-Null } catch { try { [DpiFix]::SetProcessDPIAware() | Out-Null } catch {} }; "
                    "Add-Type -AssemblyName System.Windows.Forms; "
                    "[System.Windows.Forms.Application]::EnableVisualStyles(); "
                    "$d = New-Object System.Windows.Forms.OpenFileDialog; "
                    "$d.Title = 'Выберите папку проекта для GraphRAG'; "
                    "$d.ValidateNames = $false; "
                    "$d.CheckFileExists = $false; "
                    "$d.CheckPathExists = $true; "
                    "$d.FileName = 'Выбор папки'; "
                    "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { "
                    "$p = Split-Path -Parent $d.FileName; "
                    "if (Test-Path -LiteralPath $p -PathType Container) { Write-Output $p } }"
                )
                proc = subprocess.run(
                    ["powershell", "-NoProfile", "-STA", "-Command", ps_cmd],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=120,
                    check=False,
                )
            elif sys.platform == "darwin":
                proc = subprocess.run(
                    [
                        "osascript",
                        "-e",
                        'POSIX path of (choose folder with prompt "Select project folder for GraphRAG")',
                    ],
                    capture_output=True,
                    text=True,
                    timeout=120,
                    check=False,
                )
            else:
                proc = subprocess.run(
                    ["zenity", "--file-selection", "--directory", "--title=Select project folder"],
                    capture_output=True,
                    text=True,
                    timeout=120,
                    check=False,
                )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise HTTPException(status_code=500, detail=f"Не удалось открыть проводник: {exc}") from exc
        if proc.returncode != 0 and sys.platform != "win32":
            # Zenity/osascript returns non-zero when user cancels
            return {"path": "", "cancelled": True}
        if proc.returncode != 0:
            raise HTTPException(status_code=500, detail="Системный диалог выбора папки недоступен.")
        picked = (proc.stdout or "").strip()
        return {"path": picked, "cancelled": not bool(picked)}

    @app.post("/api/projects/local")
    def api_add_local_project(req: LocalProjectRequest, request: Request) -> dict[str, Any]:
        if is_cloud_mode:
            raise HTTPException(
                status_code=403,
                detail="Подключение локальных папок сервера отключено в облачном режиме (GRAPHRAG_CLOUD_MODE=1). Используйте GitHub URL или ZIP.",
            )
        _enforce_project_quota(request)
        try:
            rec = projects.add_local_project(req.path, name=req.name, owner_id=_owner_id(request))
            prov = get_embedding_provider(
                provider=req.provider or default_provider,
                model=req.model,
                api_key=req.api_key,
                base_url=req.base_url,
            )
            job = jobs.start_job(rec, prov, force=False, parse_mode=req.parse_mode)
            if req.watch:
                watch_provider_cfg[rec.id] = {
                    "provider": req.provider or default_provider,
                    "model": req.model,
                    "api_key": req.api_key,
                    "base_url": req.base_url,
                }
                projects.set_watching(rec.id, True)
                watcher.watch(rec.id, rec.repo_dir)
            return {"project": asdict(rec), "job_id": job.job_id, "job": asdict(job)}
        except (ProjectError, ProviderError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/projects/github")
    def api_add_git_project(req: GitProjectRequest, request: Request) -> dict[str, Any]:
        _check_rate_limit(project_limiter, "projects", request)
        _enforce_project_quota(request)
        safe_base_url = _validate_base_url(req.base_url)
        try:
            prov = get_embedding_provider(
                provider=req.provider or default_provider,
                model=req.model,
                api_key=req.api_key,
                base_url=safe_base_url,
            )
            rec = projects.add_git_project(req.url, name=req.name, owner_id=_owner_id(request))
            job = jobs.start_job(rec, prov, force=False, parse_mode=req.parse_mode)
            return {"project": asdict(rec), "job_id": job.job_id, "job": asdict(job)}
        except (ProjectError, ProviderError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/projects/zip")
    async def api_add_zip_project(request: Request) -> dict[str, Any]:
        _check_rate_limit(project_limiter, "projects", request)
        _enforce_body_limit(request, 55 * 1024 * 1024)
        _enforce_project_quota(request)
        try:
            filename, zip_bytes, fields = await _parse_zip_upload(request)
            safe_base_url = _validate_base_url(fields.get("base_url") or None)
            prov = get_embedding_provider(
                provider=fields.get("provider") or default_provider,
                model=fields.get("model") or None,
                api_key=fields.get("api_key") or None,
                base_url=safe_base_url,
            )
            rec = projects.add_zip_project(
                filename,
                zip_bytes,
                name=fields.get("name") or None,
                owner_id=_owner_id(request),
            )
            job = jobs.start_job(rec, prov, force=False, parse_mode=fields.get("parse_mode") or "auto")
            return {"project": asdict(rec), "job_id": job.job_id, "job": asdict(job)}
        except (ProjectError, ProviderError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/projects/{project_id}/activate")
    def api_activate_project(project_id: str, request: Request) -> dict[str, Any]:
        _require_cloud_user(request)
        try:
            rec = projects.set_active(project_id, owner_id=_owner_id(request))
            return {"project": asdict(rec), "latest_job": jobs.latest_for_project(rec.id)}
        except ProjectError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/projects/{project_id}/watch")
    def api_toggle_watch(project_id: str, req: WatchRequest, request: Request) -> dict[str, Any]:
        if is_cloud_mode:
            raise HTTPException(status_code=403, detail="Локальный File Watcher отключён в облачном режиме.")
        try:
            rec = projects.set_watching(project_id, req.enabled, owner_id=_owner_id(request))
            if req.enabled:
                watch_provider_cfg[rec.id] = {
                    "provider": req.provider or default_provider,
                    "model": req.model,
                    "api_key": req.api_key,
                    "base_url": _validate_base_url(req.base_url),
                }
                watcher.watch(rec.id, rec.repo_dir)
            else:
                watcher.unwatch(rec.id)
            return {"project_id": rec.id, "watching": watcher.is_watching(rec.id)}
        except ProjectError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/projects/{project_id}/mcp-config")
    def api_project_mcp_config(
        project_id: str,
        request: Request,
        provider: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        try:
            return projects.build_mcp_config(
                project_id=project_id,
                provider=provider or default_provider,
                model=model,
                owner_id=_owner_id(request),
                portable=is_cloud_mode,
            )
        except ProjectError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/projects/{project_id}/mcp-install")
    def api_project_mcp_install(
        project_id: str,
        req: McpInstallRequest,
        request: Request,
    ) -> dict[str, Any]:
        if is_cloud_mode:
            raise HTTPException(
                status_code=403,
                detail="Авто-установка в локальную IDE доступна только при локальном запуске.",
            )
        try:
            return projects.install_mcp_for_ide(
                project_id=project_id,
                ide=req.ide,
                provider=req.provider or default_provider,
                model=req.model,
                owner_id=_owner_id(request),
            )
        except ProjectError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/projects/{project_id}/mcp-verify")
    def api_project_mcp_verify(
        project_id: str,
        req: McpInstallRequest,
        request: Request,
    ) -> dict[str, Any]:
        if is_cloud_mode:
            raise HTTPException(
                status_code=403,
                detail="Проверка локальной IDE доступна только при локальном запуске.",
            )
        try:
            return projects.verify_mcp_connection(
                project_id=project_id,
                ide=req.ide,
                owner_id=_owner_id(request),
            )
        except ProjectError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/jobs/{job_id}")
    def api_get_job(job_id: str, request: Request) -> dict[str, Any]:
        job = jobs.get_job(job_id, owner_id=_owner_id(request))
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        return job

    @app.get("/api/jobs/{job_id}/stream")
    async def api_stream_job(job_id: str, request: Request) -> StreamingResponse:
        if jobs.get_job(job_id, owner_id=_owner_id(request)) is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        return StreamingResponse(
            jobs.stream_job(job_id),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # ── Graph, Node, Index & Query Endpoints (Per-Owner Active Project) ───

    @app.get("/api/graph")
    def api_graph(
        request: Request,
        top_n: int = Query(default=120, ge=0, le=5000),
        include_ids: str | None = Query(default=None),
        lang: str = Query(default="ru"),
    ) -> dict[str, Any]:
        active = projects.get_active(owner_id=_owner_id(request))
        store = SQLiteIndexStore(active.db_file)
        graph = store.load_graph()
        total_nodes_unfiltered = graph.number_of_nodes()
        total_edges_unfiltered = graph.number_of_edges()

        pinned_ids = {s.strip() for s in (include_ids or "").split(",") if s.strip()}

        all_nodes = []
        for nid, attrs in graph.nodes(data=True):
            attrs_dict = dict(attrs)
            htitle, hsummary = humanize_node(attrs_dict, lang=lang)
            all_nodes.append(
                {
                    "id": str(nid),
                    "name": str(attrs.get("name", "")),
                    "qualified_name": str(attrs.get("qualified_name", "")),
                    "human_title": htitle,
                    "human_summary": hsummary,
                    "entity_type": str(attrs.get("entity_type", "unknown")),
                    "file_path": str(attrs.get("file_path", "")),
                    "parent_class": str(attrs.get("parent_class", "")),
                    "lineno": int(attrs.get("lineno", 0)),
                    "pagerank": round(float(attrs.get("pagerank", 0.0)), 6),
                }
            )

        if top_n > 0 and len(all_nodes) > top_n:
            all_nodes.sort(key=lambda n: (-n["pagerank"], n["id"]))
            visible_nodes = all_nodes[:top_n]
            visible_ids = {n["id"] for n in visible_nodes}
            if pinned_ids:
                for nd in all_nodes[top_n:]:
                    if nd["id"] in pinned_ids and nd["id"] not in visible_ids:
                        visible_nodes.append(nd)
                        visible_ids.add(nd["id"])
        else:
            visible_nodes = all_nodes
            visible_ids = {n["id"] for n in visible_nodes}

        edges = [
            {
                "source": str(u),
                "target": str(v),
                "edge_type": str(attrs.get("edge_type", "unknown")),
                "confidence": str(attrs.get("confidence", "exact")),
            }
            for u, v, attrs in graph.edges(data=True)
            if str(u) in visible_ids and str(v) in visible_ids
        ]

        return {
            "project_id": active.id,
            "repo_name": active.name,
            "summary": summarize_graph(graph),
            "top_n": top_n,
            "total_nodes_unfiltered": total_nodes_unfiltered,
            "total_edges_unfiltered": total_edges_unfiltered,
            "nodes": visible_nodes,
            "edges": edges,
        }

    @app.get("/api/brief")
    def api_project_brief(request: Request, lang: str = Query(default="ru")) -> dict[str, Any]:
        active = projects.get_active(owner_id=_owner_id(request))
        return build_project_brief(db_path=active.db_file, repo_name=active.name, lang=lang)

    @app.get("/api/health-report")
    def api_health_report(request: Request, lang: str = Query(default="ru")) -> dict[str, Any]:
        active = projects.get_active(owner_id=_owner_id(request))
        return analyze_architecture_health(db_path=active.db_file, repo_dir=active.repo_dir, lang=lang)

    @app.get("/api/diff-impact")
    def api_diff_impact(
        request: Request,
        ref: str = Query(default="HEAD"),
        depth: int = Query(default=2, ge=1, le=4),
    ) -> dict[str, Any]:
        active = projects.get_active(owner_id=_owner_id(request))
        return analyze_git_diff_impact(db_path=active.db_file, repo_dir=active.repo_dir, ref=ref, depth=depth)

    @app.get("/api/pr-review")
    def api_pr_review(
        request: Request,
        ref: str = Query(default="HEAD~1"),
        lang: str = Query(default="en"),
        depth: int = Query(default=3, ge=1, le=5),
    ) -> dict[str, Any]:
        _check_rate_limit(chat_limiter, "pr_review", request)
        active = projects.get_active(owner_id=_owner_id(request))
        return build_pr_review_report(
            db_path=active.db_file,
            repo_dir=active.repo_dir,
            base_ref=ref,
            lang=lang,
            depth=depth,
        )

    @app.get("/api/audit/report")
    def api_audit_report(request: Request, lang: str = Query(default="ru")) -> dict[str, Any]:
        active = projects.get_active(owner_id=_owner_id(request))
        return run_static_and_graph_audit(db_path=active.db_file, repo_dir=active.repo_dir, lang=lang)

    @app.post("/api/audit/deep")
    def api_audit_deep(req: DeepAuditRequest, request: Request) -> dict[str, Any]:
        _enforce_byok_access(request, req.api_key)
        user = _current_user(request)
        if user is not None:
            try:
                auth.consume_ai_audit_quota(user.id, user.plan)
            except AuthError as exc:
                raise HTTPException(status_code=402, detail=str(exc)) from exc
        active = projects.get_active(owner_id=_owner_id(request))
        safe_base = _validate_base_url(req.base_url)
        llm_prov = None
        if req.llm_provider or req.api_key:
            try:
                llm_prov = get_llm_provider(
                    provider=req.llm_provider,
                    model=req.llm_model,
                    api_key=req.api_key,
                    base_url=safe_base,
                )
            except ProviderError:
                llm_prov = None
        return run_deep_llm_audit(db_path=active.db_file, repo_dir=active.repo_dir, llm=llm_prov, lang=req.lang)

    @app.post("/api/audit/ignore")
    def api_audit_ignore(req: IgnoreRuleRequest, request: Request) -> dict[str, Any]:
        _require_cloud_user(request)
        _check_rate_limit(project_limiter, "audit_ignore", request)
        active = projects.get_active(owner_id=_owner_id(request))
        rules_path = add_ignored_rule(active.repo_dir, req.rule_id, req.node_id, req.reason)
        return {"ok": True, "rules_file": str(rules_path.name)}

    @app.get("/api/what-if")
    def api_what_if(
        request: Request,
        node_id: str = Query(..., min_length=1),
        depth: int = Query(default=3, ge=1, le=5),
    ) -> dict[str, Any]:
        _check_rate_limit(chat_limiter, "what_if", request)
        active = projects.get_active(owner_id=_owner_id(request))
        res = simulate_what_if_change(db_path=active.db_file, node_id=node_id, depth=depth)
        if not res.get("found"):
            raise HTTPException(status_code=404, detail=f"Node not found: {node_id}")
        return res

    @app.post("/api/generate-tests")
    def api_generate_tests(req: GenerateTestsRequest, request: Request) -> dict[str, Any]:
        _require_cloud_user(request)
        _check_rate_limit(chat_limiter, "gen_tests", request)
        _enforce_byok_access(request, req.api_key)
        active = projects.get_active(owner_id=_owner_id(request))
        safe_base = _validate_base_url(req.base_url)
        llm_prov = None
        if req.llm_provider or req.api_key:
            try:
                llm_prov = get_llm_provider(
                    provider=req.llm_provider,
                    model=req.llm_model,
                    api_key=req.api_key,
                    base_url=safe_base,
                )
            except ProviderError:
                llm_prov = None
        res = generate_unit_tests_for_node(db_path=active.db_file, node_id=req.node_id, llm=llm_prov, lang=req.lang)
        if not res.get("found"):
            raise HTTPException(status_code=404, detail=f"Node not found: {req.node_id}")
        return res

    @app.get("/api/export/mermaid")
    def api_export_mermaid(
        request: Request,
        lang: str = Query(default="ru"),
        max_nodes: int = Query(default=24, ge=4, le=60),
        mode: str = Query(default="human"),
    ) -> dict[str, Any]:
        active = projects.get_active(owner_id=_owner_id(request))
        return build_mermaid_diagram(
            db_path=active.db_file,
            repo_name=active.name,
            lang=lang,
            max_nodes=max_nodes,
            mode=mode,
        )

    @app.get("/api/diagram")
    def api_diagram_get(
        request: Request,
        diagram_type: str = Query(default="flowchart"),
        direction: str = Query(default="TD"),
        query: str = Query(default=""),
        lang: str = Query(default="ru"),
        mode: str = Query(default="human"),
        max_nodes: int = Query(default=18, ge=4, le=120),
        use_cache: bool = Query(default=True),
    ) -> dict[str, Any]:
        active = projects.get_active(owner_id=_owner_id(request))
        return build_diagram(
            db_path=active.db_file,
            repo_name=active.name,
            diagram_type=diagram_type,
            direction=direction,
            query=query,
            lang=lang,
            mode=mode,
            max_nodes=max_nodes,
            use_cache=use_cache,
        )

    @app.post("/api/diagram")
    def api_diagram_post(req: DiagramRequest, request: Request) -> dict[str, Any]:
        _check_rate_limit(chat_limiter, "diagram", request)
        active = projects.get_active(owner_id=_owner_id(request))
        safe_base_url = _validate_base_url(req.base_url)
        try:
            emb_prov = (
                get_embedding_provider(
                    provider=req.provider or default_provider,
                    model=req.model,
                    api_key=req.api_key,
                    base_url=safe_base_url,
                )
                if req.query.strip()
                else None
            )
            llm_prov = (
                get_llm_provider(
                    provider=req.llm_provider,
                    model=req.llm_model,
                    api_key=req.api_key,
                    base_url=safe_base_url,
                )
                if req.generate
                else None
            )
            return build_diagram(
                db_path=active.db_file,
                repo_name=active.name,
                diagram_type=req.diagram_type,
                direction=req.direction,
                query=req.query,
                lang=req.lang,
                mode=req.mode,
                max_nodes=req.max_nodes,
                provider=emb_prov,
                llm=llm_prov,
                use_cache=req.use_cache,
            )
        except (ProviderError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/export/llm-pack")
    def api_export_llm_pack(
        request: Request,
        lang: str = Query(default="ru"),
        max_nodes: int = Query(default=35, ge=5, le=120),
        exclude_tests: bool = Query(default=True),
    ) -> dict[str, Any]:
        active = projects.get_active(owner_id=_owner_id(request))
        return build_llm_context_pack(
            db_path=active.db_file,
            repo_name=active.name,
            lang=lang,
            max_nodes=max_nodes,
            exclude_tests=exclude_tests,
        )

    @app.get("/api/node")
    def api_node(
        request: Request,
        node_id: str = Query(..., min_length=1),
        depth: int = Query(default=2, ge=1, le=4),
        lang: str = Query(default="ru"),
    ) -> dict[str, Any]:
        active = projects.get_active(owner_id=_owner_id(request))
        details = get_node_details(active.db_file, node_id=node_id)
        if details is None:
            raise HTTPException(status_code=404, detail=f"Node not found: {node_id}")
        htitle, hsummary = humanize_node(details, lang=lang)
        details["human_title"] = htitle
        details["human_summary"] = hsummary
        impact = get_impact(active.db_file, symbol=node_id, depth=depth)
        return {"node": details, "impact": impact}

    @app.post("/api/index")
    def api_index(req: IndexRequest, request: Request) -> dict[str, Any]:
        _require_cloud_user(request)
        _check_rate_limit(project_limiter, "index", request)
        _enforce_byok_access(request, req.api_key)
        active = projects.get_active(owner_id=_owner_id(request))
        safe_base_url = _validate_base_url(req.base_url)
        try:
            prov = get_embedding_provider(
                provider=req.provider or default_provider,
                model=req.model,
                api_key=req.api_key,
                base_url=safe_base_url,
            )
            if req.async_mode:
                job = jobs.start_job(active, prov, force=req.force)
                return {"job_id": job.job_id, "job": asdict(job)}
            stats = index_repository(
                repo_path=active.repo_dir,
                db_path=active.db_file,
                provider=prov,
                force=req.force,
            )
            return asdict(stats)
        except ProviderError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/query")
    def api_query(req: QueryRequest, request: Request) -> dict[str, Any]:
        _check_rate_limit(chat_limiter, "query", request)
        _enforce_byok_access(request, req.api_key)
        active = projects.get_active(owner_id=_owner_id(request))
        safe_base_url = _validate_base_url(req.base_url)
        try:
            emb_prov = get_embedding_provider(
                provider=req.provider or default_provider,
                model=req.model,
                api_key=req.api_key,
                base_url=safe_base_url,
            )
            llm_prov = (
                get_llm_provider(
                    provider=req.llm_provider,
                    model=req.llm_model,
                    api_key=req.api_key,
                    base_url=safe_base_url,
                )
                if req.generate
                else None
            )
            res = query_repository(
                query=req.query,
                db_path=active.db_file,
                provider=emb_prov,
                llm=llm_prov,
                top_k_seeds=req.top_k_seeds,
                hops=req.hops,
                max_nodes=req.max_nodes,
                alpha_semantic=req.alpha,
            )
        except (ProviderError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        store = SQLiteIndexStore(active.db_file)
        graph = store.load_graph()
        seed_ids = [nid for nid, _ in res.seed_nodes]
        candidates = sorted(collect_graph_neighborhood(graph, seed_ids, hops=req.hops))
        total_code_chars = sum(len(str(a.get("code", ""))) for _, a in graph.nodes(data=True))
        compression_ratio = round(total_code_chars / max(1, res.context_chars), 2) if res.context_chars else 0.0
        savings_pct = (
            round((1.0 - res.context_chars / max(1, total_code_chars)) * 100.0, 1)
            if total_code_chars > 0 and res.context_chars > 0
            else 0.0
        )

        payload = asdict(res)
        payload["candidate_nodes"] = candidates
        payload["compression_ratio"] = compression_ratio
        payload["savings_pct"] = savings_pct
        return payload

    @app.post("/api/flow")
    def api_flow(req: FlowRequest, request: Request) -> dict[str, Any]:
        _check_rate_limit(chat_limiter, "flow", request)
        active = projects.get_active(owner_id=_owner_id(request))
        safe_base_url = _validate_base_url(req.base_url)
        try:
            emb_prov = get_embedding_provider(
                provider=req.provider or default_provider,
                model=req.model,
                api_key=req.api_key,
                base_url=safe_base_url,
            )
            llm_prov = (
                get_llm_provider(
                    provider=req.llm_provider,
                    model=req.llm_model,
                    api_key=req.api_key,
                    base_url=safe_base_url,
                )
                if req.generate
                else None
            )
            return synthesize_business_flow(
                query=req.query,
                db_path=active.db_file,
                provider=emb_prov,
                llm=llm_prov,
                lang=req.lang,
                hops=req.hops,
                max_nodes=req.max_nodes,
            )
        except (ProviderError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if SITE_DIR.is_dir():
        app.mount("/static/site", StaticFiles(directory=str(SITE_DIR)), name="static-site")
    if DESKTOP_UI_DIR.is_dir():
        app.mount("/static/desktop", StaticFiles(directory=str(DESKTOP_UI_DIR)), name="static-desktop")
    if SHARED_DIR.is_dir():
        app.mount("/static/shared", StaticFiles(directory=str(SHARED_DIR)), name="static-shared")

    @app.get("/desktop", include_in_schema=False)
    def serve_desktop_shell() -> FileResponse:
        desktop_html = DESKTOP_UI_DIR / "desktop.html"
        if not desktop_html.is_file():
            raise HTTPException(status_code=404, detail="desktop.html not found")
        return FileResponse(desktop_html, media_type="text/html")

    @app.get("/api/git/head")
    def api_git_head(request: Request) -> dict[str, Any]:
        active = projects.get_active(owner_id=_owner_id(request))
        repo_dir = Path(active.repo_dir)
        git_env = {
            **os.environ,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        }
        branch = "local"
        short_sha = ""
        dirty_files: list[str] = []
        if (repo_dir / ".git").exists():
            try:
                b_proc = subprocess.run(
                    ["git", "-c", "core.fsmonitor=false", "-c", "protocol.ext.allow=never", "rev-parse", "--abbrev-ref", "HEAD"],
                    cwd=str(repo_dir),
                    env=git_env,
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                )
                if b_proc.returncode == 0 and b_proc.stdout.strip():
                    branch = b_proc.stdout.strip()
                s_proc = subprocess.run(
                    ["git", "-c", "core.fsmonitor=false", "-c", "protocol.ext.allow=never", "rev-parse", "--short", "HEAD"],
                    cwd=str(repo_dir),
                    env=git_env,
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                )
                if s_proc.returncode == 0 and s_proc.stdout.strip():
                    short_sha = s_proc.stdout.strip()
                st_proc = subprocess.run(
                    ["git", "-c", "core.fsmonitor=false", "-c", "protocol.ext.allow=never", "status", "--porcelain"],
                    cwd=str(repo_dir),
                    env=git_env,
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                )
                if st_proc.returncode == 0 and st_proc.stdout:
                    for line in st_proc.stdout.splitlines():
                        if len(line) > 3:
                            fp = line[3:].strip().strip('"').replace("\\", "/")
                            if " -> " in fp:
                                fp = fp.split(" -> ", 1)[1].strip()
                            dirty_files.append(fp)
            except (OSError, subprocess.TimeoutExpired):
                pass
        return {"branch": branch, "short_sha": short_sha, "dirty_files": dirty_files[:200]}

    @app.get("/api/desktop/download/{os_name}")
    def api_desktop_download(os_name: str):
        key = os_name.strip().lower()
        bundle_root = Path(__file__).resolve().parents[3] / "desktop" / "src-tauri" / "target" / "release" / "bundle"
        patterns = {
            "windows": ("nsis/*.exe", "msi/*.msi"),
            "macos": ("dmg/*.dmg",),
            "linux": ("appimage/*.AppImage", "deb/*.deb"),
        }
        if key not in patterns:
            raise HTTPException(status_code=404, detail=f"Unsupported OS: {os_name}")
        for pat in patterns[key]:
            matches = sorted(bundle_root.glob(pat))
            if matches:
                target_file = matches[0]
                return FileResponse(
                    target_file,
                    filename=target_file.name,
                    media_type="application/octet-stream",
                )
        raise HTTPException(
            status_code=404,
            detail=f"Установщик для {key} ещё не собран на этом сервере. Используйте GitHub Actions (desktop-release.yml) или CLI ниже.",
        )

    @app.get("/favicon.ico", include_in_schema=False)
    def serve_favicon() -> FileResponse:
        fav = SHARED_DIR / "favicon.svg"
        if not fav.is_file():
            raise HTTPException(status_code=404, detail="favicon not found")
        return FileResponse(fav, media_type="image/svg+xml")

    def _render_legal_page(title: str, body_html: str) -> HTMLResponse:
        page = (
            "<!doctype html><html lang='en'><head><meta charset='utf-8'/>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'/>"
            f"<title>{title} — GraphRAG Code Analyzer</title>"
            "<style>body{margin:0;background:#0a0a0c;color:#f3efe6;font-family:system-ui,-apple-system,sans-serif;"
            "line-height:1.65;padding:48px 20px}main{max-width:780px;margin:0 auto}h1{color:#e6cfa0;font-weight:500}"
            "h2{color:#e6cfa0;font-size:18px;margin-top:28px}a{color:#e6cfa0}p,li{color:#c9c4b8}</style></head>"
            f"<body><main><p><a href='/'>← Back to GraphRAG</a></p><h1>{title}</h1>{body_html}</main></body></html>"
        )
        return HTMLResponse(content=page)

    @app.get("/terms", include_in_schema=False)
    def serve_terms() -> HTMLResponse:
        return _render_legal_page(
            "Terms of Service",
            "<p>Last updated: 2026. By using GraphRAG Code Analyzer you agree to these terms.</p>"
            "<h2>1. Service Description</h2><p>GraphRAG Code Analyzer provides static code & document graph analysis, "
            "architectural auditing, and MCP tooling via web and local CLI distributions.</p>"
            "<h2>2. Subscriptions & Billing</h2><p>Paid subscriptions (Solo Pro and Cloud &amp; Freelance) are processed "
            "by Paddle.com as our Merchant of Record. Subscriptions renew monthly unless cancelled prior to renewal.</p>"
            "<h2>3. Acceptable Use</h2><p>You must only analyze repositories and documents you own or are authorized "
            "to inspect. Automated abuse, SSRF probing, or credential harvesting is strictly prohibited.</p>"
            "<h2>4. Contact</h2><p>Questions: <a href='mailto:support@graphrag.app'>support@graphrag.app</a></p>",
        )

    @app.get("/privacy", include_in_schema=False)
    def serve_privacy() -> HTMLResponse:
        return _render_legal_page(
            "Privacy Policy",
            "<p>Last updated: 2026. We respect your code privacy and collect only minimal account data.</p>"
            "<h2>1. Data We Collect</h2><p>Account email, display name, hashed password (scrypt), and active subscription tier.</p>"
            "<h2>2. Your Code & API Keys</h2><p>In Local CLI mode your code never leaves your machine. "
            "User-supplied BYOK API keys are used per-request and are not written to server .env files.</p>"
            "<h2>3. Data Deletion</h2><p>Request complete account and workspace deletion at any time via "
            "<a href='mailto:support@graphrag.app'>support@graphrag.app</a>.</p>",
        )

    @app.get("/refund", include_in_schema=False)
    def serve_refund() -> HTMLResponse:
        return _render_legal_page(
            "Refund Policy",
            "<p>Last updated: 2026. All payments are processed by Paddle.com.</p>"
            "<h2>14-Day Money-Back Guarantee</h2>"
            "<p>If you are not satisfied with GraphRAG Solo Pro or Cloud &amp; Freelance, contact "
            "<a href='mailto:support@graphrag.app'>support@graphrag.app</a> within 14 days of purchase for a full refund, "
            "no questions asked.</p>"
            "<h2>Cancellation</h2><p>Monthly subscriptions can be cancelled anytime from your billing receipt or account panel.</p>",
        )

    @app.get("/")
    @app.get("/settings/profile", include_in_schema=False)
    def serve_index() -> FileResponse:
        index_html = SITE_DIR / "index.html"
        if not index_html.is_file():
            raise HTTPException(status_code=404, detail="Web UI index.html not found.")
        return FileResponse(index_html)

    return app
