from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from graphrag_analyzer.cli import main as cli_main
from graphrag_analyzer.providers.local import HashEmbeddingProvider
from graphrag_analyzer.retrieval.engine import index_repository, inspect_repository, query_repository


class _CountingHashProvider(HashEmbeddingProvider):
    def __init__(self) -> None:
        super().__init__(dim=64)
        self.embed_calls = 0

    def embed(self, texts: list[str]):
        self.embed_calls += len(texts)
        return super().embed(texts)


class TestRetrievalAndCLI(unittest.TestCase):
    def _create_sample_repo(self, root: Path) -> None:
        (root / "http_client.py").write_text(
            (
                "class BaseClient:\n"
                "    def build_request(self, url: str) -> dict:\n"
                "        return {'url': url}\n\n"
                "class Client(BaseClient):\n"
                "    def send(self, url: str) -> str:\n"
                "        req = self.build_request(url)\n"
                "        return self._handle_redirect(req)\n\n"
                "    def _handle_redirect(self, req: dict) -> str:\n"
                "        return req['url']\n"
            ),
            encoding="utf-8",
        )

    def test_index_incremental_reuses_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._create_sample_repo(root)
            db_path = root / ".graphrag" / "index.db"
            prov = _CountingHashProvider()

            stats1 = index_repository(root, db_path=db_path, provider=prov)
            self.assertEqual(stats1.total_nodes, 5)
            self.assertEqual(stats1.newly_embedded, 5)
            self.assertEqual(stats1.cached_embeddings, 0)
            self.assertEqual(prov.embed_calls, 5)

            stats2 = index_repository(root, db_path=db_path, provider=prov)
            self.assertEqual(stats2.newly_embedded, 0)
            self.assertEqual(stats2.cached_embeddings, 5)
            self.assertEqual(prov.embed_calls, 5)

    def test_query_vectorized_retrieval_and_context_has_entity_type(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._create_sample_repo(root)
            db_path = root / ".graphrag" / "index.db"
            prov = HashEmbeddingProvider(dim=64)

            index_repository(root, db_path=db_path, provider=prov)
            res = query_repository(
                query="handle redirect send url",
                db_path=db_path,
                provider=prov,
                top_k_seeds=2,
                hops=1,
                max_nodes=4,
            )
            self.assertGreater(len(res.selected_nodes), 0)
            self.assertLessEqual(len(res.selected_nodes), 4)
            self.assertIn("type=", res.compressed_context)
            self.assertTrue(
                "type=method" in res.compressed_context or "type=class" in res.compressed_context
            )

    def test_query_empty_index_returns_graceful_empty_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = root / ".graphrag" / "index.db"
            prov = HashEmbeddingProvider(dim=32)

            stats = index_repository(root, db_path=db_path, provider=prov)
            self.assertEqual(stats.total_nodes, 0)

            res = query_repository(query="anything", db_path=db_path, provider=prov)
            self.assertEqual(res.selected_nodes, [])
            self.assertEqual(res.compressed_context, "")

    def test_cli_end_to_end_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._create_sample_repo(root)
            graphml_out = root / "out.graphml"

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_models = cli_main(["models", "list"])
            self.assertEqual(rc_models, 0)
            self.assertIn("gemini-embedding-001", buf.getvalue())

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_idx = cli_main(["index", str(root), "--provider", "hash"])
            self.assertEqual(rc_idx, 0)
            idx_json = json.loads(buf.getvalue())
            self.assertEqual(idx_json["total_nodes"], 5)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_q = cli_main(["query", str(root), "redirect url", "--provider", "hash", "--json"])
            self.assertEqual(rc_q, 0)
            q_json = json.loads(buf.getvalue())
            self.assertGreater(len(q_json["selected_nodes"]), 0)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_ins = cli_main(
                    ["inspect", str(root), "--top-pagerank", "3", "--export-graphml", str(graphml_out)]
                )
            self.assertEqual(rc_ins, 0)
            self.assertTrue(graphml_out.exists())
            ins_data = inspect_repository(root / ".graphrag" / "index.db", top_pagerank=3)
            self.assertEqual(ins_data["summary"]["nodes_total"], 5)


if __name__ == "__main__":
    unittest.main()
