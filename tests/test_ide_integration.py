from __future__ import annotations

import json
from pathlib import Path

import pytest

from graphrag_analyzer.web.ide_integration import (
    detect_installed_ides,
    open_in_ide,
    safe_patch_mcp_config,
)


def test_detect_installed_ides_returns_canonical_list() -> None:
    ides = detect_installed_ides()
    ids = {item["id"] for item in ides}
    assert {"antigravity", "cursor", "vscode", "windsurf", "jetbrains", "zed", "claude"}.issubset(ids)


def test_open_in_ide_rejects_path_traversal(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    with pytest.raises(ValueError, match="escapes"):
        open_in_ide(repo, "../secret.txt", line=1, preferred_ide="vscode")


def test_safe_patch_mcp_config_preserves_existing_and_creates_backup(tmp_path: Path) -> None:
    cfg = tmp_path / "mcp.json"
    cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "echo"}}}), encoding="utf-8")

    dry = safe_patch_mcp_config(cfg, {"command": "graphrag", "args": ["mcp"]}, ide_id="cursor", dry_run=True)
    assert dry["dry_run"] is True
    assert "graphrag" in dry["preview_block"]
    assert "graphrag" not in cfg.read_text(encoding="utf-8")

    res = safe_patch_mcp_config(cfg, {"command": "graphrag", "args": ["mcp"]}, ide_id="cursor", dry_run=False)
    assert res["ok"] is True
    assert res["backup_path"] is not None
    assert Path(res["backup_path"]).exists()
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert "other" in data["mcpServers"]
    assert "graphrag" in data["mcpServers"]


def test_safe_patch_mcp_config_rejects_corrupt_json_and_adapts_zed_windsurf(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{broken json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        safe_patch_mcp_config(bad, {"command": "graphrag"}, ide_id="cursor")
    assert bad.read_text(encoding="utf-8") == "{broken json"

    zed_cfg = tmp_path / "settings.json"
    zed_cfg.write_text('// Zed comment\n{\n  "theme": "One Dark"\n}\n', encoding="utf-8")
    safe_patch_mcp_config(zed_cfg, {"command": "graphrag"}, ide_id="zed")
    zed_data = json.loads(zed_cfg.read_text(encoding="utf-8"))
    assert "graphrag" in zed_data["context_servers"]

    ws_cfg = tmp_path / "devin_mcp.json"
    safe_patch_mcp_config(ws_cfg, {"url": "http://127.0.0.1:8010/mcp"}, ide_id="windsurf")
    ws_data = json.loads(ws_cfg.read_text(encoding="utf-8"))
    assert ws_data["mcpServers"]["graphrag"]["serverUrl"] == "http://127.0.0.1:8010/mcp"
