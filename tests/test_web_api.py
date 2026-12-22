from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from graphrag_analyzer.providers.local import HashEmbeddingProvider
from graphrag_analyzer.retrieval.engine import index_repository
from graphrag_analyzer.web.app import create_app


class TestWebAPI(unittest.TestCase):
    def _create_indexed_repo(self, root: Path) -> Path:
        (root / "engine.py").write_text(
            (
                "class Router:\n"
                "    def dispatch(self, path: str) -> str:\n"
                "        return self.handle(path)\n\n"
                "    def handle(self, path: str) -> str:\n"
                "        return path.upper()\n"
            ),
            encoding="utf-8",
        )
        db_path = root / ".graphrag" / "index.db"
        index_repository(root, db_path=db_path, provider=HashEmbeddingProvider())
        return db_path

    def test_health_models_graph_node_and_query_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = self._create_indexed_repo(root)
            app = create_app(repo_path=root, db_path=db_path, default_provider="hash")
            client = TestClient(app)

            # 1. Health & security headers
            r_health = client.get("/api/health")
            self.assertEqual(r_health.status_code, 200)
            self.assertEqual(r_health.headers.get("x-content-type-options"), "nosniff")
            self.assertEqual(r_health.headers.get("x-frame-options"), "DENY")
            self.assertEqual(r_health.json()["status"], "ok")

            # 2. Models catalog
            r_models = client.get("/api/models")
            self.assertEqual(r_models.status_code, 200)
            models = r_models.json()["models"]
            self.assertTrue(any(m["recommended"] and m["kind"] == "embedding" for m in models))

            # 3. Full graph payload
            r_graph = client.get("/api/graph")
            self.assertEqual(r_graph.status_code, 200)
            g_data = r_graph.json()
            self.assertEqual(g_data["summary"]["nodes_total"], 3)
            self.assertGreaterEqual(len(g_data["edges"]), 2)

            # 4. Node details + impact
            r_node = client.get("/api/node", params={"node_id": "engine.py::Router.handle"})
            self.assertEqual(r_node.status_code, 200)
            node_data = r_node.json()
            self.assertIn("path.upper()", node_data["node"]["code"])
            self.assertIn("engine.py::Router.dispatch", node_data["impact"]["matches"][0]["upstream_callers"])

            # 5. Topological query
            r_query = client.post(
                "/api/query",
                json={"query": "dispatch handle path", "provider": "hash", "hops": 1, "max_nodes": 3},
            )
            self.assertEqual(r_query.status_code, 200)
            q_data = r_query.json()
            self.assertGreater(len(q_data["selected_nodes"]), 0)
            self.assertIn("candidate_nodes", q_data)

            # 6. Index endpoint
            r_idx = client.post("/api/index", json={"provider": "hash", "force": False})
            self.assertEqual(r_idx.status_code, 200)
            self.assertEqual(r_idx.json()["total_nodes"], 3)

            # 7. Root serves SPA HTML
            r_root = client.get("/")
            self.assertEqual(r_root.status_code, 200)
            self.assertIn("text/html", r_root.headers.get("content-type", ""))

    def test_static_js_has_zero_innerhtml(self) -> None:
        web_dir = Path(__file__).resolve().parent.parent / "src" / "graphrag_analyzer" / "web"
        for sub in ("site", "desktop_ui", "shared"):
            sub_dir = web_dir / sub
            self.assertTrue(sub_dir.is_dir(), f"Missing {sub_dir}")
            for js_file in sub_dir.glob("*.js"):
                content = js_file.read_text(encoding="utf-8")
                self.assertNotIn("innerHTML", content, f"Forbidden innerHTML in {js_file.name}")
                self.assertNotIn("outerHTML", content, f"Forbidden outerHTML in {js_file.name}")
                self.assertNotIn("document.write", content, f"Forbidden document.write in {js_file.name}")


if __name__ == "__main__":
    unittest.main()
