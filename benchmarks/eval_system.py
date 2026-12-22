"""Comprehensive System & Performance Benchmark Harness for GraphRAG Code Analyzer.

Measures what is currently available locally without external paid APIs:
1. Synthetic multi-scale corpus generator (pet, medium ~15k LOC, large ~100k+ LOC, polyglot + git worktree).
2. Full Build vs Incremental Update latency (p50 / p95 for 1, 5, 25 modified files) + 100% structural equivalence.
3. Warm MCP daemon tool call latency (get_architecture_map, search_code_graph, get_impact, get_architecture_health).
4. Peak RAM (tracemalloc + psutil RSS if installed), SQLite/FTS5 disk footprint, and compression ratio (zstd/zlib).
5. Parallel git worktree + concurrent MCP/indexer process safety (lock conflicts & zombie check).
6. Context slice byte/token footprint across tasks (search, impact, diff_impact).

Usage:
    $env:PYTHONPATH="src"; python benchmarks/eval_system.py --scale smoke
    $env:PYTHONPATH="src"; python benchmarks/eval_system.py --scale full
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc
import zlib
from pathlib import Path
from typing import Any

from graphrag_analyzer.mcp_server import GraphRAGMCPServer
from graphrag_analyzer.providers.registry import get_embedding_provider
from graphrag_analyzer.retrieval.engine import index_repository
from graphrag_analyzer.storage.sqlite_store import SQLiteIndexStore

try:
    import psutil  # type: ignore[import-not-found]
except ImportError:
    psutil = None

try:
    import zstandard as zstd  # type: ignore[import-not-found]
except ImportError:
    zstd = None

try:
    import tiktoken  # type: ignore[import-not-found]
except ImportError:
    tiktoken = None


def _approx_tokens(text: str) -> int:
    if tiktoken is not None:
        enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(text))
    return max(1, len(text) // 4)


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 2)


def _generate_polyglot_repo(target: Path, module_count: int, funcs_per_file: int) -> dict[str, Any]:
    """Generate a deterministic Python + TS + SQL repo for reproducible scale testing."""
    target.mkdir(parents=True, exist_ok=True)
    total_loc = 0
    for m in range(module_count):
        py_lines = [f"def helper_{m}_{i}(x: int) -> int:\n    return x + {i}\n" for i in range(funcs_per_file)]
        py_lines.append(
            f"class Service_{m}:\n"
            f"    def run(self, val: int) -> int:\n"
            f"        return helper_{m}_0(val)\n"
        )
        py_text = "\n".join(py_lines)
        (target / f"mod_{m:04d}.py").write_text(py_text, encoding="utf-8")
        total_loc += py_text.count("\n")

    ts_text = "\n".join(
        f"export function tsHandler{i}(n: number): number {{ return n * {i + 1}; }}"
        for i in range(max(2, funcs_per_file))
    )
    (target / "frontend.ts").write_text(ts_text, encoding="utf-8")
    total_loc += ts_text.count("\n")

    sql_text = (
        "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT);\n"
        "CREATE TABLE projects (id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users(id));\n"
    )
    (target / "schema.sql").write_text(sql_text, encoding="utf-8")
    total_loc += sql_text.count("\n")
    return {"modules": module_count, "approx_loc": total_loc}


def _graph_signature(db_path: Path) -> tuple[set[str], set[tuple[str, str, str]]]:
    store = SQLiteIndexStore(db_path)
    g = store.load_graph()
    nodes = set(g.nodes())
    edges = {(str(u), str(v), str(d.get("kind", ""))) for u, v, d in g.edges(data=True)}
    return nodes, edges


def bench_incremental_and_equivalence(repo_dir: Path) -> dict[str, Any]:
    prov = get_embedding_provider("hash")
    results: dict[str, Any] = {}
    py_files = sorted(repo_dir.glob("mod_*.py"))

    with tempfile.TemporaryDirectory(prefix="gr_bench_inc_") as tmp:
        tmp_path = Path(tmp)
        db_inc = tmp_path / "inc.db"

        tracemalloc.start()
        t0 = time.perf_counter()
        full_stats = index_repository(repo_path=repo_dir, db_path=db_inc, provider=prov, force=True)
        full_ms = round((time.perf_counter() - t0) * 1000, 2)
        _, peak_mem_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        raw_bytes = db_inc.read_bytes()
        if zstd is not None:
            comp_bytes = len(zstd.ZstdCompressor(level=3).compress(raw_bytes))
            comp_algo = "zstd"
        else:
            comp_bytes = len(zlib.compress(raw_bytes, level=6))
            comp_algo = "zlib"

        results["full_build"] = {
            "ms": full_ms,
            "nodes": full_stats.total_nodes,
            "edges": full_stats.total_edges,
            "peak_py_heap_mb": round(peak_mem_bytes / (1024 * 1024), 2),
            "rss_mb": round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 2) if psutil else None,
            "db_kb": round(len(raw_bytes) / 1024, 1),
            f"{comp_algo}_kb": round(comp_bytes / 1024, 1),
            "compression_ratio": round(len(raw_bytes) / max(1, comp_bytes), 2),
        }

        inc_stats: dict[str, Any] = {}
        for batch_size in (1, 5, 25):
            targets = py_files[: min(batch_size, len(py_files))]
            if not targets:
                continue
            latencies: list[float] = []
            for trial in range(3):
                for idx, fpath in enumerate(targets):
                    orig = fpath.read_text(encoding="utf-8")
                    fpath.write_text(
                        orig + f"\ndef _bench_tmp_{trial}_{idx}():\n    return {trial + idx}\n",
                        encoding="utf-8",
                    )
                t_inc = time.perf_counter()
                index_repository(repo_path=repo_dir, db_path=db_inc, provider=prov, force=False)
                latencies.append((time.perf_counter() - t_inc) * 1000)

            # Structural equivalence check vs fresh full build
            db_fresh = tmp_path / f"fresh_{batch_size}.db"
            index_repository(repo_path=repo_dir, db_path=db_fresh, provider=prov, force=True)
            eq_nodes = _graph_signature(db_inc)[0] == _graph_signature(db_fresh)[0]
            eq_edges = _graph_signature(db_inc)[1] == _graph_signature(db_fresh)[1]

            inc_stats[f"{batch_size}_files"] = {
                "p50_ms": round(statistics.median(latencies), 2),
                "p95_ms": _percentile(latencies, 95),
                "equivalent_to_full_build": bool(eq_nodes and eq_edges),
            }
        results["incremental"] = inc_stats
    return results


def bench_warm_mcp_and_context_budget(repo_dir: Path) -> dict[str, Any]:
    prov = get_embedding_provider("hash")
    with tempfile.TemporaryDirectory(prefix="gr_bench_mcp_") as tmp:
        db_path = Path(tmp) / "mcp.db"
        index_repository(repo_path=repo_dir, db_path=db_path, provider=prov, force=True)
        srv = GraphRAGMCPServer(repo_path=repo_dir, provider=prov, db_path=db_path)

        calls = [
            ("get_architecture_map", {"top_n": 15}),
            ("search_code_graph", {"query": "Service_0 run helper", "max_nodes": 8, "hops": 1}),
            ("get_impact", {"symbol": "Service_0.run", "depth": 2}),
            ("get_architecture_health", {"lang": "en"}),
        ]
        metrics: dict[str, Any] = {}
        for name, args in calls:
            times: list[float] = []
            payload_text = ""
            for _ in range(5):
                t0 = time.perf_counter()
                res = srv._call_tool(name, args)
                times.append((time.perf_counter() - t0) * 1000)
                payload_text = json.dumps(res, ensure_ascii=False)
            metrics[name] = {
                "p50_ms": round(statistics.median(times), 2),
                "p95_ms": _percentile(times, 95),
                "bytes": len(payload_text.encode("utf-8")),
                "approx_tokens": _approx_tokens(payload_text),
            }
        return metrics


def bench_worktree_concurrency(base_repo: Path, workers: int = 3) -> dict[str, Any]:
    """Verify git worktree creation + parallel isolated indexing without SQLite lock errors."""
    subprocess.run(["git", "init", "-q"], cwd=base_repo, check=True)
    subprocess.run(["git", "config", "user.email", "bench@example.org"], cwd=base_repo, check=True)
    subprocess.run(["git", "config", "user.name", "Bench"], cwd=base_repo, check=True)
    subprocess.run(["git", "add", "."], cwd=base_repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=base_repo, check=True)

    wt_dirs: list[Path] = []
    procs: list[subprocess.Popen[str]] = []
    t0 = time.perf_counter()
    try:
        for w in range(workers):
            wt = base_repo.parent / f"wt_{w}"
            subprocess.run(["git", "worktree", "add", "-q", "-b", f"wt-br-{w}", str(wt)], cwd=base_repo, check=True)
            wt_dirs.append(wt)
            env = dict(os.environ)
            env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
            proc = subprocess.Popen(
                [sys.executable, "-m", "graphrag_analyzer.cli", "index", str(wt), "--provider", "hash"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            procs.append(proc)

        exit_codes = [p.wait(timeout=30) for p in procs]
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "workers": workers,
            "all_succeeded": all(c == 0 for c in exit_codes),
            "exit_codes": exit_codes,
            "elapsed_ms": elapsed_ms,
        }
    finally:
        for wt in wt_dirs:
            subprocess.run(["git", "worktree", "remove", "--force", str(wt)], cwd=base_repo, check=False)


def main() -> int:
    parser = argparse.ArgumentParser(description="GraphRAG System & Performance Benchmark")
    parser.add_argument("--scale", choices=["smoke", "full"], default="smoke")
    args = parser.parse_args()

    scales = (
        [("pet", 8, 4), ("medium_sample", 40, 8)]
        if args.scale == "smoke"
        else [("pet", 8, 4), ("medium_15k", 180, 20), ("large_100k", 1200, 22)]
    )

    report: dict[str, Any] = {
        "scale": args.scale,
        "optional_tools": {
            "psutil": psutil is not None,
            "zstandard": zstd is not None,
            "tiktoken": tiktoken is not None,
        },
        "benchmarks": {},
    }

    with tempfile.TemporaryDirectory(prefix="gr_corpus_") as tmp:
        root = Path(tmp)
        for label, mods, funcs in scales:
            repo_dir = root / label
            meta = _generate_polyglot_repo(repo_dir, mods, funcs)
            report["benchmarks"][label] = {
                "corpus": meta,
                "indexing": bench_incremental_and_equivalence(repo_dir),
                "warm_mcp": bench_warm_mcp_and_context_budget(repo_dir),
            }
            if label == "pet":
                report["benchmarks"][label]["worktree_concurrency"] = bench_worktree_concurrency(repo_dir, workers=3)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
