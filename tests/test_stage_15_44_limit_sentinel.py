from __future__ import annotations

import hashlib
import hmac
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from graphrag_analyzer.cli import main as cli_main
from graphrag_analyzer.limit_sentinel import AdminAlertMailer, LimitSentinel
from graphrag_analyzer.security_gate import append_audit_event
from graphrag_analyzer.web.app import create_app
from graphrag_analyzer.web.auth import AuthManager


def test_limit_sentinel_all_six_checks_and_fail_closed(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.jsonl"
    sentinel = LimitSentinel(audit_path=audit_path, alert_state_path=tmp_path / "alerts.json")

    # 1) Plan-quota desync (free with cloud spaces > 0)
    f1 = sentinel.check_plan_quota_sync("free", max_spaces=2, max_storage_bytes=0, webhook_rpm=0, user_id="u1")
    assert f1 is not None
    assert f1.check == "plan_quota_desync"

    # 2) Invalid / revoked / expired license
    f2_bad = sentinel.check_license_integrity(token="GR-LOCAL-bad.0000")
    assert f2_bad is not None and f2_bad.check == "invalid_license"
    f2_rev = sentinel.check_license_integrity(revoked_at=time.time(), refunded=True)
    assert f2_rev is not None and f2_rev.check == "invalid_license"
    key = AuthManager.generate_license_key("a@b.com", plan="solo_pro")
    assert sentinel.check_license_integrity(token=key) is None

    # 3) Counter anomalies (negative or missing token keys or bypass)
    f3_neg = sentinel.check_counter_anomalies(
        {
            "input_tokens": -5,
            "output_tokens": 0,
            "thinking_tokens": 0,
            "cache_read_tokens": 0,
            "cache_creation_tokens": 0,
            "retries": 0,
        }
    )
    assert f3_neg is not None and f3_neg.check == "counter_anomaly"
    f3_bypass = sentinel.check_counter_anomalies(
        {
            "input_tokens": 1,
            "output_tokens": 1,
            "thinking_tokens": 0,
            "cache_read_tokens": 0,
            "cache_creation_tokens": 0,
            "retries": 0,
        },
        cloud_usage=5,
        cloud_limit=3,
        enforced_429_403=False,
    )
    assert f3_bypass is not None and f3_bypass.check == "counter_anomaly"

    # 4) Webhook integrity
    f4_sig = sentinel.check_webhook_integrity(signature_valid=False)
    assert f4_sig is not None and f4_sig.check == "webhook_failure"
    f4_5xx = sentinel.check_webhook_integrity(status_code=502)
    assert f4_5xx is not None and f4_5xx.check == "webhook_failure"
    f4_ref = sentinel.check_webhook_integrity(event_type="adjustment.created", owner_resolved=False)
    assert f4_ref is not None and f4_ref.check == "webhook_failure"

    # 5) Clock skew (local clock behind audit.jsonl)
    append_audit_event(audit_path, "test_event", {"ok": True})
    f5 = sentinel.check_clock_skew(now_ts=1000.0)
    assert f5 is not None and f5.check == "clock_skew"

    # 6) Loop-Breaker / traffic / wasted_spend spike
    f6 = sentinel.check_loop_and_traffic(loop_breaker_trips=1, wasted_spend_usd=7.5)
    assert f6 is not None and f6.check == "loop_or_traffic_anomaly"

    # Auto-reaction: cloud_fail_closed=True, local_offline_allowed=True
    res = sentinel.evaluate_all([f1, f2_bad, f3_neg, f4_sig, f5, f6], dry_run=True)
    assert res["ok"] is False
    assert res["cloud_fail_closed"] is True
    assert res["local_offline_allowed"] is True
    assert res["violations_count"] == 6


def test_admin_alert_mailer_60m_cooldown_and_format(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADMIN_ALERT_EMAIL", "owner@example.com")
    monkeypatch.setenv("RESEND_FROM_EMAIL", "no-reply@example.dev")
    monkeypatch.setenv("RESEND_API_KEY", "re_mock_key")

    audit_path = tmp_path / "audit.jsonl"
    sentinel = LimitSentinel(audit_path=audit_path, alert_state_path=tmp_path / "alerts.json", cooldown_sec=3600)
    finding = sentinel.check_webhook_integrity(signature_valid=False)
    assert finding is not None

    sent_payloads: list[dict] = []

    def mock_transport(payload: dict) -> bool:
        sent_payloads.append(payload)
        return True

    r1 = sentinel.mailer.send_alert(finding, now_ts=10_000.0, transport=mock_transport)
    assert r1["sent"] is True
    assert len(sent_payloads) == 1
    assert sent_payloads[0]["subject"].startswith("[CRITICAL][GraphRAG] ")
    assert "!" not in sent_payloads[0]["subject"]
    assert "1. Что сломалось:" in sent_payloads[0]["text"]
    assert "4. Авто-действие:" in sent_payloads[0]["text"]

    # Within 60 min -> suppressed by cooldown
    r2 = sentinel.mailer.send_alert(finding, now_ts=11_000.0, transport=mock_transport)
    assert r2["sent"] is False
    assert r2.get("suppressed_by_cooldown") is True
    assert len(sent_payloads) == 1

    # After 60 min -> sent again
    r3 = sentinel.mailer.send_alert(finding, now_ts=13_700.0, transport=mock_transport)
    assert r3["sent"] is True
    assert len(sent_payloads) == 2

    # Dry-run without Resend key works
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    mailer_dry = AdminAlertMailer(state_path=tmp_path / "dry_alerts.json")
    r_dry = mailer_dry.send_alert(finding, dry_run=True, now_ts=20_000.0)
    assert r_dry["dry_run"] is True
    assert "[CRITICAL][GraphRAG]" in r_dry["subject"]


def test_paddle_payment_refund_and_chargeback_webhooks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PADDLE_WEBHOOK_SECRET", "whsec_s1544")
    monkeypatch.setenv("GRAPHRAG_LICENSE_SECRET", "lic_s1544")

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("def run():\n    return 1\n", encoding="utf-8")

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
        json={"email": "cb@example.com", "password": "StrongPassword123!", "display_name": "CB"},
    )
    assert reg.status_code == 200
    uid = reg.json()["user"]["id"]

    def sign(body: str) -> str:
        ts = str(int(time.time()))
        h1 = hmac.new(b"whsec_s1544", f"{ts}:{body}".encode(), hashlib.sha256).hexdigest()
        return f"ts={ts};h1={h1}"

    pay = json.dumps(
        {
            "event_id": "evt_pay_1",
            "event_type": "transaction.completed",
            "data": {
                "id": "txn_cb_1",
                "customer_id": "ctm_cb_1",
                "custom_data": {"user_id": uid, "user_email": "cb@example.com", "plan_id": "cloud_freelance"},
            },
        }
    )
    assert client.post("/api/billing/paddle/webhook", content=pay, headers={"paddle-signature": sign(pay)}).status_code == 200
    assert client.get("/api/auth/me").json()["user"]["plan"] == "cloud_freelance"

    # Chargeback via customer_id without custom_data
    cb = json.dumps(
        {
            "event_id": "evt_cb_1",
            "event_type": "adjustment.created",
            "data": {"action": "chargeback", "customer_id": "ctm_cb_1"},
        }
    )
    rcb = client.post("/api/billing/paddle/webhook", content=cb, headers={"paddle-signature": sign(cb)})
    assert rcb.status_code == 200
    assert rcb.json()["downgraded"] is True
    assert client.get("/api/auth/me").json()["user"]["plan"] == "free"

    # Sentinel status endpoint and CLI dry-run both work
    assert client.get("/api/sentinel/status").status_code == 200
    assert cli_main(["sentinel", str(repo), "--dry-run"]) == 0
