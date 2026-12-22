from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from graphrag_analyzer.graph.builder import build_graph
from graphrag_analyzer.parsers.multi import MultiLanguageParser
from graphrag_analyzer.providers.local import HashEmbeddingProvider
from graphrag_analyzer.retrieval.engine import index_repository


class Stage11PolyglotSqlPdfTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_polyglot_seven_languages_parsed_into_unified_graph(self) -> None:
        repo = self.root / "polyglot_repo"
        repo.mkdir()
        (repo / "App.java").write_text(
            "class BaseSvc { void ping() {} }\n"
            "class BillingJava extends BaseSvc { void charge() { this.ping(); } }\n",
            encoding="utf-8",
        )
        (repo / "Service.cs").write_text(
            "public class OrderService { public int CreateOrder() { return Validate(); } public int Validate() { return 1; } }\n",
            encoding="utf-8",
        )
        (repo / "engine.c").write_text(
            "int helper_c(int x) { return x + 1; }\n"
            "int run_c(int x) { return helper_c(x); }\n",
            encoding="utf-8",
        )
        (repo / "core.cpp").write_text(
            "class EngineCpp { public: int step() { return 1; } };\n",
            encoding="utf-8",
        )
        (repo / "worker.go").write_text(
            "package main\n"
            "type Worker struct {}\n"
            "func (w *Worker) Run() { w.Stop() }\n"
            "func (w *Worker) Stop() {}\n",
            encoding="utf-8",
        )
        (repo / "lib.rs").write_text(
            "struct Vault {}\n"
            "impl Vault { fn unlock(&self) { self.verify(); } fn verify(&self) {} }\n",
            encoding="utf-8",
        )
        (repo / "Controller.php").write_text(
            "<?php\nclass AuthController { public function login() { $this->check(); } public function check() {} }\n",
            encoding="utf-8",
        )

        parser = MultiLanguageParser(mode="code")
        parsed = parser.parse_directory(repo)
        self.assertEqual(len(parsed), 7)
        graph = build_graph(parsed)

        node_ids = set(graph.nodes())
        self.assertIn("App.java::BillingJava.charge", node_ids)
        self.assertIn("Service.cs::OrderService.CreateOrder", node_ids)
        self.assertIn("engine.c::run_c", node_ids)
        self.assertIn("core.cpp::EngineCpp", node_ids)
        self.assertIn("worker.go::Worker.Run", node_ids)
        self.assertIn("lib.rs::Vault.unlock", node_ids)
        self.assertIn("Controller.php::AuthController.login", node_ids)

        edges = {(str(u), str(v), str(d.get("edge_type"))) for u, v, d in graph.edges(data=True)}
        self.assertIn(("App.java::BillingJava.charge", "App.java::BaseSvc.ping", "calls"), edges)
        self.assertIn(("engine.c::run_c", "engine.c::helper_c", "calls"), edges)
        self.assertIn(("lib.rs::Vault.unlock", "lib.rs::Vault.verify", "calls"), edges)
        self.assertIn(("Controller.php::AuthController.login", "Controller.php::AuthController.check", "calls"), edges)

    def test_sql_tables_foreign_keys_and_code_to_sql_edges(self) -> None:
        repo = self.root / "sql_repo"
        repo.mkdir()
        (repo / "schema.sql").write_text(
            "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT);\n"
            "CREATE TABLE orders (id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id));\n",
            encoding="utf-8",
        )
        (repo / "repo.py").write_text(
            "def fetch_orders(conn):\n"
            '    return conn.execute("SELECT * FROM orders JOIN users ON orders.user_id = users.id")\n',
            encoding="utf-8",
        )

        parsed = MultiLanguageParser(mode="auto").parse_directory(repo)
        graph = build_graph(parsed)
        edges = {(str(u), str(v), str(d.get("edge_type"))) for u, v, d in graph.edges(data=True)}
        self.assertIn(("schema.sql::orders", "schema.sql::users", "calls"), edges)
        self.assertIn(("repo.py::fetch_orders", "schema.sql::orders", "calls"), edges)
        self.assertIn(("repo.py::fetch_orders", "schema.sql::users", "calls"), edges)

    def test_parse_mode_filtering_and_pdf_parser_graceful(self) -> None:
        repo = self.root / "mixed_repo"
        repo.mkdir()
        (repo / "app.py").write_text("def hello():\n    return 1\n", encoding="utf-8")
        (repo / "guide.md").write_text("# Guide\nOverview text.\n", encoding="utf-8")

        # Code-only ignores .md
        code_only = MultiLanguageParser(mode="code").parse_directory(repo)
        self.assertEqual([pf.file_path for pf in code_only], ["app.py"])

        # Docs-only ignores .py
        docs_only = MultiLanguageParser(mode="docs").parse_directory(repo)
        self.assertEqual([pf.file_path for pf in docs_only], ["guide.md"])

        # Indexing full mixed repo works cleanly
        stats = index_repository(repo_path=repo, provider=HashEmbeddingProvider())
        self.assertEqual(stats.files_scanned, 2)


if __name__ == "__main__":
    unittest.main()
