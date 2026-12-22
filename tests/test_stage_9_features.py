from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from graphrag_analyzer.providers.local import HashEmbeddingProvider
from graphrag_analyzer.retrieval.engine import index_repository
from graphrag_analyzer.web.app import create_app


class Stage9AExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo = self.root / "sample_repo"
        self.repo.mkdir()
        (self.repo / "auth.py").write_text(
            "class AuthService:\n"
            "    def login_user(self, email: str) -> bool:\n"
            "        return self.verify_token(email)\n"
            "    def verify_token(self, token: str) -> bool:\n"
            "        return bool(token)\n",
            encoding="utf-8",
        )
        (self.repo / "api.py").write_text(
            "from auth import AuthService\n\n"
            "def handle_request(email: str) -> bool:\n"
            "    svc = AuthService()\n"
            "    return svc.login_user(email)\n",
            encoding="utf-8",
        )
        index_repository(repo_path=self.repo, provider=HashEmbeddingProvider())
        self.app = create_app(
            repo_path=self.repo,
            default_provider="hash",
            workspaces_dir=self.root / "workspaces",
        )
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_mermaid_export_endpoint_returns_valid_flowchart(self) -> None:
        resp = self.client.get("/api/export/mermaid?lang=uk&mode=human")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("flowchart TD", data["mermaid"])
        self.assertGreaterEqual(data["node_count"], 3)
        self.assertIn("subgraph SG0", data["mermaid"])

    def test_llm_pack_export_returns_markdown_and_token_stats(self) -> None:
        resp = self.client.get("/api/export/llm-pack?lang=en&max_nodes=20")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("# GraphRAG Compressed Context Pack:", data["markdown"])
        self.assertIn("```mermaid", data["markdown"])
        self.assertGreater(data["estimated_tokens"], 0)
        self.assertGreaterEqual(data["included_nodes"], 3)

    def test_brief_includes_mermaid_diagram(self) -> None:
        resp = self.client.get("/api/brief?lang=ru")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("flowchart TD", data.get("mermaid", ""))
        self.assertIn("```mermaid", data.get("markdown", ""))

    def test_fts5_hybrid_search_finds_exact_symbol_with_hash_embeddings(self) -> None:
        resp = self.client.post(
            "/api/query",
            json={"query": "verify_token", "provider": "hash", "top_k_seeds": 3, "hops": 1, "max_nodes": 5},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        seed_ids = [s[0] for s in data["seed_nodes"]]
        self.assertTrue(any("verify_token" in sid for sid in seed_ids), f"Expected verify_token in {seed_ids}")

    def test_health_report_detects_cycles_and_dead_code(self) -> None:
        (self.repo / "cycle_mod.py").write_text(
            "def ping():\n    return pong()\n\n"
            "def pong():\n    return ping()\n\n"
            "def orphan_helper():\n    return 42\n",
            encoding="utf-8",
        )
        index_repository(repo_path=self.repo, provider=HashEmbeddingProvider(), force=True)
        resp = self.client.get("/api/health-report?lang=en")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertGreaterEqual(data["cycles_count"], 1)
        self.assertGreaterEqual(data["dead_code_count"], 1)
        dead_names = [d["technical_name"] for d in data["dead_code"]]
        self.assertTrue(any("orphan_helper" in n for n in dead_names))
        self.assertIn("node_metrics", data)

    def test_diff_impact_and_mcp_health_tools(self) -> None:
        resp = self.client.get("/api/diff-impact?ref=HEAD&depth=2")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("changed_files", data)
        self.assertIn("blast_radius_callers", data)

        from graphrag_analyzer.mcp_server import GraphRAGMCPServer

        srv = GraphRAGMCPServer(repo_path=self.repo, provider=HashEmbeddingProvider())
        tools_resp = srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tool_names = [t["name"] for t in tools_resp["result"]["tools"]]
        self.assertIn("get_architecture_health", tool_names)
        self.assertIn("get_diff_impact", tool_names)
        health_call = srv.handle_message(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_architecture_health", "arguments": {"lang": "ru"}}}
        )
        self.assertFalse(health_call["result"]["isError"])

    def test_tree_sitter_js_ts_parser_and_fullstack_graph(self) -> None:
        (self.repo / "service.ts").write_text(
            "class BaseClient {\n"
            "  ping(): boolean { return true; }\n"
            "}\n"
            "export class PaymentClient extends BaseClient {\n"
            "  charge(amount: number): boolean {\n"
            "    return this.ping();\n"
            "  }\n"
            "}\n"
            "export const runCheckout = (amt: number): boolean => {\n"
            "  const c = new PaymentClient();\n"
            "  return c.charge(amt);\n"
            "};\n",
            encoding="utf-8",
        )
        (self.repo / "ui.jsx").write_text(
            "import { runCheckout } from './service';\n"
            "export function CheckoutButton() {\n"
            "  return runCheckout(100);\n"
            "}\n",
            encoding="utf-8",
        )
        stats = index_repository(repo_path=self.repo, provider=HashEmbeddingProvider(), force=True)
        self.assertGreaterEqual(stats.files_scanned, 4)

        resp = self.client.get("/api/graph?top_n=0&lang=en")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        node_ids = {n["id"] for n in data["nodes"]}
        self.assertIn("service.ts::PaymentClient", node_ids)
        self.assertIn("service.ts::PaymentClient.charge", node_ids)
        self.assertIn("service.ts::runCheckout", node_ids)
        self.assertIn("ui.jsx::CheckoutButton", node_ids)
        edge_pairs = {(e["source"], e["target"], e["edge_type"]) for e in data["edges"]}
        self.assertIn(("service.ts::PaymentClient", "service.ts::BaseClient", "inherits"), edge_pairs)
        self.assertIn(("service.ts::PaymentClient.charge", "service.ts::BaseClient.ping", "calls"), edge_pairs)


if __name__ == "__main__":
    unittest.main()
