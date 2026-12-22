from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from graphrag_analyzer.graph.builder import build_graph, export_graphml, summarize_graph
from graphrag_analyzer.parsers.python_ast import PythonASTParser


class TestGraphBuilder(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = PythonASTParser()

    def test_self_call_resolves_to_own_class_and_not_unrelated_close(self) -> None:
        code = (
            "class Client:\n"
            "    def send(self):\n"
            "        self.close()\n"
            "    def close(self):\n"
            "        pass\n\n"
            "class Response:\n"
            "    def close(self):\n"
            "        pass\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "net.py"
            p.write_text(code, encoding="utf-8")
            parsed = self.parser.parse_directory(Path(tmp))

        g = build_graph(parsed)
        self.assertTrue(g.has_edge("net.py::Client.send", "net.py::Client.close"))
        self.assertEqual(g.edges["net.py::Client.send", "net.py::Client.close"]["edge_type"], "calls")
        self.assertEqual(g.edges["net.py::Client.send", "net.py::Client.close"]["confidence"], "exact")
        self.assertFalse(g.has_edge("net.py::Client.send", "net.py::Response.close"))

    def test_self_call_resolves_through_inheritance(self) -> None:
        code = (
            "class Parent:\n"
            "    def base_helper(self):\n"
            "        return 1\n\n"
            "class Child(Parent):\n"
            "    def run(self):\n"
            "        return self.base_helper()\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "inh.py"
            p.write_text(code, encoding="utf-8")
            parsed = self.parser.parse_directory(Path(tmp))

        g = build_graph(parsed)
        self.assertTrue(g.has_edge("inh.py::Child", "inh.py::Parent"))
        self.assertEqual(g.edges["inh.py::Child", "inh.py::Parent"]["edge_type"], "inherits")
        self.assertTrue(g.has_edge("inh.py::Child.run", "inh.py::Parent.base_helper"))
        self.assertEqual(g.edges["inh.py::Child.run", "inh.py::Parent.base_helper"]["confidence"], "exact")

    def test_imported_function_call_resolves_cross_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.py").write_text("def helper():\n    return 42\n", encoding="utf-8")
            (Path(tmp) / "b.py").write_text(
                "from a import helper\n\ndef main():\n    return helper()\n",
                encoding="utf-8",
            )
            parsed = self.parser.parse_directory(Path(tmp))

        g = build_graph(parsed)
        self.assertTrue(g.has_edge("b.py::main", "a.py::helper"))
        self.assertEqual(g.edges["b.py::main", "a.py::helper"]["confidence"], "exact")

    def test_empty_graph_pagerank_and_export_safe(self) -> None:
        g = build_graph([])
        summary = summarize_graph(g)
        self.assertEqual(summary["nodes_total"], 0)
        self.assertEqual(summary["edges_total"], 0)

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "empty.graphml"
            export_graphml(g, out)
            self.assertTrue(out.exists())

    def test_canonical_entity_type_and_pagerank_attributes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "m.py").write_text("class A:\n    def f(self): pass\n", encoding="utf-8")
            parsed = self.parser.parse_directory(Path(tmp))
        g = build_graph(parsed)
        for _, attrs in g.nodes(data=True):
            self.assertIn(attrs["entity_type"], ("class", "method", "function"))
            self.assertIsInstance(attrs["pagerank"], float)
            self.assertGreater(attrs["pagerank"], 0.0)


if __name__ == "__main__":
    unittest.main()
