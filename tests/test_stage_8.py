from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from graphrag_analyzer.providers.local import HashEmbeddingProvider
from graphrag_analyzer.retrieval.engine import index_repository
from graphrag_analyzer.web.app import create_app


class TestStage8HumanizerAndBrief(unittest.TestCase):
    def test_graph_node_and_brief_return_localized_human_titles_and_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "demo_app"
            root.mkdir()
            (root / "auth.py").write_text(
                'def register_user(email, password):\n    """Create a new user account."""\n    return True\n',
                encoding="utf-8",
            )
            (root / "storage.py").write_text(
                "class SQLiteStore:\n    def save_graph(self):\n        return True\n",
                encoding="utf-8",
            )
            index_repository(repo_path=root, provider=HashEmbeddingProvider())

            app = create_app(repo_path=root, default_provider="hash", workspaces_dir=Path(tmp) / "ws")
            client = TestClient(app)

            # 1. /api/graph includes human_title & human_summary in RU / UK / EN
            g_ru = client.get("/api/graph", params={"lang": "ru"}).json()
            reg_node = next(n for n in g_ru["nodes"] if n["name"] == "register_user")
            self.assertIn("Регистрация", reg_node["human_title"])
            self.assertIn("Create a new user account", reg_node["human_summary"])

            g_uk = client.get("/api/graph", params={"lang": "uk"}).json()
            reg_uk = next(n for n in g_uk["nodes"] if n["name"] == "register_user")
            self.assertIn("Реєстрація", reg_uk["human_title"])

            # 2. /api/brief returns structured subsystems, core_hubs & Markdown passport
            brief_ru = client.get("/api/brief", params={"lang": "ru"}).json()
            self.assertIn("Архитектурный паспорт проекта", brief_ru["title"])
            self.assertGreaterEqual(len(brief_ru["subsystems"]), 1)
            self.assertIn("# Архитектурный паспорт проекта", brief_ru["markdown"])

            brief_en = client.get("/api/brief", params={"lang": "en"}).json()
            self.assertIn("Architecture Brief", brief_en["title"])


if __name__ == "__main__":
    unittest.main()
