from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from graphrag_analyzer.web.app import create_app


class TestStage52AuthAndBilling(unittest.TestCase):
    def test_register_login_me_logout_and_project_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "demo"
            root.mkdir()
            (root / "demo.py").write_text("def demo(): return 1\n", encoding="utf-8")

            repo_a = Path(tmp) / "repo_a"
            repo_a.mkdir()
            (repo_a / "a.py").write_text("def secret_a(): return 42\n", encoding="utf-8")

            ws_dir = Path(tmp) / "workspaces"
            app = create_app(repo_path=root, default_provider="hash", workspaces_dir=ws_dir)

            client_a = TestClient(app)
            client_b = TestClient(app)

            # Guest check
            r_me_guest = client_a.get("/api/auth/me")
            self.assertEqual(r_me_guest.status_code, 200)
            self.assertFalse(r_me_guest.json()["authenticated"])

            # Billing plans accessible, checkout preview requires auth
            r_plans = client_a.get("/api/billing/plans")
            self.assertEqual(r_plans.status_code, 200)
            plan_ids = [p["id"] for p in r_plans.json()["plans"]]
            self.assertIn("free", plan_ids)
            self.assertIn("solo_pro", plan_ids)

            r_checkout_guest = client_a.post("/api/billing/checkout-preview", json={"plan_id": "pro"})
            self.assertEqual(r_checkout_guest.status_code, 401)

            # Short password rejected
            r_short = client_a.post(
                "/api/auth/register",
                json={"email": "alice@example.com", "password": "123", "display_name": "Alice"},
            )
            self.assertEqual(r_short.status_code, 400)

            # Register Alice (sets HttpOnly session cookie)
            r_reg_a = client_a.post(
                "/api/auth/register",
                json={"email": "alice@example.com", "password": "password123", "display_name": "Alice"},
            )
            self.assertEqual(r_reg_a.status_code, 200)
            self.assertEqual(r_reg_a.json()["user"]["email"], "alice@example.com")
            self.assertEqual(r_reg_a.json()["user"]["plan"], "free")

            # Duplicate email rejected
            r_dup = client_b.post(
                "/api/auth/register",
                json={"email": "alice@example.com", "password": "password123"},
            )
            self.assertEqual(r_dup.status_code, 400)

            # Alice adds a private local project
            r_add = client_a.post(
                "/api/projects/local",
                json={"path": str(repo_a), "name": "alice-private", "provider": "hash"},
            )
            self.assertEqual(r_add.status_code, 200)
            alice_names = [p["name"] for p in client_a.get("/api/projects").json()["projects"]]
            self.assertIn("alice-private", alice_names)

            # Bob registers and MUST NOT see Alice's private project
            r_reg_b = client_b.post(
                "/api/auth/register",
                json={"email": "bob@example.com", "password": "password456", "display_name": "Bob"},
            )
            self.assertEqual(r_reg_b.status_code, 200)
            bob_names = [p["name"] for p in client_b.get("/api/projects").json()["projects"]]
            self.assertNotIn("alice-private", bob_names)
            self.assertIn("demo", bob_names)

            # Authenticated checkout preview works
            r_checkout = client_a.post("/api/billing/checkout-preview", json={"plan_id": "pro"})
            self.assertEqual(r_checkout.status_code, 200)
            self.assertEqual(r_checkout.json()["status"], "payment_gateway_pending")

            # Logout clears session
            r_logout = client_a.post("/api/auth/logout")
            self.assertEqual(r_logout.status_code, 200)
            self.assertFalse(client_a.get("/api/auth/me").json()["authenticated"])

            # Re-login works
            r_login = client_a.post(
                "/api/auth/login",
                json={"email": "alice@example.com", "password": "password123"},
            )
            self.assertEqual(r_login.status_code, 200)
            self.assertTrue(client_a.get("/api/auth/me").json()["authenticated"])


if __name__ == "__main__":
    unittest.main()
