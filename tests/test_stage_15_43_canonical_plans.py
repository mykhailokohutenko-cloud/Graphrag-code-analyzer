from __future__ import annotations

import hashlib
import hmac
import json
import time
from pathlib import Path

import networkx as nx
import pytest
from fastapi.testclient import TestClient

from graphrag_analyzer.graph.builder import export_graphml
from graphrag_analyzer.security_gate import BudgetGuard
from graphrag_analyzer.web.app import create_app
from graphrag_analyzer.web.auth import has_entitlement, normalize_plan_id


def test_canonical_plan_aliases_and_entitlements() -> None:
    assert normalize_plan_id("pro") == "solo_pro"
    assert normalize_plan_id("scale") == "cloud_freelance"
    assert normalize_plan_id("local") == "solo_pro"
    assert normalize_plan_id("small_team") == "small_team"
    assert normalize_plan_id("unknown") == "free"

    assert has_entitlement("free", "hot_loop") is True
    assert has_entitlement("free", "system2_delta_review") is False
    assert has_entitlement("solo_pro", "system2_delta_review") is True
    assert has_entitlement("solo_pro", "branded_html_cards") is False
    assert has_entitlement("cloud_freelance", "branded_html_cards") is True
    assert has_entitlement("small_team", "shared_decision_memory") is True


def test_paddle_refund_resolves_owner_without_custom_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PADDLE_WEBHOOK_SECRET", "whsec_s1543")
    monkeypatch.setenv("GRAPHRAG_LICENSE_SECRET", "lic_s1543")

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "main.py").write_text("def x():\n    return 42\n", encoding="utf-8")

    app = create_app(
        repo_path=repo,
        db_path=tmp_path / "idx.db",
        default_provider="hash",
        workspaces_dir=tmp_path / "ws",
        cloud_mode=False,
    )
    client = TestClient(app)
    reg = client.post(
        "/api/auth/register",
        json={"email": "tx_lookup@example.com", "password": "StrongPassword123!", "display_name": "Tx"},
    )
    assert reg.status_code == 200
    uid = reg.json()["user"]["id"]

    def sign(body: str) -> str:
        ts = str(int(time.time()))
        h1 = hmac.new(b"whsec_s1543", f"{ts}:{body}".encode(), hashlib.sha256).hexdigest()
        return f"ts={ts};h1={h1}"

    tx_body = json.dumps(
        {
            "event_id": "evt_tx_lookup_1",
            "event_type": "transaction.completed",
            "data": {
                "id": "txn_abc_999",
                "customer_id": "ctm_xyz_777",
                "custom_data": {"user_id": uid, "user_email": "tx_lookup@example.com", "plan_id": "solo_pro", "product": "local"},
            },
        }
    )
    r1 = client.post("/api/billing/paddle/webhook", content=tx_body, headers={"paddle-signature": sign(tx_body)})
    assert r1.status_code == 200
    assert client.get("/api/auth/me").json()["user"]["plan"] == "solo_pro"

    # Refund event arrives WITHOUT custom_data, only transaction_id
    ref_body = json.dumps(
        {
            "event_id": "evt_ref_lookup_1",
            "event_type": "adjustment.created",
            "data": {"action": "refund", "transaction_id": "txn_abc_999"},
        }
    )
    r2 = client.post("/api/billing/paddle/webhook", content=ref_body, headers={"paddle-signature": sign(ref_body)})
    assert r2.status_code == 200
    assert r2.json()["downgraded"] is True
    assert client.get("/api/auth/me").json()["user"]["plan"] == "free"


def test_budget_guard_blocklist_daily_summary_and_wasted_spend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GRAPHRAG_BLOCKED_MODELS", "claude-opus,gpt-4.5")
    monkeypatch.setenv("GRAPHRAG_MAX_DAILY_SUMMARIES", "1")
    monkeypatch.delenv("GRAPHRAG_OFFLINE", raising=False)

    guard = BudgetGuard(state_path=tmp_path / "budget.json", audit_path=tmp_path / "audit.jsonl")

    ok_blocked, reason_blocked = guard.can_spend_llm(model="claude-opus-4")
    assert ok_blocked is False
    assert "model_blocklist" in reason_blocked

    ok_sum1, _ = guard.can_spend_llm(model="gemini-2.5-flash", is_summary=True)
    assert ok_sum1 is True
    state = guard.record_llm_call(0.02, input_tokens=100, output_tokens=50, wasted_usd=0.005, is_summary=True)
    assert state["wasted_spend_usd"] == 0.005
    assert state["daily_summaries"]["count"] == 1

    ok_sum2, reason_sum2 = guard.can_spend_llm(model="gemini-2.5-flash", is_summary=True)
    assert ok_sum2 is False
    assert "daily_summary_cap" in reason_sum2


def test_export_graphml_sanitizes_complex_attributes(tmp_path: Path) -> None:
    g = nx.DiGraph()
    g.add_node("n1", label="Alpha", tags=["a", "b"], meta={"k": 1}, empty=None)
    g.add_node("n2", label="Beta")
    g.add_edge("n1", "n2", kind="CALLS", weight=1.0, extra=None)
    out = tmp_path / "graph.graphml"
    export_graphml(g, out)
    assert out.is_file()
    content = out.read_text(encoding="utf-8")
    assert "<graphml" in content
    assert "Alpha" in content
