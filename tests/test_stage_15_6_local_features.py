from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from graphrag_analyzer.analysis.auditor import run_deep_llm_audit
from graphrag_analyzer.cli import main as cli_main
from graphrag_analyzer.mcp_server import GraphRAGMCPServer
from graphrag_analyzer.providers.base import LLMProvider
from graphrag_analyzer.providers.local import HashEmbeddingProvider
from graphrag_analyzer.retrieval.engine import index_repository, resolve_db_path
from graphrag_analyzer.security_gate import (
    BudgetGuard,
    distill_log,
    ensure_in_jail,
    get_network_paths_manifest,
    safe_git_cmd,
    verify_audit_chain,
)


class _DummyLLM(LLMProvider):
    model_key = "dummy-llm"

    def generate(self, prompt: str, system_prompt: str | None = None) -> str:
        return "{}"


def test_realpath_jail_and_safe_git_cmd(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    inside = root / "src" / "a.py"
    inside.parent.mkdir()
    inside.write_text("x = 1\n", encoding="utf-8")

    assert ensure_in_jail(inside, root) == inside.resolve()
    with pytest.raises(ValueError, match="escapes repository root"):
        ensure_in_jail(tmp_path / "outside.txt", root)

    cmd = safe_git_cmd("status", "--porcelain")
    assert "core.fsmonitor=false" in cmd
    assert "protocol.ext.allow=never" in cmd
    assert "submodule.recurse=false" in cmd

    manifest = get_network_paths_manifest()
    assert isinstance(manifest["endpoints"], list) and len(manifest["endpoints"]) >= 5


def test_distill_log_and_mcp_loop_breaker(tmp_path: Path) -> None:
    raw = (
        "collecting ... 40 items\n"
        "test_a.py::test_ok PASSED\n"
        "test_b.py::test_ok PASSED\n"
        "FAILED test_c.py::test_auth - AssertionError: expected 200\n"
        "Traceback (most recent call last):\n"
        '  File "app.py", line 10, in login\n'
        "AssertionError: bad status\n"
    )
    res = distill_log(raw)
    assert "FAILED test_c.py::test_auth" in res["distilled"]
    assert "test_a.py::test_ok PASSED" not in res["distilled"]
    assert res["saved_chars"] > 0

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "m.py").write_text("def foo():\n    return 1\n", encoding="utf-8")
    srv = GraphRAGMCPServer(repo_path=repo, provider=HashEmbeddingProvider(), auto_index=True)

    r1 = srv._call_tool("get_architecture_map", {"top_n": 5})
    r2 = srv._call_tool("get_architecture_map", {"top_n": 5})
    r3 = srv._call_tool("get_architecture_map", {"top_n": 5})
    assert r1["isError"] is False
    assert r2["isError"] is False
    assert r3["isError"] is True
    assert "Loop-Breaker" in r3["content"][0]["text"]


def test_hard_cost_cap_drops_to_light_review(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    db_path = resolve_db_path(repo, None)
    index_repository(repo_path=repo, provider=HashEmbeddingProvider(), db_path=db_path)

    monkeypatch.delenv("GRAPHRAG_OFFLINE", raising=False)
    monkeypatch.setenv("GRAPHRAG_MAX_LLM_CALLS", "1")
    guard = BudgetGuard(state_path=db_path.parent / "finops_budget.json", audit_path=db_path.parent / "audit.jsonl")
    guard.record_llm_call(0.02)

    report = run_deep_llm_audit(db_path=db_path, repo_dir=repo, llm=_DummyLLM(), lang="ru")
    assert report.get("dropped_to_light_review") is True
    assert "hard_cost_cap" in str(report.get("drop_reason", ""))

    ok, count = verify_audit_chain(db_path.parent / "audit.jsonl")
    assert ok is True and count >= 1


def test_cli_network_paths_debug_bundle_install_uninstall(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli_main(["network-paths"]) == 0
    net_out = json.loads(capsys.readouterr().out)
    assert "endpoints" in net_out

    repo = tmp_path / "proj"
    repo.mkdir()
    claude_md = repo / "CLAUDE.md"
    claude_md.write_text("# My Project\nExisting rules.\n", encoding="utf-8")

    assert cli_main(["install", str(repo), "--target", "claude"]) == 0
    assert (repo / "CLAUDE.md.bak").is_file()
    updated = claude_md.read_text(encoding="utf-8")
    assert "<!-- graphrag:start -->" in updated and "Existing rules." in updated

    assert cli_main(["uninstall", str(repo)]) == 0
    cleaned = claude_md.read_text(encoding="utf-8")
    assert "<!-- graphrag:start -->" not in cleaned
    assert "Existing rules." in cleaned

    bundle = tmp_path / "dbg.zip"
    assert cli_main(["debug-bundle", str(repo), "--out", str(bundle)]) == 0
    assert bundle.is_file()
    with zipfile.ZipFile(bundle, "r") as zf:
        assert "diagnostics.json" in zf.namelist()
