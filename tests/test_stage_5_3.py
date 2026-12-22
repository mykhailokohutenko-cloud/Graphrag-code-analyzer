from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from graphrag_analyzer.web.app import create_app
from graphrag_analyzer.web.support import SupportAssistant


class TestStage53SupportWidget(unittest.TestCase):
    def test_support_info_and_builtin_kb_answers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "demo"
            root.mkdir()
            (root / "app.py").write_text("def hello(): return 1\n", encoding="utf-8")
            ws_dir = Path(tmp) / "workspaces"

            app = create_app(repo_path=root, default_provider="hash", workspaces_dir=ws_dir)
            client = TestClient(app)

            r_info = client.get("/api/support/info")
            self.assertEqual(r_info.status_code, 200)
            info = r_info.json()
            self.assertGreaterEqual(info["kb_sections"], 5)
            self.assertGreaterEqual(len(info["suggestions"]), 3)

            r_mcp = client.post("/api/support/chat", json={"message": "Как подключить MCP к Cursor?"})
            self.assertEqual(r_mcp.status_code, 200)
            data_mcp = r_mcp.json()
            self.assertEqual(data_mcp["source"], "builtin_kb")
            self.assertIn("mcpServers", data_mcp["reply"])

            r_lod = client.post("/api/support/chat", json={"message": "Почему не видно методы на графе?"})
            self.assertEqual(r_lod.status_code, 200)
            self.assertIn("LOD", r_lod.json()["reply"])

            r_plan = client.post("/api/support/chat", json={"message": "Сколько стоит тариф Pro?"})
            self.assertEqual(r_plan.status_code, 200)
            self.assertIn("$19", r_plan.json()["reply"])

            r_empty = client.post("/api/support/chat", json={"message": "   "})
            self.assertEqual(r_empty.status_code, 400)

    def test_upstream_ai_assistant_rag_proxy_and_fallback(self) -> None:
        kb_path = Path(__file__).resolve().parent.parent / "docs" / "support_kb.md"
        assistant = SupportAssistant(
            kb_path=kb_path,
            upstream_url="http://127.0.0.1:8000/api/v1/simulate",
            upstream_api_key="test-key",
        )
        self.assertEqual(assistant.mode, "ai_assistant_rag")

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"reply": "Ответ от мультиагентного помощника ai_assistant_rag"}

        with patch("httpx.Client.post", return_value=mock_resp) as mock_post:
            res = assistant.answer("Как подключить GitHub?", session_id="s1", user_id="u1")
            self.assertEqual(res["source"], "ai_assistant_rag")
            self.assertIn("мультиагентного", res["reply"])
            _, kwargs = mock_post.call_args
            self.assertEqual(kwargs["data"]["channel"], "web")
            self.assertEqual(kwargs["headers"]["X-Api-Key"], "test-key")

        # When upstream fails/offline, seamlessly falls back to built-in KB
        with patch("httpx.Client.post", side_effect=OSError("Connection refused")):
            res_fb = assistant.answer("Как подключить GitHub?", session_id="s1", user_id="u1")
            self.assertEqual(res_fb["source"], "builtin_kb")
            self.assertIn("GitHub", res_fb["reply"])


if __name__ == "__main__":
    unittest.main()
