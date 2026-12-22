from __future__ import annotations

import io
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from graphrag_analyzer.web.app import create_app
from graphrag_analyzer.web.projects import ProjectError, validate_git_url


class TestSprint4A(unittest.TestCase):
    def _make_sample_zip(self, evil: bool = False) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            if evil:
                zf.writestr("../../escaped.py", "print('pwned')\n")
            else:
                zf.writestr("demo_pkg/core.py", "class Engine:\n    def run(self):\n        return self.stop()\n    def stop(self):\n        return True\n")
        return buf.getvalue()

    def test_git_url_validation_blocks_ssrf_and_non_https(self) -> None:
        self.assertEqual(
            validate_git_url("https://github.com/encode/httpx"),
            "https://github.com/encode/httpx",
        )
        for bad in (
            "http://github.com/encode/httpx",
            "https://127.0.0.1/repo.git",
            "https://localhost/repo.git",
            "file:///etc/passwd",
            "https://github.com/a/b;rm -rf /",
        ):
            with self.assertRaises(ProjectError):
                validate_git_url(bad)

    def test_zip_upload_blocks_zip_slip_and_indexes_valid_archive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "initial"
            root.mkdir()
            (root / "a.py").write_text("def a(): return 1\n", encoding="utf-8")
            ws_dir = Path(tmp) / "workspaces"

            app = create_app(repo_path=root, default_provider="hash", workspaces_dir=ws_dir)
            client = TestClient(app)

            # 1. Evil zip with ../ path traversal must be rejected (400)
            r_evil = client.post(
                "/api/projects/zip",
                files={"file": ("evil.zip", self._make_sample_zip(evil=True), "application/zip")},
                data={"provider": "hash"},
            )
            self.assertEqual(r_evil.status_code, 400)

            # 2. Valid zip unpacks and starts 2-phase background job
            r_ok = client.post(
                "/api/projects/zip",
                files={"file": ("demo.zip", self._make_sample_zip(evil=False), "application/zip")},
                data={"provider": "hash"},
            )
            self.assertEqual(r_ok.status_code, 200)
            payload = r_ok.json()
            self.assertIn("project", payload)
            self.assertIn("job_id", payload)

            # Wait briefly for background hash indexing job to finish
            job_id = payload["job_id"]
            status = None
            for _ in range(40):
                jr = client.get(f"/api/jobs/{job_id}")
                self.assertEqual(jr.status_code, 200)
                status = jr.json()
                if status["status"] in ("completed", "failed"):
                    break
                time.sleep(0.05)

            self.assertIsNotNone(status)
            assert status is not None
            self.assertEqual(status["status"], "completed")
            self.assertEqual(status["total_nodes"], 3)

            # 3. Verify project list, Top-N PageRank filter, and MCP config endpoint
            r_list = client.get("/api/projects")
            self.assertEqual(r_list.status_code, 200)
            self.assertGreaterEqual(len(r_list.json()["projects"]), 2)

            r_top = client.get("/api/graph", params={"top_n": 2})
            self.assertEqual(r_top.status_code, 200)
            g_top = r_top.json()
            self.assertEqual(len(g_top["nodes"]), 2)
            self.assertEqual(g_top["total_nodes_unfiltered"], 3)

            pid = payload["project"]["id"]
            r_mcp = client.get(f"/api/projects/{pid}/mcp-config")
            self.assertEqual(r_mcp.status_code, 200)
            self.assertIn("mcpServers", r_mcp.json())


if __name__ == "__main__":
    unittest.main()
