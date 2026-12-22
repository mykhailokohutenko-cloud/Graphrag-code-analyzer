from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from graphrag_analyzer.web.app import create_app


def test_registration_validation_name_email_password_and_terms(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("def a():\n    return 1\n", encoding="utf-8")

    app = create_app(
        repo_path=repo,
        db_path=tmp_path / "idx.db",
        default_provider="hash",
        workspaces_dir=tmp_path / "ws",
        cloud_mode=False,
    )
    client = TestClient(app)

    # 1) Reject missing Terms acceptance
    r_terms = client.post(
        "/api/auth/register",
        json={"email": "u1@example.com", "password": "Password123", "display_name": "Михайло", "accept_terms": False},
    )
    assert r_terms.status_code == 400

    # 2) Reject link/HTML in display_name
    r_link = client.post(
        "/api/auth/register",
        json={"email": "u1@example.com", "password": "Password123", "display_name": "https://evil.com", "accept_terms": True},
    )
    assert r_link.status_code == 400

    # 3) Reject short display_name (<2)
    r_short = client.post(
        "/api/auth/register",
        json={"email": "u1@example.com", "password": "Password123", "display_name": "A", "accept_terms": True},
    )
    assert r_short.status_code == 400

    # 4) Reject password containing email prefix
    r_pw_email = client.post(
        "/api/auth/register",
        json={"email": "developer@example.com", "password": "developer123", "display_name": "Dev", "accept_terms": True},
    )
    assert r_pw_email.status_code == 400

    # 5) Accept Cyrillic name + valid password + terms
    r_ok = client.post(
        "/api/auth/register",
        json={"email": "dev_cyr@example.com", "password": "StrongPass123", "display_name": "Михайло Когутенко", "accept_terms": True},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["user"]["display_name"] == "Михайло Когутенко"


def test_password_reset_lockout_and_session_revocation(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("def b():\n    return 2\n", encoding="utf-8")

    app = create_app(
        repo_path=repo,
        db_path=tmp_path / "idx.db",
        default_provider="hash",
        workspaces_dir=tmp_path / "ws",
        cloud_mode=False,
        auth_rate_limit=50,
    )
    c1 = TestClient(app)
    c1.post(
        "/api/auth/register",
        json={"email": "reset@example.com", "password": "OldPassword123", "display_name": "Reset User", "accept_terms": True},
    )
    assert c1.get("/api/auth/me").json()["authenticated"] is True

    # Unknown email still returns 200 (no account enumeration)
    r_unk = c1.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert r_unk.status_code == 200
    assert "dev_reset_code" not in r_unk.json()

    # Valid email receives dev_reset_code in local mode
    r_req = c1.post("/api/auth/forgot-password", json={"email": "reset@example.com"})
    assert r_req.status_code == 200
    code = r_req.json()["dev_reset_code"]
    assert len(code) == 6

    # 5 wrong attempts burn the reset code
    for _ in range(5):
        r_bad = c1.post("/api/auth/reset-password", json={"email": "reset@example.com", "code": "000000", "new_password": "NewPassword123"})
        assert r_bad.status_code == 400
    r_burned = c1.post("/api/auth/reset-password", json={"email": "reset@example.com", "code": code, "new_password": "NewPassword123"})
    assert r_burned.status_code == 400

    # Request fresh code and confirm reset
    code2 = c1.post("/api/auth/forgot-password", json={"email": "reset@example.com"}).json()["dev_reset_code"]
    r_done = c1.post("/api/auth/reset-password", json={"email": "reset@example.com", "code": code2, "new_password": "NewPassword123"})
    assert r_done.status_code == 200

    # Old session was revoked
    assert c1.get("/api/auth/me").json()["authenticated"] is False

    # Login with new password succeeds
    r_login = c1.post("/api/auth/login", json={"email": "reset@example.com", "password": "NewPassword123"})
    assert r_login.status_code == 200

    # Update profile display name
    r_bad_name = c1.patch("/api/auth/profile", json={"display_name": "https://spam.link"})
    assert r_bad_name.status_code == 400
    r_ok_name = c1.patch("/api/auth/profile", json={"display_name": "Bruce Wayne"})
    assert r_ok_name.status_code == 200
    assert r_ok_name.json()["user"]["display_name"] == "Bruce Wayne"

    # Change password keeps current session & rejects wrong current password
    r_bad_pw = c1.post("/api/auth/change-password", json={"current_password": "Wrong123", "new_password": "FinalPassword123"})
    assert r_bad_pw.status_code == 400
    r_ok_pw = c1.post("/api/auth/change-password", json={"current_password": "NewPassword123", "new_password": "FinalPassword123"})
    assert r_ok_pw.status_code == 200
    assert c1.get("/api/auth/me").json()["authenticated"] is True

    # Delete account requires matching email confirmation
    r_bad_del = c1.post("/api/auth/delete-account", json={"confirm_email": "wrong@example.com"})
    assert r_bad_del.status_code == 400
    r_ok_del = c1.post("/api/auth/delete-account", json={"confirm_email": "reset@example.com"})
    assert r_ok_del.status_code == 200
    assert c1.get("/api/auth/me").json()["authenticated"] is False
