from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from graphrag_analyzer.providers.base import LLMProvider
from graphrag_analyzer.providers.local import HashEmbeddingProvider
from graphrag_analyzer.retrieval.diagrams import build_diagram
from graphrag_analyzer.retrieval.engine import index_repository
from graphrag_analyzer.web.app import create_app


class _MockLLM(LLMProvider):
    def __init__(self, response_text: str | None = None, fail: bool = False) -> None:
        self._resp = response_text or '{"labels": {"N0": "Точка входа запроса", "N1": "Проверка данных"}}'
        self._fail = fail

    @property
    def model_key(self) -> str:
        return "mock-llm"

    def generate(self, prompt: str) -> str:
        if self._fail:
            raise RuntimeError("LLM unavailable")
        return self._resp


class TestStage20Diagrams(unittest.TestCase):
    def _create_sample_repo(self, root: Path) -> Path:
        (root / "auth_service.py").write_text(
            (
                "def login(user: str) -> bool:\n"
                "    if not validate_user(user):\n"
                "        return False\n"
                "    return save_session(user)\n\n"
                "def validate_user(user: str) -> bool:\n"
                "    return bool(user)\n\n"
                "def save_session(user: str) -> bool:\n"
                "    return True\n"
            ),
            encoding="utf-8",
        )
        db_path = root / ".graphrag" / "index.db"
        index_repository(root, db_path=db_path, provider=HashEmbeddingProvider())
        return db_path

    def test_deterministic_diagram_types_and_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = self._create_sample_repo(root)

            for dtype, expected_header in (
                ("flowchart", "flowchart TD"),
                ("sequence", "sequenceDiagram"),
                ("architecture", "flowchart TD"),
            ):
                res = build_diagram(
                    db_path=db_path,
                    repo_name="demo",
                    diagram_type=dtype,
                    query="login",
                    lang="ru",
                    mode="human",
                    use_cache=True,
                )
                self.assertEqual(res["type"], dtype)
                self.assertIn(expected_header, res["mermaid"])
                self.assertGreater(res["node_count"], 0)
                self.assertFalse(res["cached"])
                self.assertIsInstance(res["node_map"], dict)

            # Second call hits SQLite cache
            cached = build_diagram(
                db_path=db_path,
                repo_name="demo",
                diagram_type="flowchart",
                query="login",
                lang="ru",
                mode="human",
                use_cache=True,
            )
            self.assertTrue(cached["cached"])

    def test_llm_enhancement_and_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = self._create_sample_repo(root)

            enhanced = build_diagram(
                db_path=db_path,
                repo_name="demo",
                diagram_type="flowchart",
                lang="ru",
                llm=_MockLLM(),
                use_cache=False,
            )
            self.assertTrue(enhanced["llm_enhanced"])
            self.assertIn("Точка входа запроса", enhanced["mermaid"])

            # Invalid JSON or exception falls back cleanly to $0 diagram
            fallback_bad = build_diagram(
                db_path=db_path,
                repo_name="demo",
                diagram_type="sequence",
                lang="ru",
                llm=_MockLLM(response_text="not json"),
                use_cache=False,
            )
            self.assertFalse(fallback_bad["llm_enhanced"])
            self.assertIn("sequenceDiagram", fallback_bad["mermaid"])

            fallback_err = build_diagram(
                db_path=db_path,
                repo_name="demo",
                diagram_type="flowchart",
                lang="ru",
                llm=_MockLLM(fail=True),
                use_cache=False,
            )
            self.assertFalse(fallback_err["llm_enhanced"])
            self.assertIn("flowchart TD", fallback_err["mermaid"])

    def test_diagram_api_and_static_assets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = self._create_sample_repo(root)
            app = create_app(repo_path=root, db_path=db_path, default_provider="hash")
            client = TestClient(app)

            r_get = client.get("/api/diagram?diagram_type=sequence&lang=ru")
            self.assertEqual(r_get.status_code, 200)
            self.assertIn("sequenceDiagram", r_get.json()["mermaid"])

            r_lr = client.get("/api/diagram?diagram_type=flowchart&direction=LR&lang=ru")
            self.assertEqual(r_lr.status_code, 200)
            self.assertIn("flowchart LR", r_lr.json()["mermaid"])

            r_post = client.post(
                "/api/diagram",
                json={"diagram_type": "flowchart", "query": "login", "lang": "ru", "generate": False},
            )
            self.assertEqual(r_post.status_code, 200)
            self.assertIn("flowchart TD", r_post.json()["mermaid"])

            r_mmd = client.get("/static/shared/vendor/mermaid.min.js")
            self.assertEqual(r_mmd.status_code, 200)
            r_studio = client.get("/static/shared/diagram_studio.js")
            self.assertEqual(r_studio.status_code, 200)
