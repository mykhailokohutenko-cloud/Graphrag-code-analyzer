from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from graphrag_analyzer.config import AppConfig
from graphrag_analyzer.models import CallSite, CodeEdge, CodeEntity, IndexStats, ParsedFile, QueryResult


class TestModelsAndConfig(unittest.TestCase):
    def test_code_entity_format_for_embedding_includes_canonical_entity_type(self) -> None:
        entity = CodeEntity(
            id="app/models.py::Client.send",
            name="send",
            qualified_name="Client.send",
            entity_type="method",
            file_path="app/models.py",
            parent_class="Client",
            bases=[],
            calls=[CallSite(raw_name="self.close", receiver="self", attr_name="close")],
            lineno=10,
            end_lineno=15,
            code="def send(self):\n    self.close()",
        )
        text = entity.format_for_embedding()
        self.assertIn("entity_type: method", text)
        self.assertIn("qualified_name: Client.send", text)
        self.assertIn("file_path: app/models.py", text)
        self.assertIn("def send(self):", text)
        self.assertEqual(len(entity.code_hash), 64)

    def test_parsed_file_and_edge_models(self) -> None:
        edge = CodeEdge(
            src_id="a.py::Foo.bar",
            dst_id="a.py::Foo.baz",
            edge_type="calls",
            confidence="exact",
        )
        pf = ParsedFile(file_path="a.py", sha256="abc123", imports={"os": "os"}, entities=[])
        stats = IndexStats(
            repo_path=".",
            db_path=".graphrag/index.db",
            files_scanned=1,
            files_reindexed=1,
            total_nodes=2,
            total_edges=1,
            newly_embedded=2,
            cached_embeddings=0,
            model_key="hash:default",
        )
        qr = QueryResult(
            query="test",
            model_key="hash:default",
            seed_nodes=[],
            candidate_count=0,
            selected_nodes=[],
            compressed_context="",
            context_chars=0,
        )
        self.assertEqual(edge.confidence, "exact")
        self.assertEqual(pf.imports["os"], "os")
        self.assertEqual(stats.total_nodes, 2)
        self.assertEqual(qr.errors, [])

    def test_app_config_defaults_and_masked_repr(self) -> None:
        clean_env = {
            "GEMINI_API_KEY": "super-secret-key-12345",
            "OPENAI_API_KEY": "sk-secret-99999",
        }
        with patch.dict(os.environ, clean_env, clear=True):
            cfg = AppConfig.from_env()
        self.assertEqual(cfg.embedding_provider, "gemini")
        self.assertEqual(cfg.embedding_model, "gemini-embedding-001")
        self.assertEqual(cfg.gemini_api_key, "super-secret-key-12345")
        self.assertEqual(cfg.openai_api_key, "sk-secret-99999")

        rendered = repr(cfg)
        self.assertNotIn("super-secret-key-12345", rendered)
        self.assertNotIn("sk-secret-99999", rendered)
        self.assertIn("***", rendered)


if __name__ == "__main__":
    unittest.main()
