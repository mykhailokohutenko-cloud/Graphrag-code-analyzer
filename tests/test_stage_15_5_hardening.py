from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from graphrag_analyzer.cli import main as cli_main
from graphrag_analyzer.mcp_server import TOOL_DEFINITIONS, GraphRAGMCPServer
from graphrag_analyzer.providers.base import ProviderError
from graphrag_analyzer.providers.local import HashEmbeddingProvider
from graphrag_analyzer.providers.registry import get_embedding_provider, get_llm_provider
from graphrag_analyzer.security_gate import redact_secrets, verify_audit_chain
from graphrag_analyzer.web.app import create_app
from graphrag_analyzer.web.auth import AuthError, AuthManager


def test_preflight_redact_secrets_and_audit_chain(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.jsonl"
    sample = (
        'OPENAI_KEY = "sk-proj-abcdefghijklmnopqrstuvwxyz123456"\n'
        'GH = "ghp_1234567890abcdefghij1234567890"\n'
        "safe_var = 42\n"
    )
    cleaned, found = redact_secrets(sample, file_path="app.py", audit_log_path=audit_path)
    assert "[REDACTED:OPENAI_KEY]" in cleaned
    assert "[REDACTED:GITHUB_TOKEN]" in cleaned
    assert "sk-proj-" not in cleaned
    assert "ghp_" not in cleaned
    assert "OPENAI_KEY" in found and "GITHUB_TOKEN" in found

    ok, count = verify_audit_chain(audit_path)
    assert ok is True
    assert count == 1


def test_offline_mode_blocks_cloud_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GRAPHRAG_OFFLINE", "1")
    with pytest.raises(ProviderError, match="Offline mode"):
        get_embedding_provider(provider="gemini", api_key="dummy-key")
    with pytest.raises(ProviderError, match="Offline mode"):
        get_llm_provider(provider="openai", api_key="dummy-key")
    # Local hash provider remains allowed
    prov = get_embedding_provider(provider="hash")
    assert isinstance(prov, HashEmbeddingProvider)


def test_mcp_flat_schemas_and_budget_tokens(tmp_path: Path) -> None:
    for tool in TOOL_DEFINITIONS:
        schema = tool.get("inputSchema", {})
        assert "anyOf" not in schema
        assert "oneOf" not in schema

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "secret_demo.py").write_text(
        'def get_cfg():\n    token = "ghp_1234567890abcdefghij1234567890"\n    return token\n',
        encoding="utf-8",
    )
    srv = GraphRAGMCPServer(repo_path=repo, provider=HashEmbeddingProvider(), auto_index=True)
    res = srv._call_tool("search_code_graph", {"query": "get_cfg", "budget_tokens": 120})
    assert res["isError"] is False
    text = res["content"][0]["text"]
    assert "ghp_1234567890" not in text
    assert len(text) <= 120 * 4 + 50


def test_cloud_license_secret_required_and_webhook_idempotency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "auth.db"
    auth = AuthManager(db_path)

    monkeypatch.setenv("GRAPHRAG_CLOUD_MODE", "1")
    monkeypatch.delenv("GRAPHRAG_LICENSE_SECRET", raising=False)
    with pytest.raises(AuthError, match="GRAPHRAG_LICENSE_SECRET"):
        auth.generate_license_key("u@example.com")

    assert auth.claim_webhook_event("evt_123", "transaction.completed") is True
    assert auth.claim_webhook_event("evt_123", "transaction.completed") is False


def test_paddle_transaction_completed_and_email_verified_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GRAPHRAG_CLOUD_MODE", "1")
    monkeypatch.setenv("GRAPHRAG_LICENSE_SECRET", "test-secret-key-123")
    monkeypatch.setenv("PADDLE_WEBHOOK_SECRET", "whsec_test")

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "main.py").write_text("def hello():\n    return 1\n", encoding="utf-8")

    app = create_app(repo_path=repo, db_path=tmp_path / "index.db", default_provider="hash")
    client = TestClient(app, base_url="https://testserver")

    reg = client.post(
        "/api/auth/register",
        json={"email": "buyer@example.com", "password": "Password123!", "display_name": "Buyer"},
    )
    assert reg.status_code == 200

    # Unverified user cannot start cloud checkout
    prev = client.post("/api/billing/checkout-preview", json={"plan_id": "pro"})
    assert prev.status_code == 403

    # Simulate Paddle transaction.completed for Local Lifetime
    payload = {
        "event_id": "evt_tx_001",
        "event_type": "transaction.completed",
        "data": {"custom_data": {"user_email": "buyer@example.com", "plan_id": "scale", "product": "local"}},
    }
    raw = json.dumps(payload).encode("utf-8")
    import time

    ts = str(int(time.time()))
    sig = hmac.new(b"whsec_test", f"{ts}:{raw.decode()}".encode(), hashlib.sha256).hexdigest()
    wh = client.post(
        "/api/billing/paddle/webhook",
        content=raw,
        headers={"paddle-signature": f"ts={ts};h1={sig}"},
    )
    assert wh.status_code == 200
    assert wh.json().get("ok") is True

    # Duplicate webhook is ignored idempotently
    wh_dup = client.post(
        "/api/billing/paddle/webhook",
        content=raw,
        headers={"paddle-signature": f"ts={ts};h1={sig}"},
    )
    assert wh_dup.status_code == 200
    assert wh_dup.json().get("duplicate") is True

    # User plan upgraded to cloud_freelance (via legacy scale alias)
    me = client.get("/api/auth/me").json()["user"]
    assert me["plan"] == "cloud_freelance"


def test_cli_doctor_and_license_issue(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("GRAPHRAG_LICENSE_SECRET", "cli-secret")
    rc = cli_main(["license", "issue", "--email", "dev@example.com", "--plan", "scale"])
    assert rc == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith("GR-LOCAL-")

    rc_doc = cli_main(["doctor", str(tmp_path)])
    assert rc_doc == 0
    doc_json = json.loads(capsys.readouterr().out)
    assert doc_json["sqlite_fts5"] is True
    assert doc_json["audit_jsonl_ok"] is True
