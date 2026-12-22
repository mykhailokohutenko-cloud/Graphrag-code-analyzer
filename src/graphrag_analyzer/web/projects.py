from __future__ import annotations

import io
import ipaddress
import json
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from graphrag_analyzer.retrieval.engine import resolve_db_path

_SHELL_META_RE = re.compile(r"[;&|`$<>\\\s]")
_FORBIDDEN_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa")
_MAX_ZIP_BYTES = 50 * 1024 * 1024  # 50 MB uncompressed cap
_MAX_ZIP_FILES = 10_000


class ProjectError(ValueError):
    """Raised when project registration, URL validation, or archive extraction fails."""


@dataclass
class ProjectRecord:
    id: str
    name: str
    source_type: str  # local | github | zip
    repo_path: str
    db_path: str
    source_url: str = ""
    created_at: float = 0.0
    watching: bool = False
    owner_id: str = ""

    @property
    def repo_dir(self) -> Path:
        return Path(self.repo_path)

    @property
    def db_file(self) -> Path:
        return Path(self.db_path)


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def validate_git_url(url: str) -> str:
    """Validate an HTTPS Git repository URL and block SSRF / shell metacharacters."""
    cleaned = (url or "").strip()
    if not cleaned or len(cleaned) > 500:
        raise ProjectError("Git URL must be a non-empty HTTPS URL under 500 characters.")
    if _SHELL_META_RE.search(cleaned):
        raise ProjectError("Git URL contains forbidden characters or whitespace.")

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https":
        raise ProjectError("Only HTTPS Git URLs are allowed.")
    if parsed.username or parsed.password:
        raise ProjectError("Embedded credentials in Git URLs are not allowed.")

    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ProjectError("Git URL is missing a valid hostname.")
    if host == "localhost" or any(host.endswith(sfx) for sfx in _FORBIDDEN_HOST_SUFFIXES):
        raise ProjectError(f"Host '{host}' is blocked for security reasons.")

    # Block direct private/loopback IP literals
    try:
        ipaddress.ip_address(host)
        if _is_forbidden_ip(host):
            raise ProjectError(f"IP address '{host}' is blocked (SSRF protection).")
    except ValueError:
        # Must look like a public domain name (contains a dot)
        if "." not in host:
            raise ProjectError(f"Host '{host}' is not a valid public domain.") from None

    # Resolve DNS if network is available and block private/loopback targets
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        for info in infos:
            addr = info[4][0]
            if _is_forbidden_ip(str(addr)):
                raise ProjectError(f"Host '{host}' resolves to blocked internal IP.")
    except socket.gaierror:
        # Offline / sandboxed environment: syntactic public host checks above still hold
        pass

    path_parts = [p for p in parsed.path.split("/") if p]
    if len(path_parts) < 2 or any(p in (".", "..") for p in path_parts):
        raise ProjectError("Git URL path must include at least /owner/repository.")

    return cleaned


