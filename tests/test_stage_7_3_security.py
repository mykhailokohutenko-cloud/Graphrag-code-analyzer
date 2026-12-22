from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from graphrag_analyzer.providers.local import HashEmbeddingProvider
from graphrag_analyzer.retrieval.engine import index_repository
from graphrag_analyzer.web.app import create_app


class TestStage73SecurityHardening(unittest.TestCase):
    def test_cross_tenant_graph_node_mcp_and_job_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            public_repo = Path(tmp) / "public_demo"
            public_repo.mkdir()
            (public_repo / "pub.py").write_text("def public_func(): return 1\n", encoding="utf-8")
            index_repository(repo_path=public_repo, provider=HashEmbeddingProvider())

            alice_repo = Path(tmp) / "alice_secret"
            alice_repo.mkdir()
            (alice_repo / "secret.py").write_text("def alice_top_secret(): return 999\n", encoding="utf-8")

            app = create_app(repo_path=public_repo, default_provider="hash", workspaces_dir=Path(tmp) / "ws")
            c_alice = TestClient(app)
            c_bob = TestClient(app)
            c_guest = TestClient(app)

            c_alice.post("/api/auth/register", json={"email": "alice@sec.dev", "password": "password123"})
            c_bob.post("/api/auth/register", json={"email": "bob@sec.dev", "password": "password456"})

            # Alice connects her private project
            r_add = c_alice.post(
                "/api/projects/local",
                json={"path": str(alice_repo), "name": "alice-secret", "provider": "hash"},
            )
            self.assertEqual(r_add.status_code, 200)
            alice_pid = r_add.json()["project"]["id"]
            alice_jid = r_add.json()["job_id"]

            # Wait for Alice's indexing job to finish
            for _ in range(40):
                if c_alice.get(f"/api/jobs/{alice_jid}").json()["status"] in ("completed", "failed"):
                    break
                time.sleep(0.05)

            # 1. Alice sees her own private node in /api/graph
            alice_nodes = [n["name"] for n in c_alice.get("/api/graph").json()["nodes"]]
            self.assertIn("alice_top_secret", alice_nodes)

            # 2. Bob and Guest MUST NOT see Alice's private graph or nodes!
            bob_nodes = [n["name"] for n in c_bob.get("/api/graph").json()["nodes"]]
            guest_nodes = [n["name"] for n in c_guest.get("/api/graph").json()["nodes"]]
            self.assertNotIn("alice_top_secret", bob_nodes)
            self.assertNotIn("alice_top_secret", guest_nodes)
            self.assertIn("public_func", bob_nodes)

            # 3. IDOR checks: Bob cannot access Alice's MCP config, watcher, or job status
            self.assertEqual(c_bob.get(f"/api/projects/{alice_pid}/mcp-config").status_code, 404)
            self.assertEqual(c_bob.get(f"/api/jobs/{alice_jid}").status_code, 404)
            self.assertEqual(c_bob.post(f"/api/projects/{alice_pid}/watch", json={"enabled": True}).status_code, 404)

    def test_cloud_mode_ssrf_base_url_guest_401_413_and_masked_health(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "demo"
            root.mkdir()
            (root / "a.py").write_text("def a(): return 1\n", encoding="utf-8")

            app = create_app(
                repo_path=root,
                default_provider="hash",
                workspaces_dir=Path(tmp) / "ws",
                cloud_mode=True,
            )
            client = TestClient(app)

            # 1. /api/health masks raw server filesystem paths in cloud mode
            health = client.get("/api/health").json()
            self.assertEqual(health["repo_path"], "")
            self.assertEqual(health["db_path"], "")

            # 2. Guest cannot add GitHub projects in cloud mode (401)
            r_guest = client.post(
                "/api/projects/github",
                json={"url": "https://github.com/encode/httpx", "provider": "hash"},
            )
            self.assertEqual(r_guest.status_code, 401)

            # 3. SSRF via base_url blocked in cloud mode (400)
            r_ssrf = client.post(
                "/api/query",
                json={"query": "test", "provider": "hash", "base_url": "http://169.254.169.254/latest/meta-data"},
            )
            self.assertEqual(r_ssrf.status_code, 400)

            # 4. Oversize Content-Length rejected with 413 before reading body
            r_big = client.post(
                "/api/support/chat",
                headers={"Content-Length": str(20 * 1024 * 1024), "Content-Type": "application/json"},
                content=b"{}",
            )
            self.assertEqual(r_big.status_code, 413)

            # 5. /docs & /openapi.json disabled in cloud mode + HSTS header present
            r_docs = client.get("/docs")
            self.assertEqual(r_docs.status_code, 404)
            self.assertIn("strict-transport-security", r_docs.headers)

            # 6. Anonymous mutations blocked in cloud mode (401)
            self.assertEqual(client.post("/api/index", json={"provider": "hash"}).status_code, 401)
            self.assertEqual(
                client.post("/api/audit/ignore", json={"rule_id": "R1", "node_id": "N1"}).status_code,
                401,
            )

    def test_rate_limiter_evicts_stale_keys(self) -> None:
        from graphrag_analyzer.web.security import SlidingWindowRateLimiter

        lim = SlidingWindowRateLimiter(max_requests=2, window_sec=60.0, max_keys=128)
        for i in range(150):
            ok, _ = lim.allow(f"ip-{i}")
            self.assertTrue(ok)
        self.assertLessEqual(len(lim._hits), 128)

    def test_paddle_webhook_rejects_expired_timestamp(self) -> None:
        import hashlib
        import hmac
        import os
        import time

        old_secret = os.environ.get("PADDLE_WEBHOOK_SECRET")
        os.environ["PADDLE_WEBHOOK_SECRET"] = "test_paddle_secret"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp) / "repo"
                repo.mkdir()
                app = create_app(
                    repo_path=repo,
                    db_path=Path(tmp) / "index.db",
                    workspaces_dir=Path(tmp) / "ws",
                    cloud_mode=True,
                )
                client = TestClient(app)
                old_ts = str(int(time.time()) - 3600)
                body = b'{"event_id":"evt_1","event_type":"transaction.completed"}'
                sig = hmac.new(b"test_paddle_secret", f"{old_ts}:{body.decode()}".encode(), hashlib.sha256).hexdigest()
                resp = client.post(
                    "/api/billing/paddle/webhook",
                    headers={"paddle-signature": f"ts={old_ts};h1={sig}", "content-type": "application/json"},
                    content=body,
                )
                self.assertEqual(resp.status_code, 401)
        finally:
            if old_secret is None:
                os.environ.pop("PADDLE_WEBHOOK_SECRET", None)
            else:
                os.environ["PADDLE_WEBHOOK_SECRET"] = old_secret


if __name__ == "__main__":
    unittest.main()
