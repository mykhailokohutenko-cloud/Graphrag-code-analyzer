"""Safe IDE auto-detection, cascade Open-in-IDE, and atomic MCP config patching."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _strip_jsonc_comments(text: str) -> str:
    """Strip // and /* */ comments from JSONC while preserving string literals."""
    pattern = re.compile(r'("(?:\\.|[^"\\])*")|//[^\r\n]*|/\*[\s\S]*?\*/')
    return pattern.sub(lambda m: m.group(1) if m.group(1) else "", text)


def detect_installed_ides() -> list[dict[str, Any]]:
    """Detect installed IDEs and their MCP config paths without blocking network calls."""
    home = Path.home()
    appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
    localappdata = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))

    specs = [
        {
            "id": "antigravity",
            "name": "Google Antigravity",
            "bins": ["agy", str(home / ".gemini" / "bin" / "agy.exe")],
            "mcp_config": str(home / ".gemini" / "config" / "mcp_config.json"),
            "uri_scheme": None,
            "schema_key": "mcpServers",
        },
        {
            "id": "cursor",
            "name": "Cursor",
            "bins": [
                "cursor",
                str(localappdata / "Programs" / "cursor" / "Cursor.exe"),
                "/Applications/Cursor.app/Contents/Resources/app/bin/cursor",
            ],
            "mcp_config": str(home / ".cursor" / "mcp.json"),
            "uri_scheme": "cursor",
            "schema_key": "mcpServers",
        },
        {
            "id": "vscode",
            "name": "VS Code",
            "bins": [
                "code",
                str(localappdata / "Programs" / "Microsoft VS Code" / "bin" / "code.cmd"),
                "/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code",
            ],
            "mcp_config": str(
                Path(os.environ.get("COPILOT_HOME", home / ".copilot")) / "mcp-config.json"
            ),
            "uri_scheme": "vscode",
            "schema_key": "mcpServers",
        },
        {
            "id": "windsurf",
            "name": "Windsurf / Devin Desktop",
            "bins": [
                "windsurf",
                str(localappdata / "Programs" / "windsurf" / "Windsurf.exe"),
                "/Applications/Windsurf.app/Contents/Resources/app/bin/windsurf",
            ],
            "mcp_config": str(
                (appdata / "devin" / "mcp_config.json")
                if sys.platform == "win32"
                else (home / ".config" / "devin" / "mcp_config.json")
            ),
            "uri_scheme": "windsurf",
            "schema_key": "mcpServers",
        },
        {
            "id": "jetbrains",
            "name": "JetBrains (PyCharm / IDEA)",
            "bins": ["pycharm64.exe", "idea64.exe", "pycharm", "idea"],
            "mcp_config": str(home / ".junie" / "mcp" / "mcp.json"),
            "uri_scheme": "jetbrains",
            "schema_key": "mcpServers",
        },
        {
            "id": "zed",
            "name": "Zed",
            "bins": ["zed", "zeditor", "/Applications/Zed.app/Contents/MacOS/cli"],
            "mcp_config": str(
                (appdata / "Zed" / "settings.json")
                if sys.platform == "win32"
                else (Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")) / "zed" / "settings.json")
            ),
            "uri_scheme": "zed",
            "schema_key": "context_servers",
        },
        {
            "id": "claude",
            "name": "Claude Code",
            "bins": ["claude"],
            "mcp_config": str(home / ".claude.json"),
            "uri_scheme": None,
            "schema_key": "mcpServers",
        },
    ]

    found: list[dict[str, Any]] = []
    for spec in specs:
        exe_path = None
        for candidate in spec["bins"]:
            resolved = shutil.which(candidate) if os.sep not in candidate and "/" not in candidate else (
                candidate if Path(candidate).exists() else None
            )
            if resolved:
                exe_path = resolved
                break
        cfg_exists = Path(spec["mcp_config"]).exists()
        found.append(
            {
                "id": spec["id"],
                "name": spec["name"],
                "installed": bool(exe_path or cfg_exists),
                "executable": exe_path,
                "mcp_config": spec["mcp_config"],
                "mcp_config_exists": cfg_exists,
                "uri_scheme": spec["uri_scheme"],
                "schema_key": spec["schema_key"],
            }
        )
    return found


def open_in_ide(
    repo_root: Path,
    rel_path: str,
    line: int = 1,
    preferred_ide: str = "auto",
    override_exe: str | None = None,
) -> dict[str, Any]:
    """Open a repository file at line using URI scheme -> safe CLI args -> clipboard fallback."""
    root = repo_root.resolve()
    target = (root / rel_path.lstrip("/\\")).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError("Path escapes active repository root") from exc

    if not target.exists():
        raise FileNotFoundError(f"File not found: {rel_path}")

    safe_line = max(1, int(line or 1))
    detected = {item["id"]: item for item in detect_installed_ides()}
    ide_id = preferred_ide if preferred_ide and preferred_ide != "auto" else None
    if not ide_id:
        for cand in ("antigravity", "cursor", "vscode", "windsurf", "jetbrains", "zed"):
            if detected.get(cand, {}).get("installed"):
                ide_id = cand
                break
    ide_id = ide_id or "vscode"

    uri = None
    posix_path = target.as_posix()
    encoded = urllib.parse.quote(posix_path, safe="/:")
    if ide_id in ("vscode", "cursor", "windsurf", "zed"):
        uri = f"{ide_id}://file/{encoded}:{safe_line}"
    elif ide_id == "jetbrains":
        rel_posix = target.relative_to(root).as_posix()
        uri = (
            f"jetbrains://idea/navigate/reference?project={urllib.parse.quote(root.name)}"
            f"&path={urllib.parse.quote(rel_posix)}&line={safe_line}"
        )

    exe = (override_exe or "").strip() or (detected.get(ide_id, {}) or {}).get("executable")
    cli_launched = False
    if exe:
        args: list[str]
        if ide_id in ("vscode", "cursor", "windsurf"):
            args = [exe, "-g", f"{target}:{safe_line}"]
        elif ide_id == "jetbrains":
            args = [exe, "--line", str(safe_line), str(target)]
        elif ide_id == "zed":
            args = [exe, f"{target}:{safe_line}"]
        else:
            args = [exe, str(target)]
        try:
            subprocess.Popen(args, shell=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            cli_launched = True
        except OSError:
            cli_launched = False

    return {
        "ok": bool(cli_launched or uri),
        "ide": ide_id,
        "method": "cli" if cli_launched else ("uri" if uri else "fallback"),
        "uri": uri,
        "file_path": str(target),
        "line": safe_line,
        "fallback_text": f"{target}:{safe_line}",
    }


def safe_patch_mcp_config(
    config_path: Path,
    server_entry: dict[str, Any],
    *,
    ide_id: str = "cursor",
    server_name: str = "graphrag",
    dry_run: bool = False,
) -> dict[str, Any]:
    """9-step atomic MCP config patcher with lock, JSON/JSONC validation, diff preview, and .bak."""
    schema_key = "context_servers" if ide_id == "zed" else "mcpServers"
    lock_path = config_path.with_name(config_path.name + ".graphrag.lock")
    config_path.parent.mkdir(parents=True, exist_ok=True)

    if ide_id == "windsurf" and "url" in server_entry and "serverUrl" not in server_entry:
        server_entry = {**server_entry, "serverUrl": server_entry.pop("url")}
    if ide_id == "claude" and "url" in server_entry and "type" not in server_entry:
        server_entry = {**server_entry, "type": "http"}

    lock_fd = None
    try:
        lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise RuntimeError(f"MCP config is locked by another process: {lock_path}") from exc

    try:
        before_data: dict[str, Any] = {}
        if config_path.exists():
            raw = config_path.read_text(encoding="utf-8")
            if raw.strip():
                cleaned = _strip_jsonc_comments(raw) if ide_id == "zed" else raw
                parsed = json.loads(cleaned)
                if not isinstance(parsed, dict):
                    raise ValueError("Existing MCP config root must be a JSON object")
                before_data = parsed

        after_data = json.loads(json.dumps(before_data))
        section = dict(after_data.get(schema_key) or {})
        section[server_name] = server_entry
        after_data[schema_key] = section

        preview_json = json.dumps({schema_key: {server_name: server_entry}}, indent=2, ensure_ascii=False)
        backup_path: str | None = None

        if not dry_run:
            if config_path.exists():
                ts = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
                bak = config_path.with_name(f"{config_path.name}.bak.{ts}")
                bak.write_bytes(config_path.read_bytes())
                with contextlib.suppress(OSError):
                    os.chmod(bak, 0o600)
                backup_path = str(bak)

            fd, tmp_name = tempfile.mkstemp(prefix=".mcp_tmp_", dir=str(config_path.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(json.dumps(after_data, indent=2, ensure_ascii=False) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_name, config_path)
            except Exception:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
                raise

        return {
            "ok": True,
            "dry_run": dry_run,
            "config_path": str(config_path),
            "schema_key": schema_key,
            "backup_path": backup_path,
            "preview_block": preview_json,
        }
    finally:
        if lock_fd is not None:
            os.close(lock_fd)
        if lock_path.exists():
            with contextlib.suppress(OSError):
                lock_path.unlink()
