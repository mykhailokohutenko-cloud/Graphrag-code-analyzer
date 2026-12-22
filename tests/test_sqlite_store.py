from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np

from graphrag_analyzer.graph.builder import build_graph
from graphrag_analyzer.parsers.python_ast import PythonASTParser
from graphrag_analyzer.storage.sqlite_store import SQLiteIndexStore


class TestSQLiteIndexStore(unittest.TestCase):
    def test_roundtrip_graph_and_embeddings(self) -> None:
        code = (
            "class Greeter:\n"
            "    def hello(self):\n"
            "        return self.world()\n"
            "    def world(self):\n"
            "        return 'hi'\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "greet.py").write_text(code, encoding="utf-8")
            parsed = PythonASTParser().parse_directory(root)
            graph = build_graph(parsed)
            file_hashes = {pf.file_path: pf.sha256 for pf in parsed}

            db_path = root / ".graphrag" / "index.db"
            store = SQLiteIndexStore(db_path)
            store.save_graph(graph, file_hashes)

            reloaded = store.load_graph()
            self.assertEqual(reloaded.number_of_nodes(), graph.number_of_nodes())
            self.assertEqual(reloaded.number_of_edges(), graph.number_of_edges())
            self.assertEqual(store.get_file_hashes(), file_hashes)

            # Upsert embeddings
            items = []
            for idx, (nid, attrs) in enumerate(graph.nodes(data=True)):
                vec = np.array([float(idx + 1), 0.5, -0.25, 1.0], dtype=np.float32)
                items.append((nid, str(attrs["code_hash"]), vec))
            store.upsert_embeddings("hash:test-4d", items)

            node_ids, matrix = store.load_embedding_matrix("hash:test-4d")
            self.assertEqual(len(node_ids), len(items))
            self.assertEqual(matrix.shape, (len(items), 4))
            self.assertEqual(matrix.dtype, np.float32)

            cached = store.get_cached_hashes("hash:test-4d")
            self.assertEqual(len(cached), len(items))

    def test_model_isolation_prevents_dimension_mixing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
            parsed = PythonASTParser().parse_directory(root)
            graph = build_graph(parsed)
            nid = next(iter(graph.nodes()))
            chash = str(graph.nodes[nid]["code_hash"])

            store = SQLiteIndexStore(root / ".graphrag" / "index.db")
            store.save_graph(graph, {pf.file_path: pf.sha256 for pf in parsed})

            store.upsert_embeddings("model_a", [(nid, chash, np.ones(4, dtype=np.float32))])
            store.upsert_embeddings("model_b", [(nid, chash, np.ones(8, dtype=np.float32))])

            ids_a, mat_a = store.load_embedding_matrix("model_a")
            ids_b, mat_b = store.load_embedding_matrix("model_b")
            self.assertEqual(ids_a, [nid])
            self.assertEqual(mat_a.shape, (1, 4))
            self.assertEqual(ids_b, [nid])
            self.assertEqual(mat_b.shape, (1, 8))

    def test_empty_store_returns_empty_graph_and_matrix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SQLiteIndexStore(Path(tmp) / "index.db")
            g = store.load_graph()
            self.assertEqual(g.number_of_nodes(), 0)
            ids, mat = store.load_embedding_matrix("any-model")
            self.assertEqual(ids, [])
            self.assertEqual(mat.shape, (0, 0))


if __name__ == "__main__":
    unittest.main()
