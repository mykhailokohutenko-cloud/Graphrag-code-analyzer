from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from graphrag_analyzer.providers.discovery import detect_provider_from_key
from graphrag_analyzer.providers.local import HashEmbeddingProvider
from graphrag_analyzer.retrieval.engine import index_repository
from graphrag_analyzer.web.app import create_app


class Stage10BAuthBillingByokTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo = self.root / "demo_repo"
        self.repo.mkdir()
        (self.repo / "app.py").write_text("def start():\n    return 1\n", encoding="utf-8")
        index_repository(repo_path=self.repo, provider=HashEmbeddingProvider())

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_disposable_email_weak_password_and_6_digit_verification(self) -> None:
        app = create_app(repo_path=self.repo, default_provider="hash", workspaces_dir=self.root / "ws")
        client = TestClient(app, base_url="https://testserver")

        # Disposable email rejected
        r_disp = client.post("/api/auth/register", json={"email": "bot@mailinator.com", "password": "StrongPass123!"})
        self.assertEqual(r_disp.status_code, 400)

        # Weak password (no digits) rejected
        r_weak = client.post("/api/auth/register", json={"email": "real@company.com", "password": "onlyletters"})
        self.assertEqual(r_weak.status_code, 400)

        # Valid registration returns 6-digit dev code
        r_ok = client.post("/api/auth/register", json={"email": "real@company.com", "password": "StrongPass123!"})
        self.assertEqual(r_ok.status_code, 200)
        data = r_ok.json()
        self.assertFalse(data["user"]["email_verified"])
        code = data.get("dev_verification_code", "")
        self.assertEqual(len(code), 6)

        # Wrong code fails
        r_bad = client.post("/api/auth/verify-email", json={"code": "000000"})
        self.assertEqual(r_bad.status_code, 400)

        # Correct code verifies email
        r_ver = client.post("/api/auth/verify-email", json={"code": code})
        self.assertEqual(r_ver.status_code, 200)
        self.assertTrue(r_ver.json()["user"]["email_verified"])

    def test_three_tiers_paddle_webhook_and_cloud_byok_gating(self) -> None:
        app = create_app(
            repo_path=self.repo,
            default_provider="hash",
            workspaces_dir=self.root / "ws_cloud",
            cloud_mode=True,
        )
        client = TestClient(app, base_url="https://testserver")

        plans = client.get("/api/billing/plans").json()["plans"]
        plan_map = {p["id"]: p for p in plans}
        self.assertEqual(plan_map["free"]["price_monthly_usd"], 0)
        self.assertEqual(plan_map["solo_pro"]["price_monthly_usd"], 15)
        self.assertEqual(plan_map["cloud_freelance"]["price_monthly_usd"], 29)
        self.assertFalse(plan_map["free"]["can_use_byok"])
        self.assertTrue(plan_map["cloud_freelance"]["can_use_byok"])

        # Register Free user -> BYOK blocked in cloud_mode (403)
        reg = client.post("/api/auth/register", json={"email": "founder@startup.io", "password": "StrongPass123!"})
        self.assertEqual(reg.status_code, 200)
        r_byok_denied = client.post(
            "/api/providers/detect",
            json={"api_key": "AIzaSyFakeKeyForTest123456"},
        )
        self.assertEqual(r_byok_denied.status_code, 403)

        # Paddle webhook upgrades user to 'scale' with valid HMAC-SHA256 signature
        secret = "pdl_whsec_test_12345"
        body = json.dumps(
            {
                "event_type": "subscription.activated",
                "data": {"custom_data": {"user_email": "founder@startup.io", "plan_id": "scale"}},
            }
        )
        import time

        ts = str(int(time.time()))
        sig = hmac.new(secret.encode(), f"{ts}:{body}".encode(), hashlib.sha256).hexdigest()
        with patch.dict(os.environ, {"PADDLE_WEBHOOK_SECRET": secret}):
            wh_resp = client.post(
                "/api/billing/paddle/webhook",
                content=body,
                headers={"Paddle-Signature": f"ts={ts};h1={sig}", "Content-Type": "application/json"},
            )
            self.assertEqual(wh_resp.status_code, 200)

        # Verify user plan is now 'cloud_freelance' (legacy 'scale' alias) and BYOK detect endpoint works
        me = client.get("/api/auth/me").json()["user"]
        self.assertEqual(me["plan"], "cloud_freelance")
        r_unknown = client.post("/api/providers/detect", json={"api_key": "unknown_custom_provider_key_999"})
        self.assertEqual(r_unknown.status_code, 200)
        self.assertTrue(r_unknown.json()["needs_base_url"])

    def test_provider_prefix_auto_detection(self) -> None:
        self.assertEqual(detect_provider_from_key("AIzaSy1234567890")["provider"], "gemini")
        self.assertEqual(detect_provider_from_key("sk-proj-1234567890")["provider"], "openai")
        self.assertEqual(detect_provider_from_key("sk-or-v1-1234567890")["label"], "OpenRouter (OpenAI-compatible)")
        self.assertEqual(detect_provider_from_key("custom_xyz_987654")["provider"], "custom_openai")

    def test_document_knowledge_parser_builds_graph_from_md_and_txt(self) -> None:
        docs_dir = self.root / "essays_folder"
        docs_dir.mkdir()
        (docs_dir / "intro.md").write_text(
            "# Introduction\nSee also [[architecture]] and [details](notes.txt).\n\n"
            "## Goals\nBuild a clean knowledge graph.\n",
            encoding="utf-8",
        )
        (docs_dir / "architecture.md").write_text(
            "# Architecture\nCore design decisions.\n",
            encoding="utf-8",
        )
        (docs_dir / "notes.txt").write_text(
            "First paragraph of plain text notes.\n\nSecond paragraph with key takeaways.\n",
            encoding="utf-8",
        )
        stats = index_repository(repo_path=docs_dir, provider=HashEmbeddingProvider())
        self.assertEqual(stats.files_scanned, 3)
        self.assertGreaterEqual(stats.total_nodes, 6)
        self.assertGreaterEqual(stats.total_edges, 3)

    def test_portable_mcp_in_cloud_mode_and_local_cli_init(self) -> None:
        # 1. Cloud mode MCP config never leaks server filesystem paths
        app_cloud = create_app(
            repo_path=self.repo,
            default_provider="hash",
            workspaces_dir=self.root / "ws_mcp",
            cloud_mode=True,
        )
        client = TestClient(app_cloud)
        projs = client.get("/api/projects").json()["projects"]
        pid = projs[0]["id"]
        mcp = client.get(f"/api/projects/{pid}/mcp-config").json()
        self.assertTrue(mcp["portable"])
        args_list = next(iter(mcp["mcpServers"].values()))["args"]
        self.assertIn("${workspaceFolder}", args_list)
        self.assertNotIn(str(self.repo), " ".join(args_list))

        # 2. Local CLI `init` creates .graphrag/ with index.db, CATALOG.md, and mcp.json
        from graphrag_analyzer.cli import main as cli_main

        rc = cli_main(["init", str(self.repo), "--provider", "hash", "--lang", "en"])
        self.assertEqual(rc, 0)
        gdir = self.repo / ".graphrag"
        self.assertTrue((gdir / "index.db").is_file())
        self.assertTrue((gdir / "CATALOG.md").is_file())
        self.assertTrue((gdir / "mcp.json").is_file())
        catalog_text = (gdir / "CATALOG.md").read_text(encoding="utf-8")
        self.assertIn("```mermaid", catalog_text)


if __name__ == "__main__":
    unittest.main()
