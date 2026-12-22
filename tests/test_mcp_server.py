from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from graphrag_analyzer.cli import main as cli_main
from graphrag_analyzer.mcp_server import GraphRAGMCPServer
from graphrag_analyzer.providers.local import HashEmbeddingProvider
from graphrag_analyzer.retrieval.engine import get_impact, index_repository


class TestMCPServer(unittest.TestCase):
    def _build_indexed_repo(self, root: Path) -> Path:
        (root / "chain.py").write_text(
            (
                "class Service:\n"
                "    def entry(self):\n"
                "        return self.middle()\n\n"
                "    def middle(self):\n"
                "        return self.leaf()\n\n"
                "    def leaf(self):\n"
                "        return 42\n"
            ),
            encoding="utf-8",
        )
        db_path = root / ".graphrag" / "index.db"
        index_repository(root, db_path=db_path, provider=HashEmbeddingProvider(dim=64))
        return db_path

    def test_get_impact_traverses_upstream_callers_and_downstream_callees(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = self._build_indexed_repo(Path(tmp))
            impact = get_impact(db_path, symbol="Service.leaf", depth=2)

            self.assertEqual(len(impact["matches"]), 1)
            match = impact["matches"][0]
            self.assertEqual(match["node_id"], "chain.py::Service.leaf")
            self.assertIn("chain.py::Service.middle", match["upstream_callers"])
            self.assertIn("chain.py::Service.entry", match["upstream_callers"])
            self.assertEqual(match["downstream_callees"], [])

    def test_mcp_stdio_lifecycle_and_all_four_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db_path = self._build_indexed_repo(root)
            server = GraphRAGMCPServer(
                repo_path=root,
                db_path=db_path,
                provider=HashEmbeddingProvider(dim=64),
            )

            requests = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "get_architecture_map", "arguments": {"top_n": 5}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "get_impact", "arguments": {"symbol": "Service.leaf", "depth": 2}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "get_node_code", "arguments": {"node_id": "chain.py::Service.leaf"}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {
                        "name": "search_code_graph",
                        "arguments": {"query": "leaf middle entry", "max_nodes": 3},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "tools/call",
                    "params": {"name": "nonexistent_tool", "arguments": {}},
                },
            ]

            in_stream = io.StringIO("\n".join(json.dumps(r) for r in requests) + "\n")
            out_stream = io.StringIO()
            server.serve_streams(in_stream, out_stream)

            responses = [json.loads(line) for line in out_stream.getvalue().splitlines() if line.strip()]
            by_id = {r["id"]: r for r in responses}

            # 1. initialize
            self.assertEqual(by_id[1]["result"]["serverInfo"]["name"], "graphrag-code-analyzer")
            # 2. tools/list
            tool_names = {t["name"] for t in by_id[2]["result"]["tools"]}
            self.assertEqual(
                tool_names,
                {
                    "search_code_graph",
                    "get_impact",
                    "get_architecture_map",
                    "get_node_code",
                    "get_architecture_health",
                    "get_diff_impact",
                    "distill_log",
                },
            )
            # 3. get_architecture_map
            arch_payload = json.loads(by_id[3]["result"]["content"][0]["text"])
            self.assertEqual(arch_payload["summary"]["nodes_total"], 4)
            # 4. get_impact
            impact_payload = json.loads(by_id[4]["result"]["content"][0]["text"])
            self.assertIn("chain.py::Service.entry", impact_payload["matches"][0]["upstream_callers"])
            # 5. get_node_code
            code_payload = json.loads(by_id[5]["result"]["content"][0]["text"])
            self.assertIn("return 42", code_payload["code"])
            # 6. search_code_graph
            search_payload = json.loads(by_id[6]["result"]["content"][0]["text"])
            self.assertGreater(len(search_payload["selected_nodes"]), 0)
            # 7. unknown tool returns isError=True cleanly
            self.assertTrue(by_id[7]["result"]["isError"])

    def test_cli_mcp_config_prints_valid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["mcp-config", tmp, "--provider", "ollama"])
            self.assertEqual(rc, 0)
            cfg = json.loads(buf.getvalue())
            self.assertIn("mcpServers", cfg)
            self.assertIn("graphrag-code-analyzer", cfg["mcpServers"])
            args = cfg["mcpServers"]["graphrag-code-analyzer"]["args"]
            self.assertIn("serve-mcp", args)
            self.assertIn("ollama", args)


if __name__ == "__main__":
    unittest.main()
