from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from graphrag_analyzer.web.app import create_app
from graphrag_analyzer.web.auth import AuthManager


def test_profile_settings_oauth_lock_sudo_sessions_pat_dnt_and_gdpr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DO_NOT_TRACK", "1")
    monkeypatch.delenv("PADDLE_API_KEY", raising=False)

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("def hello():\n    return 1\n", encoding="utf-8")

    app = create_app(
        repo_path=repo,
        db_path=tmp_path / "idx.db",
        default_provider="hash",
        workspaces_dir=tmp_path / "ws",
        cloud_mode=False,
        auth_rate_limit=100,
    )
    client = TestClient(app)

    # /settings/profile serves shell
    assert client.get("/settings/profile").status_code == 200

    # OAuth-only user cannot unlink sole auth method (409)
    auth_mgr = AuthManager(tmp_path / "ws" / "auth.db")
    user, tok = auth_mgr.oauth_login_or_create("google", "sub-123", "oauth@example.com", "OAuth User")
    client.cookies.set("graphrag_session", tok)
    methods = client.get("/api/auth/methods").json()
    assert methods["single_method_locked"] is True
    assert client.delete("/api/auth/oauth/google").status_code == 409

    # Register password user for full flow
    c2 = TestClient(app)
    c2.post(
        "/api/auth/register",
        json={"email": "prof@example.com", "password": "Password123", "display_name": "Bruce Wayne", "accept_terms": True},
    )

    # Revoke other sessions blocked without sudo (403)
    assert c2.post("/api/auth/sessions/revoke-others").status_code == 403
    assert c2.post("/api/auth/sudo/verify", json={"password": "Password123"}).json()["sudo_active"] is True
    assert c2.post("/api/auth/sessions/revoke-others").status_code == 200

    # Sessions list returns current session
    sessions = c2.get("/api/auth/sessions").json()["sessions"]
    assert len(sessions) >= 1 and sessions[0]["is_current"] is True

    # PAT creation shows one-time secret, list hides secret
    pat = c2.post("/api/auth/tokens", json={"name": "cursor-laptop", "kind": "cli", "ttl_days": 30}).json()
    assert pat["token"].startswith("gr_cli_")
    listed = c2.get("/api/auth/tokens").json()["tokens"]
    assert len(listed) == 1 and "token" not in listed[0]
    assert c2.post("/api/auth/tokens/revoke-all").json()["revoked"] == 1

    # BYOK verify checks sk-ant- before sk- and auto-trims
    r_byok = c2.post("/api/providers/verify", json={"provider": "openai", "api_key": "  sk-ant-secret12345  "})
    assert r_byok.status_code == 200
    assert r_byok.json()["detected"] == "anthropic"
    assert r_byok.json()["ok"] is False
    assert r_byok.json()["error_code"] == "too_short"
    r_byok_short = c2.post("/api/providers/verify", json={"provider": "gemini", "api_key": "12345"})
    assert r_byok_short.status_code == 200
    assert r_byok_short.json()["ok"] is False
    assert r_byok_short.json()["error_code"] == "bad_prefix"

    # DO_NOT_TRACK=1 enforces telemetry_opt_in=False
    prefs = c2.patch("/api/auth/preferences", json={"telemetry_opt_in": True, "cost_cap_80_email": False}).json()
    assert prefs["dnt_enforced"] is True
    assert prefs["telemetry_opt_in"] is False
    assert prefs["cost_cap_80_email"] is False

    # Customer portal honest unconfigured response
    portal = c2.get("/api/billing/customer-portal").json()
    assert portal["configured"] is False

    # GDPR export produces valid zip without password_hash
    r_zip = c2.get("/api/auth/gdpr-export")
    assert r_zip.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
        names = set(zf.namelist())
        assert {"account.json", "billing_summary.json", "workspaces_and_clients.json", "README_GDPR_ART15.txt"} <= names
        acc_text = zf.read("account.json").decode("utf-8")
        assert "prof@example.com" in acc_text
        assert "password_hash" not in acc_text

    # Logout sets Clear-Site-Data
    r_out = c2.post("/api/auth/logout")
    assert r_out.status_code == 200
    assert "Clear-Site-Data" in r_out.headers
