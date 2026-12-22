from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from graphrag_analyzer.providers.local import HashEmbeddingProvider
from graphrag_analyzer.retrieval.engine import index_repository
from graphrag_analyzer.web.app import create_app


class Stage14MobileAndPaddleReadinessTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo = self.root / "demo"
        self.repo.mkdir()
        (self.repo / "main.py").write_text("def run():\n    return 1\n", encoding="utf-8")
        index_repository(repo_path=self.repo, provider=HashEmbeddingProvider())
        self.app = create_app(repo_path=self.repo, default_provider="hash", workspaces_dir=self.root / "ws")
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_legal_pages_for_paddle_return_200_html(self) -> None:
        for path, keyword in [
            ("/terms", "Terms of Service"),
            ("/privacy", "Privacy Policy"),
            ("/refund", "14-Day Money-Back Guarantee"),
        ]:
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200)
            self.assertIn(keyword, resp.text)

    def test_paddle_checkout_preview_returns_client_token_when_configured(self) -> None:
        self.client.post("/api/auth/register", json={"email": "buyer@company.com", "password": "StrongPass123!"})
        with patch.dict(
            os.environ,
            {
                "PADDLE_CLIENT_TOKEN": "test_client_tok_123",
                "PADDLE_PRICE_PRO": "pri_pro_123",
                "PADDLE_ENV": "sandbox",
            },
        ):
            resp = self.client.post("/api/billing/checkout-preview", json={"plan_id": "pro"})
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertEqual(data["status"], "paddle_ready")
            self.assertEqual(data["client_token"], "test_client_tok_123")
            self.assertEqual(data["price_id"], "pri_pro_123")
            self.assertEqual(data["environment"], "sandbox")


if __name__ == "__main__":
    unittest.main()
