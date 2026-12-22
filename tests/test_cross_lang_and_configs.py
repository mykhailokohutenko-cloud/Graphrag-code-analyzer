from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from graphrag_analyzer.graph.builder import build_graph
from graphrag_analyzer.parsers.multi import MultiLanguageParser


class TestCrossLangAndConfigs(unittest.TestCase):
    def test_cross_language_http_route_linking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text(
                "from fastapi import FastAPI\n"
                "app = FastAPI()\n\n"
                "@app.get('/api/users/{user_id}')\n"
                "def get_user(user_id: str) -> dict:\n"
                "    return {'id': user_id}\n",
                encoding="utf-8",
            )
            (root / "client.js").write_text(
                "async function loadUser(id) {\n"
                "  const res = await fetch('/api/users/${id}?full=1');\n"
                "  return res.json();\n"
                "}\n",
                encoding="utf-8",
            )
            parsed = MultiLanguageParser().parse_directory(root)
            g = build_graph(parsed)
            self.assertTrue(g.has_edge("client.js::loadUser", "app.py::get_user"))

    def test_config_infra_parser_handles_dockerfile_compose_workflow_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Dockerfile").write_text("FROM python:3.11-slim\nEXPOSE 8010\n", encoding="utf-8")
            (root / "docker-compose.yml").write_text(
                "services:\n  web:\n    build: .\n    ports:\n      - '8010:8010'\n",
                encoding="utf-8",
            )
            wf_dir = root / ".github" / "workflows"
            wf_dir.mkdir(parents=True)
            (wf_dir / "ci.yml").write_text(
                "jobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - name: Run pytest\n        run: pytest\n",
                encoding="utf-8",
            )
            (root / "pyproject.toml").write_text(
                "[project]\nname = 'demo-app'\ndependencies = ['fastapi']\n",
                encoding="utf-8",
            )

            parsed = MultiLanguageParser().parse_directory(root)
            g = build_graph(parsed)
            ids = set(g.nodes())
            self.assertIn("Dockerfile::Dockerfile", ids)
            self.assertIn("docker-compose.yml::service:web", ids)
            self.assertIn(".github/workflows/ci.yml::job:test", ids)
            self.assertIn("pyproject.toml::project:demo-app", ids)


if __name__ == "__main__":
    unittest.main()