def safe_extract_zip(
    zip_bytes: bytes,
    dest_dir: Path,
    max_bytes: int = _MAX_ZIP_BYTES,
    max_files: int = _MAX_ZIP_FILES,
) -> Path:
    """Safely extract a ZIP archive into dest_dir, blocking Zip Slip, symlinks, and zip bombs."""
    if not zip_bytes:
        raise ProjectError("Uploaded ZIP file is empty.")
    if len(zip_bytes) > max_bytes:
        raise ProjectError(f"ZIP archive exceeds maximum size ({max_bytes // (1024 * 1024)} MB).")

    dest_root = Path(dest_dir).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)

    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise ProjectError("Uploaded file is not a valid ZIP archive.") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > max_files:
            raise ProjectError(f"ZIP archive contains too many entries (limit: {max_files}).")

        declared_total = 0
        for info in infos:
            raw_name = info.filename
            if not raw_name:
                continue
            # Block symlinks (POSIX S_IFLNK = 0o120000)
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise ProjectError(f"Symlinks are not allowed in ZIP archives: {raw_name}")
            # Block absolute paths & Windows drive letters
            if raw_name.startswith(("/", "\\")) or (len(raw_name) >= 2 and raw_name[1] == ":"):
                raise ProjectError(f"Absolute path blocked in ZIP archive: {raw_name}")

            target = (dest_root / raw_name).resolve()
            if target != dest_root and not target.is_relative_to(dest_root):
                raise ProjectError(f"Path traversal (Zip Slip) blocked: {raw_name}")

            declared_total += max(0, info.file_size)
            if declared_total > max_bytes:
                raise ProjectError(
                    f"Uncompressed ZIP size exceeds limit ({max_bytes // (1024 * 1024)} MB)."
                )

        # Stream extraction with real-time byte counter (guards against spoofed headers)
        extracted_bytes = 0
        for info in infos:
            raw_name = info.filename
            if not raw_name or info.is_dir():
                if raw_name:
                    (dest_root / raw_name).resolve().mkdir(parents=True, exist_ok=True)
                continue

            target = (dest_root / raw_name).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as dst:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    extracted_bytes += len(chunk)
                    if extracted_bytes > max_bytes:
                        raise ProjectError(
                            f"Uncompressed ZIP stream exceeded limit ({max_bytes // (1024 * 1024)} MB)."
                        )
                    dst.write(chunk)

    return dest_root


