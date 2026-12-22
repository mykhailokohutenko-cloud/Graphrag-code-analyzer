from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from graphrag_analyzer.analysis import build_pr_review_report
from graphrag_analyzer.analysis.pr_review import PR_COMMENT_MARKER
from graphrag_analyzer.cli import main as cli_main
from graphrag_analyzer.providers.registry import get_embedding_provider
from graphrag_analyzer.retrieval.engine import index_repository
from graphrag_analyzer.web.app import create_app


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=str(repo),
        check=True,
        capture_output=True,
        text=True,
    )


class TestPRReviewBot(unittest.TestCase):
    def test_pr_review_report_cli_and_init_ci(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            (repo / "app.py").write_text(
                "def compute(x: int) -> int:\n    return x + 1\n\ndef handler() -> int:\n    return compute(2)\n",
                encoding="utf-8",
            )
            (repo / "test_app.py").write_text(
                "from app import handler\n\ndef test_handler():\n    assert handler() == 3\n",
                encoding="utf-8",
            )
            _git(repo, "init", "-q")
            _git(repo, "config", "user.name", "Tester")
            _git(repo, "config", "user.email", "tester@example.com")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "initial")

            # Second commit modifies app.py and introduces a critical eval() sink
            (repo / "app.py").write_text(
                "def compute(x: str) -> int:\n    return eval(x)\n\ndef handler() -> int:\n    return compute('2')\n",
                encoding="utf-8",
            )
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "introduce eval")

            db = root / "index.db"
            index_repository(repo_path=repo, db_path=db, provider=get_embedding_provider("hash"))

            report = build_pr_review_report(db_path=db, repo_dir=repo, base_ref="HEAD~1", lang="en")
            self.assertIn("app.py", report["changed_files"])
            self.assertGreaterEqual(report["counts"]["critical"], 1)
            self.assertIn(PR_COMMENT_MARKER, report["markdown"])
            self.assertIn("GraphRAG PR Review", report["markdown"])

            md_out = root / "pr-comment.md"
            rc_ok = cli_main(
                [
                    "pr-review",
                    str(repo),
                    "--db",
                    str(db),
                    "--base",
                    "HEAD~1",
                    "--fail-on",
                    "none",
                    "--markdown-out",
                    str(md_out),
                ]
            )
            self.assertEqual(rc_ok, 0)
            self.assertTrue(md_out.is_file())
            self.assertIn(PR_COMMENT_MARKER, md_out.read_text(encoding="utf-8"))

            rc_fail = cli_main(
                [
                    "pr-review",
                    str(repo),
                    "--db",
                    str(db),
                    "--base",
                    "HEAD~1",
                    "--fail-on",
                    "critical",
                ]
            )
            self.assertEqual(rc_fail, 1)

            rc_ci = cli_main(["init-ci", str(repo)])
            self.assertEqual(rc_ci, 0)
            wf = repo / ".github" / "workflows" / "graphrag-pr.yml"
            self.assertTrue(wf.is_file())
            self.assertIn("graphrag --offline pr-review", wf.read_text(encoding="utf-8"))

    def test_api_pr_review_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            (repo / "main.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
            db = root / "index.db"
            index_repository(repo_path=repo, db_path=db, provider=get_embedding_provider("hash"))
            app = create_app(repo_path=repo, db_path=db, default_provider="hash")
            client = TestClient(app)
            resp = client.get("/api/pr-review?lang=ru")
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertIn("markdown", data)
            self.assertIn("counts", data)


if __name__ == "__main__":
    unittest.main()
