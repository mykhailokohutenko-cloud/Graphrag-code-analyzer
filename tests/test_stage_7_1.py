from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from graphrag_analyzer.providers.local import HashEmbeddingProvider
from graphrag_analyzer.retrieval.engine import index_repository
from graphrag_analyzer.web.app import create_app


class TestStage71BusinessFlow(unittest.TestCase):
    def test_flow_endpoint_returns_plain_language_steps_without_code_identifiers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "shop"
            root.mkdir()
            (root / "auth_service.py").write_text(
                "def register_user(email, password):\n"
                "    validate_input(email)\n"
                "    return save_user_db(email)\n\n"
                "def validate_input(email):\n"
                "    return '@' in email\n\n"
                "def save_user_db(email):\n"
                "    return {'ok': True}\n",
                encoding="utf-8",
            )
            (root / "billing_service.py").write_text(
                "def checkout_plan(user_id):\n"
                "    return save_user_db(user_id)\n",
                encoding="utf-8",
            )
            index_repository(repo_path=root, provider=HashEmbeddingProvider())

            app = create_app(repo_path=root, default_provider="hash", workspaces_dir=Path(tmp) / "ws")
            client = TestClient(app)

            r_ru = client.post("/api/flow", json={"query": "как работает регистрация", "provider": "hash", "lang": "ru"})
            self.assertEqual(r_ru.status_code, 200)
            data = r_ru.json()
            self.assertGreaterEqual(len(data["steps"]), 2)
            self.assertGreaterEqual(len(data["selected_nodes"]), 1)

            for step in data["steps"]:
                combined = f"{step['label']} {step['description']}"
                self.assertNotIn(".py", combined)
                self.assertNotIn("::", combined)
                self.assertNotIn("register_user", combined)
                self.assertNotIn("save_user_db", combined)

            # Check Ukrainian & English modes too
            r_uk = client.post("/api/flow", json={"query": "реєстрація", "provider": "hash", "lang": "uk"})
            self.assertEqual(r_uk.status_code, 200)
            self.assertTrue(r_uk.json()["title"].startswith("Сценарій процесу"))

            r_en = client.post("/api/flow", json={"query": "checkout billing", "provider": "hash", "lang": "en"})
            self.assertEqual(r_en.status_code, 200)
            self.assertTrue(r_en.json()["title"].startswith("Process flow"))


if __name__ == "__main__":
    unittest.main()
