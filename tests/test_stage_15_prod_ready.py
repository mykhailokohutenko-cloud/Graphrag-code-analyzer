from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from graphrag_analyzer.cli import main as cli_main
from graphrag_analyzer.web.app import create_app
from graphrag_analyzer.web.auth import AuthManager
from graphrag_analyzer.web.projects import ProjectManager, ProjectRecord


class Stage15ProdReadinessTests(unittest.TestCase):
    def test_license_verify_quota_and_paddle_csp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "sample"
            repo.mkdir()
            (repo / "app.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")

            app = create_app(
                repo_path=repo,
                db_path=root / "index.db",
                workspaces_dir=root / "ws",
                default_provider="hash",
                cloud_mode=False,
            )
            client = TestClient(app)

            # Check CSP includes Paddle CDN
            r_health = client.get("/api/health")
            self.assertEqual(r_health.status_code, 200)
            csp = r_health.headers.get("content-security-policy", "")
            self.assertIn("https://cdn.paddle.com", csp)

            # Register user and check quota payload in /api/auth/me
            r_reg = client.post(
                "/api/auth/register",
                json={"email": "founder@example.org", "password": "Password123!", "display_name": "Founder"},
            )
            self.assertEqual(r_reg.status_code, 200)
            me = client.get("/api/auth/me").json()
            self.assertTrue(me["authenticated"])
            self.assertEqual(me["quota"]["plan"], "free")
            self.assertEqual(me["quota"]["ai_audits_used"], 0)
            self.assertEqual(me["quota"]["ai_audits_limit"], 5)

            # Tampered license key rejected
            r_bad = client.post("/api/license/verify", json={"license_key": "GR-LOCAL-bad.0000000000000000"})
            self.assertEqual(r_bad.status_code, 400)

            # Valid signed Local Lifetime key activates scale plan & returns 7-day offline token
            valid_key = AuthManager.generate_license_key("founder@example.org", plan="scale")
            r_ok = client.post("/api/license/verify", json={"license_key": valid_key})
            self.assertEqual(r_ok.status_code, 200)
            body = r_ok.json()
            self.assertTrue(body["ok"])
            self.assertEqual(body["plan"], "cloud_freelance")
            self.assertTrue(body["offline_token"].startswith("GR-OFF-"))

            me_after = client.get("/api/auth/me").json()
            self.assertEqual(me_after["user"]["plan"], "cloud_freelance")
            self.assertTrue(me_after["quota"]["can_use_byok"])

    def test_password_reset_and_bruteforce_lockout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "sample"
            repo.mkdir()
            (repo / "m.py").write_text("x = 1\n", encoding="utf-8")

            app = create_app(
                repo_path=repo,
                db_path=root / "index.db",
                workspaces_dir=root / "ws",
                default_provider="hash",
                cloud_mode=False,
                auth_rate_limit=100,
            )
            client = TestClient(app)

            r_reg = client.post(
                "/api/auth/register",
                json={"email": "sec@example.org", "password": "OldPassword1!", "display_name": "Sec"},
            )
            self.assertEqual(r_reg.status_code, 200)

            # Trigger 5 failed logins -> lockout on 5th/6th
            for _ in range(5):
                r_fail = client.post(
                    "/api/auth/login",
                    json={"email": "sec@example.org", "password": "WrongPassword9!"},
                )
                self.assertEqual(r_fail.status_code, 401)
            r_locked = client.post(
                "/api/auth/login",
                json={"email": "sec@example.org", "password": "OldPassword1!"},
            )
            self.assertEqual(r_locked.status_code, 401)
            self.assertIn("Слишком много", r_locked.json()["detail"])

            # Password reset clears lockout and updates password
            r_fp = client.post("/api/auth/forgot-password", json={"email": "sec@example.org"})
            self.assertEqual(r_fp.status_code, 200)
            code = r_fp.json().get("dev_reset_code")
            self.assertTrue(code and len(code) == 6)

            r_rp = client.post(
                "/api/auth/reset-password",
                json={"email": "sec@example.org", "code": code, "new_password": "NewPassword9!"},
            )
            self.assertEqual(r_rp.status_code, 200)

            r_login_new = client.post(
                "/api/auth/login",
                json={"email": "sec@example.org", "password": "NewPassword9!"},
            )
            self.assertEqual(r_login_new.status_code, 200)

    def test_cli_check_gate_and_stale_workspace_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clean_repo = root / "clean_repo"
            clean_repo.mkdir()
            (clean_repo / "ok.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")

            bad_repo = root / "bad_repo"
            bad_repo.mkdir()
            (bad_repo / "vuln.py").write_text("def run(cmd):\n    return eval(cmd)\n", encoding="utf-8")

            self.assertEqual(cli_main(["check", str(clean_repo), "--fail-on-critical"]), 0)
            self.assertEqual(cli_main(["check", str(bad_repo), "--fail-on-critical"]), 1)

            # Stale temp project cleanup
            pm = ProjectManager(workspaces_dir=root / "ws", initial_repo=clean_repo, initial_db=root / "d.db")
            stale_dir = root / "ws" / "stale_zip_1"
            stale_dir.mkdir(parents=True)
            (stale_dir / "a.py").write_text("x=1\n", encoding="utf-8")
            pm._projects["stale_zip_1"] = ProjectRecord(
                id="stale_zip_1",
                name="stale",
                source_type="zip",
                repo_path=str(stale_dir),
                db_path=str(stale_dir / "index.db"),
                created_at=time.time() - 48 * 3600,
            )
            removed = pm.cleanup_stale_temp_projects(max_age_hours=24.0)
            self.assertEqual(removed, 1)
            self.assertFalse(stale_dir.exists())


if __name__ == "__main__":
    unittest.main()
