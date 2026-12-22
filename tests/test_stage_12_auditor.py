from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from graphrag_analyzer.providers.local import HashEmbeddingProvider
from graphrag_analyzer.retrieval.engine import index_repository
from graphrag_analyzer.web.app import create_app


class Stage12AuditorAndKillersTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo = self.root / "audit_repo"
        self.repo.mkdir()
        (self.repo / "vuln.py").write_text(
            "def api_login(user_id, items=[]):\n"
            "    api_key = 'sk-supersecretkey1234567890'\n"
            "    try:\n"
            "        return run_sql(user_id)\n"
            "    except Exception:\n"
            "        pass\n\n"
            "def run_sql(user_id):\n"
            "    conn = None\n"
            '    return conn.execute(f"SELECT * FROM users WHERE id = {user_id}")\n',
            encoding="utf-8",
        )
        (self.repo / "dup_a.py").write_text(
            "def calculate_invoice_total(items, tax_rate, discount):\n"
            "    subtotal = sum(x['price'] * x['qty'] for x in items)\n"
            "    discounted = max(0.0, subtotal - discount)\n"
            "    return round(discounted * (1.0 + tax_rate), 2)\n",
            encoding="utf-8",
        )
        (self.repo / "dup_b.py").write_text(
            "def compute_invoice_total(items, tax_rate, discount):\n"
            "    subtotal = sum(x['price'] * x['qty'] for x in items)\n"
            "    discounted = max(0.0, subtotal - discount)\n"
            "    return round(discounted * (1.0 + tax_rate), 2)\n",
            encoding="utf-8",
        )
        (self.repo / "README.md").write_text(
            "# Docs\nCall `old_legacy_handler` before `api_login`.\n",
            encoding="utf-8",
        )
        index_repository(repo_path=self.repo, provider=HashEmbeddingProvider())
        self.app = create_app(
            repo_path=self.repo,
            default_provider="hash",
            workspaces_dir=self.root / "ws",
        )
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_layer1_owasp_layer2_taint_duplicates_docdrift_and_ignore_rules(self) -> None:
        resp = self.client.get("/api/audit/report?lang=ru")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        rule_ids = {f["rule_id"] for f in data["findings"]}
        self.assertIn("SEC-001", rule_ids)  # hardcoded secret
        self.assertIn("SEC-002", rule_ids)  # SQLi f-string
        self.assertIn("REL-001", rule_ids)  # except: pass
        self.assertIn("REL-003", rule_ids)  # mutable default []

        # Layer 2 Taint Flow: api_login -> run_sql
        self.assertGreaterEqual(len(data["taint_flows"]), 1)
        # Layer 2 Doc Drift: old_legacy_handler missing
        self.assertGreaterEqual(len(data["doc_drift"]), 1)
        self.assertIn("old_legacy_handler", data["doc_drift"][0]["missing_symbols"])

        # Ignore SEC-001 on vuln.py::api_login -> persisted to .graphrag/rules.md and filtered out
        ign = self.client.post(
            "/api/audit/ignore",
            json={"rule_id": "SEC-001", "node_id": "vuln.py::api_login", "reason": "test fixture"},
        )
        self.assertEqual(ign.status_code, 200)
        self.assertTrue((self.repo / ".graphrag" / "rules.md").is_file())

        after = self.client.get("/api/audit/report?lang=ru").json()
        sec001_after = [f for f in after["findings"] if f["rule_id"] == "SEC-001" and f["node_id"] == "vuln.py::api_login"]
        self.assertEqual(len(sec001_after), 0)

    def test_what_if_simulator_deep_audit_cache_and_unit_test_generator(self) -> None:
        wi = self.client.get("/api/what-if?node_id=vuln.py::run_sql&depth=3")
        self.assertEqual(wi.status_code, 200)
        wi_data = wi.json()
        self.assertTrue(wi_data["found"])
        self.assertIn("vuln.py::api_login", wi_data["upstream_ids"])

        # Deep audit caches by code_hash
        d1 = self.client.post("/api/audit/deep", json={"lang": "en"}).json()
        self.assertFalse(d1["cached"])
        d2 = self.client.post("/api/audit/deep", json={"lang": "en"}).json()
        self.assertTrue(d2["cached"])

        # Unit test generator produces runnable pytest scaffold with callee mocks
        gt = self.client.post("/api/generate-tests", json={"node_id": "vuln.py::api_login", "lang": "ru"})
        self.assertEqual(gt.status_code, 200)
        gt_data = gt.json()
        self.assertEqual(gt_data["framework"], "pytest")
        self.assertIn("unittest", gt_data["test_code"])
        self.assertIn("vuln.py::run_sql", gt_data["callees_to_mock"])


if __name__ == "__main__":
    unittest.main()
