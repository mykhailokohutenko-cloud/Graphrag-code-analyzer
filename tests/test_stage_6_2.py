from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from graphrag_analyzer.web.app import create_app
from graphrag_analyzer.web.support import SupportAssistant, validate_support_attachment

_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00"
    b"\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82"
)


class TestStage62SupportAttachments(unittest.TestCase):
    def test_attachment_validation_blocks_spoofed_images_and_bad_exts(self) -> None:
        ok_png = validate_support_attachment("screen.png", _TINY_PNG, "image/png")
        self.assertEqual(ok_png.kind, "image")

        with self.assertRaises(ValueError):
            validate_support_attachment("fake.png", b"not-a-png-at-all", "image/png")

        with self.assertRaises(ValueError):
            validate_support_attachment("malware.exe", b"MZ\x90\x00", "application/octet-stream")

    def test_multipart_text_and_image_upload_in_support_chat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "demo"
            root.mkdir()
            (root / "a.py").write_text("def a(): return 1\n", encoding="utf-8")
            ws_dir = Path(tmp) / "workspaces"

            app = create_app(repo_path=root, default_provider="hash", workspaces_dir=ws_dir)
            client = TestClient(app)

            # 1. Markdown / log file upload
            r_md = client.post(
                "/api/support/chat",
                files={"file": ("debug.log", b"INFO start\nProviderError: Missing Gemini API key\n", "text/plain")},
                data={"message": "Помоги с этой ошибкой"},
            )
            self.assertEqual(r_md.status_code, 200)
            payload = r_md.json()
            self.assertIn("debug.log", payload["attachments_received"])
            self.assertIn("ProviderError", payload["reply"])

            # 2. Valid PNG image upload
            r_img = client.post(
                "/api/support/chat",
                files={"file": ("ui.png", _TINY_PNG, "image/png")},
                data={"message": "Как настроить MCP?"},
            )
            self.assertEqual(r_img.status_code, 200)
            self.assertIn("ui.png", r_img.json()["attachments_received"])

            # 3. Spoofed PNG rejected with 400
            r_bad = client.post(
                "/api/support/chat",
                files={"file": ("evil.png", b"<html>not png</html>", "image/png")},
                data={"message": "test"},
            )
            self.assertEqual(r_bad.status_code, 400)

    def test_upstream_receives_multipart_files(self) -> None:
        kb_path = Path(__file__).resolve().parent.parent / "docs" / "support_kb.md"
        assistant = SupportAssistant(kb_path=kb_path, upstream_url="http://127.0.0.1:8000/api/v1/simulate")
        att = validate_support_attachment("notes.md", b"# MCP question\n", "text/markdown")

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"reply": "Файл обработан ai_assistant_rag"}

        with patch("httpx.Client.post", return_value=mock_resp) as mock_post:
            res = assistant.answer("Проверь файл", attachments=[att])
            self.assertEqual(res["source"], "ai_assistant_rag")
            _, kwargs = mock_post.call_args
            self.assertIn("files", kwargs)
            self.assertEqual(kwargs["files"][0][1][0], "notes.md")


if __name__ == "__main__":
    unittest.main()
