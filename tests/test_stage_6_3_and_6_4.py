from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from graphrag_analyzer.web.app import create_app


class TestStage63And64OAuthAndSecurity(unittest.TestCase):
    def test_oauth_providers_and_mocked_github_callback_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "demo"
            root.mkdir()
            (root / "a.py").write_text("def a(): return 1\n", encoding="utf-8")
            ws_dir = Path(tmp) / "workspaces"

            # Without env keys -> configured=False, /start returns 503
            with patch.dict(os.environ, {"GITHUB_OAUTH_CLIENT_ID": "", "GITHUB_OAUTH_CLIENT_SECRET": ""}, clear=False):
                app = create_app(repo_path=root, default_provider="hash", workspaces_dir=ws_dir)
                client = TestClient(app)
                r_prov = client.get("/api/auth/oauth/providers")
                self.assertEqual(r_prov.status_code, 200)
                gh = next(p for p in r_prov.json()["providers"] if p["id"] == "github")
                self.assertFalse(gh["configured"])
                self.assertEqual(client.get("/api/auth/oauth/github/start", follow_redirects=False).status_code, 503)

            # With env keys -> /start redirects to GitHub with CSRF state; callback sets session cookie
            env_vars = {
                "GITHUB_OAUTH_CLIENT_ID": "gh_test_id",
                "GITHUB_OAUTH_CLIENT_SECRET": "gh_test_secret",
            }
            with patch.dict(os.environ, env_vars, clear=False):
                app = create_app(repo_path=root, default_provider="hash", workspaces_dir=ws_dir)
                client = TestClient(app)

                r_start = client.get("/api/auth/oauth/github/start", follow_redirects=False)
                self.assertEqual(r_start.status_code, 302)
                loc = r_start.headers["location"]
                self.assertIn("github.com/login/oauth/authorize", loc)
                state_val = loc.split("state=")[1].split("&")[0]

                # Invalid state rejected
                r_bad_state = client.get("/api/auth/oauth/github/callback?code=abc&state=wrong")
                self.assertEqual(r_bad_state.status_code, 400)

                tok_resp = MagicMock()
                tok_resp.json.return_value = {"access_token": "gho_fake_token"}
                prof_resp = MagicMock()
                prof_resp.json.return_value = {
                    "id": 99123,
                    "login": "octodev",
                    "name": "Octo Dev",
                    "email": "octo@example.com",
                }
                with (
                    patch("httpx.Client.post", return_value=tok_resp),
                    patch("httpx.Client.get", return_value=prof_resp),
                ):
                    r_cb = client.get(
                        f"/api/auth/oauth/github/callback?code=validcode&state={state_val}",
                        follow_redirects=False,
                    )
                self.assertEqual(r_cb.status_code, 302)

                r_me = client.get("/api/auth/me")
                self.assertTrue(r_me.json()["authenticated"])
                self.assertEqual(r_me.json()["user"]["email"], "octo@example.com")

    def test_free_tier_project_quota_cloud_mode_csp_and_rate_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "demo"
            root.mkdir()
            (root / "a.py").write_text("def a(): return 1\n", encoding="utf-8")
            ws_dir = Path(tmp) / "workspaces"

            # 1. Cloud mode blocks local folder indexing + sets CSP header
            app_cloud = create_app(
                repo_path=root,
                default_provider="hash",
                workspaces_dir=ws_dir,
                cloud_mode=True,
                auth_rate_limit=3,
            )
            c_cloud = TestClient(app_cloud)
            r_health = c_cloud.get("/api/health")
            self.assertIn("default-src 'self'", r_health.headers.get("Content-Security-Policy", ""))

            r_local_blocked = c_cloud.post("/api/projects/local", json={"path": str(root), "provider": "hash"})
            self.assertEqual(r_local_blocked.status_code, 403)
            self.assertEqual(c_cloud.post("/api/system/pick-folder").status_code, 403)

            # 2. Rate limiter triggers 429 on auth burst
            for _ in range(3):
                c_cloud.post("/api/auth/login", json={"email": "x@y.com", "password": "wrongpassword"})
            r_limited = c_cloud.post("/api/auth/login", json={"email": "x@y.com", "password": "wrongpassword"})
            self.assertEqual(r_limited.status_code, 429)

            # 3. Local mode allows unlimited local repos on Free Local; cloud_mode enforces 0 cloud spaces on Free
            app_local = create_app(repo_path=root, default_provider="hash", workspaces_dir=Path(tmp) / "ws2")
            c_user = TestClient(app_local)
            c_user.post(
                "/api/auth/register",
                json={"email": "quota@example.com", "password": "password123", "display_name": "Quota"},
            )
            job_ids = []
            for idx in range(4):
                sub = Path(tmp) / f"p_{idx}"
                sub.mkdir()
                (sub / "m.py").write_text(f"def f{idx}(): return {idx}\n", encoding="utf-8")
                r_ok = c_user.post("/api/projects/local", json={"path": str(sub), "provider": "hash"})
                self.assertEqual(r_ok.status_code, 200)
                job_ids.append(r_ok.json()["job_id"])

            # Wait for background indexing threads to finish before Windows temp cleanup
            for jid in job_ids:
                for _ in range(40):
                    st = c_user.get(f"/api/jobs/{jid}").json()["status"]
                    if st in ("completed", "failed"):
                        break
                    time.sleep(0.05)


if __name__ == "__main__":
    unittest.main()