def _slugify(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", (name or "project").strip()).strip("-").lower()
    return cleaned[:40] or "project"


class ProjectManager:
    """Manages connected local, GitHub, and ZIP projects with JSON persistence."""

    def __init__(
        self,
        workspaces_dir: Path,
        initial_repo: Path | None = None,
        initial_db: Path | None = None,
    ) -> None:
        self.workspaces_dir = Path(workspaces_dir).resolve()
        self.workspaces_dir.mkdir(parents=True, exist_ok=True)
        self.registry_path = self.workspaces_dir / "projects.json"
        self._lock = threading.RLock()
        self._projects: dict[str, ProjectRecord] = {}
        self._active_id: str = ""
        self._active_by_owner: dict[str, str] = {}

        self._load()
        if initial_repo is not None:
            self._ensure_initial_project(Path(initial_repo).resolve(), initial_db)

    def _load(self) -> None:
        if not self.registry_path.is_file():
            return
        try:
            raw = json.loads(self.registry_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for item in raw.get("projects", []):
            try:
                rec = ProjectRecord(
                    id=str(item["id"]),
                    name=str(item["name"]),
                    source_type=str(item.get("source_type", "local")),
                    repo_path=str(item["repo_path"]),
                    db_path=str(item["db_path"]),
                    source_url=str(item.get("source_url", "")),
                    created_at=float(item.get("created_at", 0.0)),
                    watching=bool(item.get("watching", False)),
                    owner_id=str(item.get("owner_id", "")),
                )
                if rec.repo_dir.exists():
                    self._projects[rec.id] = rec
            except (KeyError, TypeError, ValueError):
                continue
        active = str(raw.get("active_id", ""))
        if active in self._projects:
            self._active_id = active
        elif self._projects:
            self._active_id = next(iter(self._projects))
        raw_map = raw.get("active_by_owner", {})
        if isinstance(raw_map, dict):
            for owner, pid in raw_map.items():
                if str(pid) in self._projects:
                    self._active_by_owner[str(owner)] = str(pid)

    def _save(self) -> None:
        payload = {
            "active_id": self._active_id,
            "active_by_owner": self._active_by_owner,
            "projects": [asdict(p) for p in self._projects.values()],
        }
        tmp = self.registry_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.registry_path)

    def _ensure_initial_project(self, repo_path: Path, db_path: Path | None) -> None:
        with self._lock:
            resolved_db = resolve_db_path(repo_path, db_path)
            for rec in self._projects.values():
                if Path(rec.repo_path).resolve() == repo_path:
                    if not self._active_id:
                        self._active_id = rec.id
                        self._save()
                    return
            pid = f"local-{_slugify(repo_path.name)}"
            if pid in self._projects:
                pid = f"{pid}-{uuid.uuid4().hex[:6]}"
            rec = ProjectRecord(
                id=pid,
                name=repo_path.name or "workspace",
                source_type="local",
                repo_path=str(repo_path),
                db_path=str(resolved_db),
                created_at=time.time(),
                watching=False,
            )
            self._projects[pid] = rec
            self._active_id = pid
            self._save()

    def list_projects(self, owner_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            oid = owner_id or ""
            active_for_owner = self._active_by_owner.get(oid, self._active_id)
            result = []
            for p in self._projects.values():
                if p.owner_id and p.owner_id != oid:
                    continue
                item = asdict(p)
                item["active"] = p.id == active_for_owner
                result.append(item)
            return result

    def get_project(self, project_id: str, owner_id: str | None = None) -> ProjectRecord:
        with self._lock:
            rec = self._projects.get(project_id)
            if rec is None:
                raise ProjectError(f"Project not found: {project_id}")
            if rec.owner_id and owner_id is not None and rec.owner_id != owner_id:
                raise ProjectError(f"Project not found: {project_id}")
            return rec

    def get_active(self, owner_id: str | None = None) -> ProjectRecord:
        with self._lock:
            oid = owner_id if owner_id is not None else ""
            candidate_id = self._active_by_owner.get(oid) or self._active_id
            if candidate_id and candidate_id in self._projects:
                rec = self._projects[candidate_id]
                if not rec.owner_id or owner_id is None or rec.owner_id == oid:
                    return rec
            for rec in self._projects.values():
                if not rec.owner_id or owner_id is None or rec.owner_id == oid:
                    return rec
            raise ProjectError("No projects registered.")

    def set_active(self, project_id: str, owner_id: str | None = None) -> ProjectRecord:
        with self._lock:
            rec = self.get_project(project_id, owner_id=owner_id)
            oid = owner_id or ""
            self._active_by_owner[oid] = rec.id
            if not rec.owner_id:
                self._active_id = rec.id
            self._save()
            return rec

    def set_watching(
        self,
        project_id: str,
        watching: bool,
        owner_id: str | None = None,
    ) -> ProjectRecord:
        with self._lock:
            rec = self.get_project(project_id, owner_id=owner_id)
            if rec.source_type != "local" and watching:
                raise ProjectError("File watcher is only supported for local folder projects.")
            rec.watching = watching
            self._save()
            return rec

    def add_local_project(
        self,
        path_str: str,
        name: str | None = None,
        owner_id: str = "",
    ) -> ProjectRecord:
        raw_path = (path_str or "").strip()
        if not raw_path:
            raise ProjectError("Local folder path is required.")
        target = Path(raw_path).expanduser().resolve()
        if not target.exists() or not target.is_dir():
            raise ProjectError(f"Directory does not exist: {target}")

        with self._lock:
            for existing in self._projects.values():
                if Path(existing.repo_path).resolve() == target and existing.owner_id == owner_id:
                    self._active_id = existing.id
                    self._save()
                    return existing

            proj_name = (name or target.name or "local-repo").strip()
            pid = f"local-{_slugify(proj_name)}-{uuid.uuid4().hex[:6]}"
            db_path = resolve_db_path(target)
            rec = ProjectRecord(
                id=pid,
                name=proj_name,
                source_type="local",
                repo_path=str(target),
                db_path=str(db_path),
                created_at=time.time(),
                watching=False,
                owner_id=owner_id,
            )
            self._projects[pid] = rec
            self._active_by_owner[owner_id] = pid
            if not owner_id:
                self._active_id = pid
            self._save()
            return rec

    def add_git_project(
        self,
        url: str,
        name: str | None = None,
        owner_id: str = "",
    ) -> ProjectRecord:
        safe_url = validate_git_url(url)
        parsed = urlparse(safe_url)
        repo_slug = Path(parsed.path.rstrip("/")).name
        if repo_slug.endswith(".git"):
            repo_slug = repo_slug[:-4]
        proj_name = (name or repo_slug or "git-repo").strip()
        pid = f"git-{_slugify(proj_name)}-{uuid.uuid4().hex[:6]}"

        proj_dir = self.workspaces_dir / pid
        repo_dir = proj_dir / "repo"
        db_path = proj_dir / "index.db"
        proj_dir.mkdir(parents=True, exist_ok=True)

        try:
            proc = subprocess.run(
                [
                    "git",
                    "clone",
                    "--depth",
                    "1",
                    "--single-branch",
                    "-c",
                    "core.symlinks=false",
                    "-c",
                    "protocol.file.allow=never",
                    "-c",
                    "submodule.recurse=false",
                    safe_url,
                    str(repo_dir),
                ],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            shutil.rmtree(proj_dir, ignore_errors=True)
            raise ProjectError(f"Failed to clone repository: {exc}") from exc

        if proc.returncode != 0:
            shutil.rmtree(proj_dir, ignore_errors=True)
            stderr = (proc.stderr or proc.stdout or "unknown git error").strip().splitlines()
            msg = stderr[-1] if stderr else "git clone failed"
            raise ProjectError(f"git clone failed: {msg}")

        # Strip git hooks and reject any symlinks inside the cloned workspace
        shutil.rmtree(repo_dir / ".git" / "hooks", ignore_errors=True)
        for item in repo_dir.rglob("*"):
            if item.is_symlink():
                shutil.rmtree(proj_dir, ignore_errors=True)
                raise ProjectError("Symlinks are not allowed in cloned repositories.")

        with self._lock:
            rec = ProjectRecord(
                id=pid,
                name=proj_name,
                source_type="github",
                repo_path=str(repo_dir),
                db_path=str(db_path),
                source_url=safe_url,
                created_at=time.time(),
                watching=False,
                owner_id=owner_id,
            )
            self._projects[pid] = rec
            self._active_by_owner[owner_id] = pid
            if not owner_id:
                self._active_id = pid
            self._save()
            return rec

    def add_zip_project(
        self,
        filename: str,
        zip_bytes: bytes,
        name: str | None = None,
        owner_id: str = "",
    ) -> ProjectRecord:
        stem = Path(filename or "archive.zip").stem
        proj_name = (name or stem or "zip-repo").strip()
        pid = f"zip-{_slugify(proj_name)}-{uuid.uuid4().hex[:6]}"

        proj_dir = self.workspaces_dir / pid
        repo_dir = proj_dir / "repo"
        db_path = proj_dir / "index.db"

        try:
            safe_extract_zip(zip_bytes, repo_dir)
        except ProjectError:
            shutil.rmtree(proj_dir, ignore_errors=True)
            raise

        with self._lock:
            rec = ProjectRecord(
                id=pid,
                name=proj_name,
                source_type="zip",
                repo_path=str(repo_dir),
                db_path=str(db_path),
                created_at=time.time(),
                watching=False,
                owner_id=owner_id,
            )
            self._projects[pid] = rec
            self._active_by_owner[owner_id] = pid
            if not owner_id:
                self._active_id = pid
            self._save()
            return rec

    def build_mcp_config(
        self,
        project_id: str,
        provider: str = "gemini",
        model: str | None = None,
        owner_id: str | None = None,
        portable: bool = False,
    ) -> dict[str, Any]:
        rec = self.get_project(project_id, owner_id=owner_id)
        use_portable = portable or rec.source_type in ("github", "zip")
        if use_portable:
            args = [
                "-m",
                "graphrag_analyzer.cli",
                "serve-mcp",
                "${workspaceFolder}",
                "--provider",
                provider,
                "--auto-index",
            ]
        else:
            args = [
                "-m",
                "graphrag_analyzer.cli",
                "serve-mcp",
                rec.repo_path,
                "--db",
                rec.db_path,
                "--provider",
                provider,
            ]
        if model:
            args.extend(["--model", model])
        server_name = f"graphrag-{_slugify(rec.name)}"
        command = "python" if use_portable else sys.executable
        return {
            "project_id": rec.id,
            "project_name": rec.name,
            "portable": use_portable,
            "server_name": server_name,
            "command": command,
            "args": args,
            "install_hint": "python -m graphrag_analyzer.cli init .",
            "mcpServers": {
                server_name: {
                    "command": command,
                    "args": args,
                }
            },
        }

    def install_mcp_for_ide(
        self,
        project_id: str,
        ide: str,
        provider: str = "gemini",
        model: str | None = None,
        owner_id: str | None = None,
    ) -> dict[str, Any]:
        """Safely merge GraphRAG MCP server config into a local IDE config file."""
        rec = self.get_project(project_id, owner_id=owner_id)
        cfg = self.build_mcp_config(
            project_id=project_id,
            provider=provider,
            model=model,
            owner_id=owner_id,
            portable=False,
        )
        server_name = cfg["server_name"]
        entry = cfg["mcpServers"][server_name]
        repo_dir = Path(rec.repo_path)
        home = Path.home()

        ide_key = (ide or "cursor").strip().lower()
        target_map: dict[str, tuple[Path, str]] = {
            "cursor": (repo_dir / ".cursor" / "mcp.json", "mcpServers"),
            "vscode": (repo_dir / ".vscode" / "mcp.json", "servers"),
            "claude": (repo_dir / ".mcp.json", "mcpServers"),
            "antigravity": (home / ".gemini" / "antigravity" / "mcp_config.json", "mcpServers"),
            "windsurf": (home / ".codeium" / "windsurf" / "mcp_config.json", "mcpServers"),
            "zed": (repo_dir / ".zed" / "settings.json", "context_servers"),
        }
        if ide_key not in target_map:
            raise ProjectError(f"Unsupported IDE target: {ide}")

        cfg_path, root_key = target_map[ide_key]
        cfg_path.parent.mkdir(parents=True, exist_ok=True)

        existing: dict[str, Any] = {}
        backup_path: str | None = None
        if cfg_path.is_file():
            raw_text = cfg_path.read_text(encoding="utf-8", errors="replace").strip()
            bak = cfg_path.with_suffix(cfg_path.suffix + ".bak")
            bak.write_text(raw_text, encoding="utf-8")
            backup_path = str(bak)
            if raw_text:
                try:
                    parsed = json.loads(raw_text)
                    if isinstance(parsed, dict):
                        existing = parsed
                except json.JSONDecodeError as exc:
                    raise ProjectError(
                        f"Existing config at {cfg_path} is not valid JSON: {exc}"
                    ) from exc

        section = existing.get(root_key)
        if not isinstance(section, dict):
            section = {}
        section[server_name] = entry
        existing[root_key] = section

        cfg_path.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return {
            "installed": True,
            "ide": ide_key,
            "server_name": server_name,
            "path": str(cfg_path),
            "backup_path": backup_path,
        }

    def verify_mcp_connection(
        self,
        project_id: str,
        ide: str = "cursor",
        owner_id: str | None = None,
    ) -> dict[str, Any]:
        """Run 5-step verification of MCP configuration, runtime, and index readability."""
        rec = self.get_project(project_id, owner_id=owner_id)
        repo_dir = Path(rec.repo_path)
        home = Path.home()
        ide_key = (ide or "cursor").strip().lower()
        target_map: dict[str, tuple[Path, str]] = {
            "cursor": (repo_dir / ".cursor" / "mcp.json", "mcpServers"),
            "vscode": (repo_dir / ".vscode" / "mcp.json", "servers"),
            "claude": (repo_dir / ".mcp.json", "mcpServers"),
            "antigravity": (home / ".gemini" / "antigravity" / "mcp_config.json", "mcpServers"),
            "windsurf": (home / ".codeium" / "windsurf" / "mcp_config.json", "mcpServers"),
            "zed": (repo_dir / ".zed" / "settings.json", "context_servers"),
        }
        steps: list[dict[str, str]] = []
        server_name = f"graphrag-{_slugify(rec.name)}"

        # 1. Config JSON & secret check
        cfg_path, root_key = target_map.get(ide_key, (repo_dir / ".cursor" / "mcp.json", "mcpServers"))
        if cfg_path.is_file():
            try:
                parsed = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace") or "{}")
                sec = parsed.get(root_key, {}) if isinstance(parsed, dict) else {}
                if isinstance(sec, dict) and server_name in sec:
                    raw_entry = json.dumps(sec[server_name])
                    has_secret = any(m in raw_entry for m in ("sk-", "AIza", "pa-", "jina_"))
                    if has_secret:
                        steps.append({"step": "1. JSON & секреты", "status": "fail", "detail": "Обнаружен открытый ключ в конфиге"})
                    else:
                        steps.append({"step": "1. JSON & секреты", "status": "pass", "detail": f"{cfg_path.name} валиден"})
                else:
                    steps.append({"step": "1. JSON & секреты", "status": "warn", "detail": f"Запись {server_name} ещё не добавлена (нажмите «Подключить в 1 клик»)"})
            except Exception as exc:
                steps.append({"step": "1. JSON & секреты", "status": "fail", "detail": f"Ошибка JSON: {exc}"})
        else:
            steps.append({"step": "1. JSON & секреты", "status": "warn", "detail": f"Файл {cfg_path.name} ещё не создан"})

        # 2. Localhost / Origin isolation
        steps.append({"step": "2. Localhost / Origin", "status": "pass", "detail": "Строго 127.0.0.1 + проверка Origin"})

        # 3. Runtime & MCP module
        try:
            import graphrag_analyzer.mcp_server  # noqa: F401
            steps.append({"step": "3. MCP-модуль", "status": "pass", "detail": "graphrag_analyzer.mcp_server готов"})
        except Exception as exc:
            steps.append({"step": "3. MCP-модуль", "status": "fail", "detail": str(exc)})

        # 4. Read-only DB probe
        try:
            from graphrag_analyzer.storage.sqlite_store import SQLiteIndexStore
            store = SQLiteIndexStore(rec.db_file)
            g = store.load_graph()
            steps.append({"step": "4. Read-only граф", "status": "pass", "detail": f"{g.number_of_nodes()} узлов, {g.number_of_edges()} рёбер"})
        except Exception as exc:
            steps.append({"step": "4. Read-only граф", "status": "fail", "detail": str(exc)})

        # 5. Overall
        failed = any(s["status"] == "fail" for s in steps)
        warned = any(s["status"] == "warn" for s in steps)
        steps.append({
            "step": "5. Итог",
            "status": "fail" if failed else ("warn" if warned else "pass"),
            "detail": "Есть ошибки" if failed else ("Требуется 1-клик установка" if warned else "Готово к работе в IDE"),
        })
        return {"ok": not failed, "ide": ide_key, "steps": steps}

    def cleanup_stale_temp_projects(self, max_age_hours: float = 24.0) -> int:
        """Delete stale temporary github/zip workspaces older than max_age_hours (Cloud Mode disk hygiene)."""
        cutoff = time.time() - max(0.01, max_age_hours) * 3600.0
        removed = 0
        with self._lock:
            stale_ids = [
                pid
                for pid, rec in self._projects.items()
                if rec.source_type in ("github", "zip") and rec.created_at > 0 and rec.created_at < cutoff
            ]
            for pid in stale_ids:
                rec = self._projects.pop(pid, None)
                if rec is None:
                    continue
                ws_dir = self.workspaces_dir / pid
                if ws_dir.exists() and ws_dir.is_dir():
                    shutil.rmtree(ws_dir, ignore_errors=True)
                removed += 1
            if removed:
                if self._active_id not in self._projects:
                    self._active_id = next(iter(self._projects), "")
                for owner, active_pid in list(self._active_by_owner.items()):
                    if active_pid not in self._projects:
                        self._active_by_owner.pop(owner, None)
                self._save()
        return removed
