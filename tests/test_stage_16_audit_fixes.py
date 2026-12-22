from __future__ import annotations

import hashlib
import hmac
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from graphrag_analyzer.security_gate import BudgetGuard
from graphrag_analyzer.storage.sqlite_store import SQLiteIndexStore
from graphrag_analyzer.web.app import create_app


def test_sqlite_embedding_dimension_conflict_across_calls(tmp_path: Path) -> None:
    store = SQLiteIndexStore(tmp_path / "idx.db")
    store.upsert_embeddings("ollama:qwen3-embedding:0.6b", [("n1", "h1", np.ones(1024, dtype=np.float32))])
    # Distinct model_key with different dimension is allowed
    store.upsert_embeddings("ollama:nomic-embed-code", [("n1", "h1", np.ones(768, dtype=np.float32))])

    # Same model_key with different dimension must raise ValueError
    with pytest.raises(ValueError, match="Embedding dimension conflict"):
        store.upsert_embeddings("ollama:qwen3-embedding:0.6b", [("n2", "h2", np.ones(512, dtype=np.float32))])


def test_budget_guard_tracks_tokens_and_retries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GRAPHRAG_OFFLINE", raising=False)
    monkeypatch.setenv("GRAPHRAG_MAX_TOKENS", "1000")
    guard = BudgetGuard(state_path=tmp_path / "budget.json", audit_path=tmp_path / "audit.jsonl")

    state = guard.record_llm_call(
        0.01,
        input_tokens=400,
        output_tokens=200,
        thinking_tokens=150,
        cache_read_tokens=50,
        cache_creation_tokens=25,
        retries=2,
    )
    assert state["input_tokens"] == 400
    assert state["output_tokens"] == 200
    assert state["thinking_tokens"] == 150
    assert state["cache_read_tokens"] == 50
    assert state["cache_creation_tokens"] == 25
    assert state["retries"] == 2

    ok, _ = guard.can_spend_llm()
    assert ok is True

    guard.record_llm_call(0.01, input_tokens=200, output_tokens=100, thinking_tokens=50)
    ok_after, reason = guard.can_spend_llm()
    assert ok_after is False
    assert "max_tokens" in reason or "hard_cost_cap" in reason


def test_paddle_refund_downgrades_plan_and_revokes_license(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PADDLE_WEBHOOK_SECRET", "whsec_audit")
    monkeypatch.setenv("GRAPHRAG_LICENSE_SECRET", "lic_audit")

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("def hello():\n    return 1\n", encoding="utf-8")

    app = create_app(
        repo_path=repo,
        db_path=tmp_path / "repo.db",
        default_provider="hash",
        workspaces_dir=tmp_path / "ws",
        cloud_mode=False,
    )
    client = TestClient(app)
    reg = client.post(
        "/api/auth/register",
        json={"email": "refund@example.com", "password": "StrongPassword123!", "display_name": "Refund"},
    )
    assert reg.status_code == 200
    uid = reg.json()["user"]["id"]

    def sign(body: str) -> str:
        ts = str(int(time.time()))
        h1 = hmac.new(b"whsec_audit", f"{ts}:{body}".encode(), hashlib.sha256).hexdigest()
        return f"ts={ts};h1={h1}"

    # 1) Purchase Local Lifetime -> scale + license
    tx_body = json.dumps({
        "event_id": "evt_buy_1",
        "event_type": "transaction.completed",
        "data": {"custom_data": {"user_id": uid, "user_email": "refund@example.com", "plan_id": "scale", "product": "local"}},
    })
    r1 = client.post("/api/billing/paddle/webhook", content=tx_body, headers={"paddle-signature": sign(tx_body)})
    assert r1.status_code == 200
    assert client.get("/api/auth/me").json()["user"]["plan"] == "cloud_freelance"

    # 2) Refund adjustment -> downgrades to free & revokes license
    ref_body = json.dumps({
        "event_id": "evt_ref_1",
        "event_type": "adjustment.created",
        "data": {"action": "refund", "custom_data": {"user_id": uid, "user_email": "refund@example.com"}},
    })
    r2 = client.post("/api/billing/paddle/webhook", content=ref_body, headers={"paddle-signature": sign(ref_body)})
    assert r2.status_code == 200
    assert r2.json()["downgraded"] is True
    assert r2.json()["revoked_licenses"] >= 1
    assert client.get("/api/auth/me").json()["user"]["plan"] == "free"

    # 3) Duplicate refund webhook is idempotent
    r2_dup = client.post("/api/billing/paddle/webhook", content=ref_body, headers={"paddle-signature": sign(ref_body)})
    assert r2_dup.status_code == 200
    assert r2_dup.json().get("duplicate") is True


def test_sigterm_during_active_sqlite_indexing_no_zombies(tmp_path: Path) -> None:
    repo = tmp_path / "big_repo"
    repo.mkdir()
    for i in range(180):
        (repo / f"mod_{i}.py").write_text(
            f"def fn_{i}(x):\n    return x + {i}\n\nclass C_{i}:\n    def m(self):\n        return fn_{i}(1)\n",
            encoding="utf-8",
        )
    db_path = tmp_path / "active_sigterm.db"
    src_dir = str(Path(__file__).resolve().parents[1] / "src")
    env = os.environ.copy()
    env["PYTHONPATH"] = src_dir
    env["GRAPHRAG_OFFLINE"] = "1"

    proc = subprocess.Popen(
        [sys.executable, "-m", "graphrag_analyzer.cli", "index", str(repo), "--provider", "hash", "--db", str(db_path)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    # Wait until SQLite DB file is actually created on disk (active indexing phase) or process exits
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if db_path.exists() or proc.poll() is not None:
            break
        time.sleep(0.02)

    if proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=5)

    assert proc.poll() is not None
    # Verify no lingering child processes if psutil is available
    try:
        import psutil

        leftover = [p.pid for p in psutil.process_iter(["pid", "ppid"]) if p.info.get("ppid") == proc.pid]
        assert leftover == []
    except ImportError:
        pass
