from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sqlite3
import sys
from dataclasses import asdict
from pathlib import Path

from graphrag_analyzer.mcp_server import GraphRAGMCPServer
from graphrag_analyzer.providers.base import ProviderError
from graphrag_analyzer.providers.registry import get_embedding_provider, get_llm_provider, list_models
from graphrag_analyzer.retrieval.engine import (
    index_repository,
    inspect_repository,
    query_repository,
    resolve_db_path,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="graphrag",
        description="GraphRAG Code Analyzer CLI: index, query, inspect, and manage models.",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable DEBUG logging.")
    parser.add_argument("--offline", action="store_true", help="Block all outbound cloud LLM/embedding calls.")
    sub = parser.add_subparsers(dest="command", required=True)

    # index
    p_idx = sub.add_parser("index", help="Parse repository, build graph, and compute embeddings.")
    p_idx.add_argument("path", type=Path, help="Path to repository or Python file.")
    p_idx.add_argument("--db", type=Path, default=None, help="Custom SQLite index path.")
    p_idx.add_argument("--provider", default=None, help="Embedding provider (gemini|openai|ollama|local-hf|hash).")
    p_idx.add_argument("--model", default=None, help="Embedding model name.")
    p_idx.add_argument("--api-key", default=None, help="BYOK API key override.")
    p_idx.add_argument("--base-url", default=None, help="Custom base URL for OpenAI-compat or Ollama.")
    p_idx.add_argument("--force", action="store_true", help="Recompute all embeddings ignoring cache.")

    # query
    p_q = sub.add_parser("query", help="Run topological retrieval on an indexed repository.")
    p_q.add_argument("path", type=Path, help="Path to repository.")
    p_q.add_argument("question", type=str, help="Natural language question about the codebase.")
    p_q.add_argument("--db", type=Path, default=None, help="Custom SQLite index path.")
    p_q.add_argument("--provider", default=None, help="Embedding provider.")
    p_q.add_argument("--model", default=None, help="Embedding model name.")
    p_q.add_argument("--api-key", default=None, help="BYOK API key override.")
    p_q.add_argument("--base-url", default=None, help="Custom base URL.")
    p_q.add_argument("--top-k-seeds", type=int, default=3)
    p_q.add_argument("--hops", type=int, default=1)
    p_q.add_argument("--max-nodes", type=int, default=8)
    p_q.add_argument("--alpha", type=float, default=0.7)
    p_q.add_argument("--generate", action="store_true", help="Also generate an LLM answer.")
    p_q.add_argument("--llm-provider", default=None, help="LLM provider when --generate is set.")
    p_q.add_argument("--llm-model", default=None, help="LLM model when --generate is set.")
    p_q.add_argument("--context-out", type=Path, default=None, help="Save compressed context to a file.")
    p_q.add_argument("--json", action="store_true", dest="as_json", help="Print full result as JSON.")

    # inspect
    p_ins = sub.add_parser("inspect", help="Inspect graph statistics, PageRank hubs, or export GraphML.")
    p_ins.add_argument("path", type=Path, help="Path to repository.")
    p_ins.add_argument("--db", type=Path, default=None, help="Custom SQLite index path.")
    p_ins.add_argument("--top-pagerank", type=int, default=10)
    p_ins.add_argument("--symbol", default=None, help="Filter symbol name to show callers/callees.")
    p_ins.add_argument("--export-graphml", type=Path, default=None, help="Export graph to .graphml.")

    # models
    p_mod = sub.add_parser("models", help="List supported cloud BYOK and local models.")
    mod_sub = p_mod.add_subparsers(dest="models_cmd", required=True)
    mod_sub.add_parser("list", help="Print model catalog.")

    # serve-mcp
    p_mcp = sub.add_parser("serve-mcp", help="Run stdio JSON-RPC MCP server for IDE AI agents.")
    p_mcp.add_argument("path", type=Path, help="Path to repository.")
    p_mcp.add_argument("--db", type=Path, default=None, help="Custom SQLite index path.")
    p_mcp.add_argument("--provider", default=None, help="Embedding provider.")
    p_mcp.add_argument("--model", default=None, help="Embedding model name.")
    p_mcp.add_argument("--api-key", default=None, help="BYOK API key override.")
    p_mcp.add_argument("--base-url", default=None, help="Custom base URL.")
    p_mcp.add_argument("--auto-index", action="store_true", help="Re-index incrementally on startup.")

    # mcp-config
    p_cfg = sub.add_parser("mcp-config", help="Print ready-to-paste MCP client JSON config.")
    p_cfg.add_argument("path", type=Path, help="Path to repository.")
    p_cfg.add_argument("--provider", default="gemini", help="Embedding provider.")
    p_cfg.add_argument("--model", default=None, help="Optional embedding model override.")

    # serve
    p_srv = sub.add_parser("serve", help="Launch local Web UI with interactive 2D/3D code graph.")
    p_srv.add_argument("path", type=Path, help="Path to repository.")
    p_srv.add_argument("--db", type=Path, default=None, help="Custom SQLite index path.")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8000)
    p_srv.add_argument("--provider", default="gemini", help="Default embedding provider in UI.")

    # init (autonomous local .graphrag/ workspace generator)
    p_init = sub.add_parser(
        "init",
        help="Initialize local .graphrag/ folder with index.db, auto-generated CATALOG.md, and local mcp.json.",
    )
    p_init.add_argument("path", type=Path, nargs="?", default=Path("."), help="Path to project directory.")
    p_init.add_argument("--provider", default="hash", help="Embedding provider (default: hash).")
    p_init.add_argument("--model", default=None, help="Optional embedding model override.")
    p_init.add_argument("--lang", default="ru", choices=["ru", "uk", "en"], help="Catalog language.")

    # check (CI/CD security & architecture quality gate — $0 offline)
    p_chk = sub.add_parser(
        "check",
        help="Run zero-cost static & graph security/architecture audit for CI/CD gates.",
    )
    p_chk.add_argument("path", type=Path, nargs="?", default=Path("."), help="Path to repository.")
    p_chk.add_argument("--db", type=Path, default=None, help="Optional SQLite index path.")
    p_chk.add_argument(
        "--fail-on-critical",
        action="store_true",
        help="Exit with code 1 if any critical findings or dependency cycles are detected.",
    )
    p_chk.add_argument("--lang", default="en", choices=["ru", "uk", "en"], help="Report language.")
    p_chk.add_argument("--json", action="store_true", dest="as_json", help="Print full JSON report.")

    # pr-review (GitHub PR Review & Blast Radius Bot — $0 offline)
    p_pr = sub.add_parser(
        "pr-review",
        help="Generate a Markdown/JSON PR review combining git diff blast radius and SAST/Taint audit.",
    )
    p_pr.add_argument("path", type=Path, nargs="?", default=Path("."), help="Path to repository.")
    p_pr.add_argument("--db", type=Path, default=None, help="Optional SQLite index path.")
    p_pr.add_argument("--base", default="HEAD~1", help="Base git ref to diff against (default: HEAD~1).")
    p_pr.add_argument("--lang", default="en", choices=["ru", "uk", "en"], help="Report language (default: en).")
    p_pr.add_argument("--depth", type=int, default=3, help="Blast-radius hop depth (default: 3).")
    p_pr.add_argument(
        "--fail-on",
        default="none",
        choices=["none", "critical", "warning"],
        help="Exit with code 1 when matching issues are found in changed files.",
    )
    p_pr.add_argument("--markdown-out", type=Path, default=None, help="Write Markdown PR comment to file.")
    p_pr.add_argument("--json", action="store_true", dest="as_json", help="Print full JSON report.")

    # init-ci (Generate GitHub Actions PR Review workflow)
    p_ci = sub.add_parser(
        "init-ci",
        help="Create .github/workflows/graphrag-pr.yml for automated $0 PR reviews.",
    )
    p_ci.add_argument("path", type=Path, nargs="?", default=Path("."), help="Path to repository.")
    p_ci.add_argument("--force", action="store_true", help="Overwrite existing workflow file.")

    # doctor
    p_doc = sub.add_parser("doctor", help="Diagnose local environment, parsers, SQLite FTS5, and audit log.")
    p_doc.add_argument("path", type=Path, nargs="?", default=Path("."), help="Optional repository path.")

    # license
    p_lic = sub.add_parser("license", help="Manage Solo Pro / Cloud & Freelance license keys.")
    lic_sub = p_lic.add_subparsers(dest="license_cmd", required=True)
    p_lic_issue = lic_sub.add_parser("issue", help="Generate an HMAC-signed GR-LOCAL license key.")
    p_lic_issue.add_argument("--email", required=True, help="Customer email bound to the license.")
    p_lic_issue.add_argument(
        "--plan",
        default="solo_pro",
        choices=["solo_pro", "cloud_freelance", "small_team", "scale", "pro"],
        help="Target plan.",
    )

    # sentinel
    p_sent = sub.add_parser("sentinel", help="Run LimitSentinel integrity and budget checks.")
    p_sent.add_argument("path", type=Path, nargs="?", default=Path("."), help="Repository path.")
    p_sent.add_argument("--dry-run", action="store_true", help="Format alerts without sending Resend emails.")

    # network-paths
    sub.add_parser("network-paths", help="Print machine-readable manifest of potential outbound network hosts.")

    # debug-bundle
    p_dbg = sub.add_parser("debug-bundle", help="Create a sanitized diagnostic zip bundle without secrets.")
    p_dbg.add_argument("path", type=Path, nargs="?", default=Path("."), help="Repository path.")
    p_dbg.add_argument("--out", type=Path, default=Path("graphrag-debug-bundle.zip"), help="Output zip path.")

    # install / uninstall
    p_inst = sub.add_parser("install", help="Atomically install GraphRAG instructions/MCP config with backup.")
    p_inst.add_argument("path", type=Path, nargs="?", default=Path("."), help="Repository path.")
    p_inst.add_argument("--target", default="claude", choices=["claude", "agents", "cursor"], help="Target client.")

    p_uninst = sub.add_parser("uninstall", help="Cleanly remove GraphRAG marker blocks and MCP config.")
    p_uninst.add_argument("path", type=Path, nargs="?", default=Path("."), help="Repository path.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "offline", False):
        os.environ["GRAPHRAG_OFFLINE"] = "1"
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )

    try:
        if args.command == "models":
            rows = [asdict(m) for m in list_models()]
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return 0

        if args.command == "index":
            prov = get_embedding_provider(
                provider=args.provider,
                model=args.model,
                api_key=args.api_key,
                base_url=args.base_url,
            )
            stats = index_repository(
                repo_path=args.path,
                db_path=args.db,
                provider=prov,
                force=args.force,
            )
            print(json.dumps(asdict(stats), ensure_ascii=False, indent=2))
            return 0

        if args.command == "query":
            db_path = resolve_db_path(args.path.resolve(), args.db)
            emb_prov = get_embedding_provider(
                provider=args.provider,
                model=args.model,
                api_key=args.api_key,
                base_url=args.base_url,
            )
            llm_prov = (
                get_llm_provider(
                    provider=args.llm_provider,
                    model=args.llm_model,
                    api_key=args.api_key,
                    base_url=args.base_url,
                )
                if args.generate
                else None
            )
            res = query_repository(
                query=args.question,
                db_path=db_path,
                provider=emb_prov,
                llm=llm_prov,
                top_k_seeds=args.top_k_seeds,
                hops=args.hops,
                max_nodes=args.max_nodes,
                alpha_semantic=args.alpha,
            )
            if args.context_out is not None:
                args.context_out.parent.mkdir(parents=True, exist_ok=True)
                args.context_out.write_text(res.compressed_context, encoding="utf-8")

            if args.as_json:
                print(json.dumps(asdict(res), ensure_ascii=False, indent=2))
            else:
                print(f"Model: {res.model_key} | Selected: {len(res.selected_nodes)}/{res.candidate_count} | "
                      f"Chars: {res.context_chars} | Est. tokens: {res.context_tokens} | {res.elapsed_sec}s")
                for nid in res.selected_nodes:
                    print(f"  - {nid}")
                if res.llm_answer:
                    print("\n--- ANSWER ---")
                    print(res.llm_answer)
            return 0

        if args.command == "inspect":
            db_path = resolve_db_path(args.path.resolve(), args.db)
            data = inspect_repository(
                db_path=db_path,
                top_pagerank=args.top_pagerank,
                symbol=args.symbol,
                export_graphml_path=args.export_graphml,
            )
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0

        if args.command == "serve-mcp":
            prov = get_embedding_provider(
                provider=args.provider,
                model=args.model,
                api_key=args.api_key,
                base_url=args.base_url,
            )
            server = GraphRAGMCPServer(
                repo_path=args.path,
                db_path=args.db,
                provider=prov,
                auto_index=args.auto_index,
            )
            server.serve_stdio()
            return 0

        if args.command == "mcp-config":
            cmd_args = [
                "-m",
                "graphrag_analyzer.cli",
                "serve-mcp",
                str(args.path.resolve()),
                "--provider",
                args.provider,
                "--auto-index",
            ]
            if args.model:
                cmd_args.extend(["--model", args.model])
            snippet = {
                "mcpServers": {
                    "graphrag-code-analyzer": {
                        "command": sys.executable,
                        "args": cmd_args,
                    }
                }
            }
            print(json.dumps(snippet, ensure_ascii=False, indent=2))
            return 0

        if args.command == "init":
            from graphrag_analyzer.retrieval.humanizer import build_project_brief

            repo_dir = args.path.resolve()
            meta_dir = repo_dir / ".graphrag"
            meta_dir.mkdir(parents=True, exist_ok=True)
            db_file = meta_dir / "index.db"

            prov = get_embedding_provider(provider=args.provider, model=args.model)
            stats = index_repository(repo_path=repo_dir, db_path=db_file, provider=prov)

            brief = build_project_brief(db_path=db_file, repo_name=repo_dir.name, lang=args.lang)
            catalog_path = meta_dir / "CATALOG.md"
            catalog_path.write_text(brief["markdown"], encoding="utf-8")

            mcp_args = [
                "-m",
                "graphrag_analyzer.cli",
                "serve-mcp",
                str(repo_dir),
                "--db",
                str(db_file),
                "--provider",
                args.provider,
                "--auto-index",
            ]
            if args.model:
                mcp_args.extend(["--model", args.model])
            mcp_cfg = {
                "mcpServers": {
                    f"graphrag-{repo_dir.name}": {
                        "command": sys.executable,
                        "args": mcp_args,
                    }
                }
            }
            mcp_path = meta_dir / "mcp.json"
            mcp_path.write_text(json.dumps(mcp_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

            print(
                json.dumps(
                    {
                        "ok": True,
                        "graphrag_dir": str(meta_dir),
                        "db_path": str(db_file),
                        "catalog_path": str(catalog_path),
                        "mcp_config_path": str(mcp_path),
                        "files_scanned": stats.files_scanned,
                        "total_nodes": stats.total_nodes,
                        "total_edges": stats.total_edges,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0

        if args.command == "check":
            import tempfile

            from graphrag_analyzer.analysis.auditor import run_static_and_graph_audit

            repo_dir = args.path.resolve()
            if not repo_dir.exists():
                raise FileNotFoundError(f"Repository path not found: {repo_dir}")

            prov = get_embedding_provider(provider="hash")
            if args.db is not None:
                db_file = args.db.resolve()
                index_repository(repo_path=repo_dir, db_path=db_file, provider=prov)
                report = run_static_and_graph_audit(db_path=db_file, repo_dir=repo_dir, lang=args.lang)
            else:
                with tempfile.TemporaryDirectory(prefix="graphrag_check_") as tmpdir:
                    db_file = Path(tmpdir) / "index.db"
                    index_repository(repo_path=repo_dir, db_path=db_file, provider=prov)
                    report = run_static_and_graph_audit(db_path=db_file, repo_dir=repo_dir, lang=args.lang)

            findings = report.get("findings", [])
            crit_count = sum(1 for f in findings if str(f.get("severity", "")).lower() == "critical")
            warn_count = sum(1 for f in findings if str(f.get("severity", "")).lower() == "warning")
            cycles_count = int(report.get("cycles_count", 0))
            if args.as_json:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            else:
                print(
                    f"GraphRAG Check | Health: {report.get('health_score', 100)}/100 | "
                    f"Critical: {crit_count} | Warnings: {warn_count} | Cycles: {cycles_count}"
                )
                for f in findings[:20]:
                    print(f"  [{str(f.get('severity', '')).upper()}] {f.get('rule_id')} {f.get('title')} ({f.get('file_path')})")

            if args.fail_on_critical and (crit_count > 0 or cycles_count > 0):
                return 1
            return 0

        if args.command == "pr-review":
            import tempfile

            from graphrag_analyzer.analysis import build_pr_review_report

            repo_dir = args.path.resolve()
            prov = get_embedding_provider(provider="hash")
            if args.db is not None:
                db_file = args.db.resolve()
                if not db_file.exists():
                    index_repository(repo_path=repo_dir, db_path=db_file, provider=prov)
                report = build_pr_review_report(
                    db_path=db_file,
                    repo_dir=repo_dir,
                    base_ref=args.base,
                    lang=args.lang,
                    depth=args.depth,
                )
            else:
                with tempfile.TemporaryDirectory(prefix="graphrag_pr_") as tmpdir:
                    db_file = Path(tmpdir) / "index.db"
                    index_repository(repo_path=repo_dir, db_path=db_file, provider=prov)
                    report = build_pr_review_report(
                        db_path=db_file,
                        repo_dir=repo_dir,
                        base_ref=args.base,
                        lang=args.lang,
                        depth=args.depth,
                    )

            if args.markdown_out is not None:
                args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
                args.markdown_out.write_text(report["markdown"], encoding="utf-8")

            if args.as_json:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            else:
                print(report["markdown"])

            counts = report.get("counts", {})
            if args.fail_on == "critical" and counts.get("critical", 0) > 0:
                return 1
            if args.fail_on == "warning" and (counts.get("critical", 0) + counts.get("warning", 0)) > 0:
                return 1
            return 0

        if args.command == "init-ci":
            from graphrag_analyzer.analysis import GITHUB_PR_WORKFLOW_YAML

            repo_dir = args.path.resolve()
            wf_path = repo_dir / ".github" / "workflows" / "graphrag-pr.yml"
            if wf_path.exists() and not args.force:
                print(f"Workflow already exists: {wf_path} (use --force to overwrite)")
                return 0
            wf_path.parent.mkdir(parents=True, exist_ok=True)
            wf_path.write_text(GITHUB_PR_WORKFLOW_YAML, encoding="utf-8")
            print(f"Created GitHub Actions PR Review workflow: {wf_path}")
            return 0

        if args.command == "doctor":
            from dotenv import load_dotenv

            from graphrag_analyzer.parsers.js_ts_parser import TREE_SITTER_AVAILABLE
            from graphrag_analyzer.security_gate import is_offline_mode, verify_audit_chain

            load_dotenv()
            repo_dir = args.path.resolve()
            db_file = resolve_db_path(repo_dir, None)
            audit_file = db_file.parent / "audit.jsonl"
            audit_ok, audit_count = verify_audit_chain(audit_file)

            fts5_ok = False
            try:
                conn = sqlite3.connect(":memory:")
                conn.execute("CREATE VIRTUAL TABLE _t USING fts5(x)")
                conn.close()
                fts5_ok = True
            except sqlite3.OperationalError:
                fts5_ok = False

            try:
                import pypdf  # noqa: F401
                pypdf_ok = True
            except ImportError:
                pypdf_ok = False

            checks = {
                "python": sys.version.split()[0],
                "sqlite_fts5": fts5_ok,
                "tree_sitter": TREE_SITTER_AVAILABLE,
                "pypdf": pypdf_ok,
                "git_in_path": shutil.which("git") is not None,
                "offline_mode": is_offline_mode(),
                "index_db_exists": db_file.is_file(),
                "audit_jsonl_ok": audit_ok,
                "audit_jsonl_entries": audit_count,
                "env_configured": {
                    k: bool(os.getenv(k, "").strip())
                    for k in (
                        "GEMINI_API_KEY",
                        "OPENAI_API_KEY",
                        "RESEND_API_KEY",
                        "PADDLE_CLIENT_TOKEN",
                        "PADDLE_WEBHOOK_SECRET",
                        "GRAPHRAG_LICENSE_SECRET",
                    )
                },
            }
            print(json.dumps(checks, ensure_ascii=False, indent=2))
            return 0 if (fts5_ok and audit_ok) else 1

        if args.command == "license" and args.license_cmd == "issue":
            from dotenv import load_dotenv

            from graphrag_analyzer.web.auth import AuthManager

            load_dotenv()
            key = AuthManager.generate_license_key(email=args.email, plan=args.plan)
            print(key)
            return 0

        if args.command == "network-paths":
            from graphrag_analyzer.security_gate import get_network_paths_manifest

            print(json.dumps(get_network_paths_manifest(), ensure_ascii=False, indent=2))
            return 0

        if args.command == "debug-bundle":
            import zipfile

            from graphrag_analyzer.security_gate import (
                get_network_paths_manifest,
                redact_secrets,
                verify_audit_chain,
            )

            repo_dir = args.path.resolve()
            db_file = resolve_db_path(repo_dir, None)
            audit_file = db_file.parent / "audit.jsonl"
            audit_ok, audit_count = verify_audit_chain(audit_file)
            out_zip = args.out.resolve()
            out_zip.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                meta = {
                    "python": sys.version.split()[0],
                    "audit_ok": audit_ok,
                    "audit_entries": audit_count,
                    "network_paths": get_network_paths_manifest(),
                }
                zf.writestr("diagnostics.json", json.dumps(meta, ensure_ascii=False, indent=2))
                if audit_file.is_file():
                    clean_audit, _ = redact_secrets(audit_file.read_text(encoding="utf-8", errors="replace"))
                    zf.writestr("audit.jsonl", clean_audit)
                budget_file = db_file.parent / "finops_budget.json"
                if budget_file.is_file():
                    zf.writestr("finops_budget.json", budget_file.read_text(encoding="utf-8", errors="replace"))
            print(f"Debug bundle saved: {out_zip}")
            return 0

        if args.command == "install":
            repo_dir = args.path.resolve()
            repo_dir.mkdir(parents=True, exist_ok=True)
            marker_start = "<!-- graphrag:start -->"
            marker_end = "<!-- graphrag:end -->"
            block = (
                f"{marker_start}\n"
                "## GraphRAG Code Analyzer\n"
                "- Use MCP tools (`search_code_graph`, `get_impact`, `get_architecture_map`, "
                "`get_node_code`, `distill_log`) before broad grep.\n"
                f"{marker_end}\n"
            )
            if args.target in ("claude", "agents"):
                doc_name = "CLAUDE.md" if args.target == "claude" else "AGENTS.md"
                doc_path = repo_dir / doc_name
                existing = doc_path.read_text(encoding="utf-8") if doc_path.is_file() else ""
                if doc_path.is_file():
                    shutil.copy2(doc_path, repo_dir / f"{doc_name}.bak")
                if marker_start in existing and marker_end in existing:
                    pre = existing.split(marker_start, 1)[0]
                    post = existing.split(marker_end, 1)[1].lstrip("\n")
                    updated = pre + block + post
                else:
                    sep = "\n" if existing and not existing.endswith("\n") else ""
                    updated = existing + sep + block
                doc_path.write_text(updated, encoding="utf-8")
                print(f"Installed GraphRAG block into {doc_path}")
            else:
                cursor_dir = repo_dir / ".cursor"
                cursor_dir.mkdir(parents=True, exist_ok=True)
                cfg_path = cursor_dir / "mcp.json"
                cfg = {
                    "mcpServers": {
                        "graphrag-code-analyzer": {
                            "command": sys.executable,
                            "args": ["-m", "graphrag_analyzer.cli", "serve-mcp", str(repo_dir), "--auto-index"],
                        }
                    }
                }
                cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
                print(f"Installed Cursor MCP config at {cfg_path}")
            return 0

        if args.command == "uninstall":
            repo_dir = args.path.resolve()
            marker_start = "<!-- graphrag:start -->"
            marker_end = "<!-- graphrag:end -->"
            removed = 0
            for doc_name in ("CLAUDE.md", "AGENTS.md"):
                doc_path = repo_dir / doc_name
                if doc_path.is_file():
                    text = doc_path.read_text(encoding="utf-8")
                    if marker_start in text and marker_end in text:
                        pre = text.split(marker_start, 1)[0]
                        post = text.split(marker_end, 1)[1].lstrip("\n")
                        doc_path.write_text((pre + post).rstrip() + ("\n" if (pre + post).strip() else ""), encoding="utf-8")
                        removed += 1
            cursor_cfg = repo_dir / ".cursor" / "mcp.json"
            if cursor_cfg.is_file() and "graphrag-code-analyzer" in cursor_cfg.read_text(encoding="utf-8", errors="replace"):
                cursor_cfg.unlink()
                removed += 1
            print(f"Uninstalled GraphRAG integrations (items removed: {removed})")
            return 0

        if args.command == "sentinel":
            from graphrag_analyzer.limit_sentinel import LimitSentinel
            from graphrag_analyzer.security_gate import BudgetGuard

            repo_dir = args.path.resolve()
            gr_dir = repo_dir / ".graphrag"
            sentinel = LimitSentinel(
                audit_path=gr_dir / "audit.jsonl",
                alert_state_path=gr_dir / "sentinel_alerts.json",
            )
            budget = BudgetGuard(state_path=gr_dir / "budget.json", audit_path=gr_dir / "audit.jsonl")
            findings = [
                sentinel.check_plan_quota_sync("free", max_spaces=0, max_storage_bytes=0, webhook_rpm=0),
                sentinel.check_counter_anomalies(budget._load_state()),
                sentinel.check_clock_skew(),
            ]
            res = sentinel.evaluate_all(findings, dry_run=bool(args.dry_run))
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res["ok"] else 2

        if args.command == "serve":
            import uvicorn
            from dotenv import load_dotenv

            from graphrag_analyzer.web.app import create_app

            load_dotenv()
            app = create_app(
                repo_path=args.path,
                db_path=args.db,
                default_provider=args.provider,
            )
            uvicorn.run(app, host=args.host, port=args.port)
            return 0
    except ProviderError as exc:
        print(f"Provider error: {exc}", file=sys.stderr)
        return 2
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
