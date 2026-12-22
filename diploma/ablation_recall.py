"""Isolated thesis benchmark & ablation script (zero coupling into src/).

Compares v2 scope-aware AST graph + class skeletons against full-file baseline and
Top-K cosine retrieval across selectable embedding providers.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np

from graphrag_analyzer.graph.builder import build_graph, summarize_graph
from graphrag_analyzer.parsers.python_ast import PythonASTParser
from graphrag_analyzer.providers.registry import get_embedding_provider
from graphrag_analyzer.retrieval.engine import build_compressed_context, collect_graph_neighborhood


def _cosine_scores(matrix: np.ndarray, q_vec: np.ndarray) -> np.ndarray:
    q_norm = float(np.linalg.norm(q_vec))
    row_norms = np.linalg.norm(matrix, axis=1)
    denom = row_norms * q_norm
    sims = np.zeros(matrix.shape[0], dtype=np.float32)
    valid = denom > 0.0
    if np.any(valid):
        sims[valid] = (matrix[valid] @ q_vec) / denom[valid]
    return sims


def _recall_at_k(selected_ids: list[str], gold_qnames: list[str]) -> tuple[float, int, int]:
    if not gold_qnames:
        return 0.0, 0, 0
    sel_qnames = {nid.split("::", 1)[-1] for nid in selected_ids}
    hits = len(sel_qnames & set(gold_qnames))
    return round(hits / len(gold_qnames), 4), hits, len(gold_qnames)


def run_benchmark(
    repos_root: Path,
    gold_path: Path,
    provider_name: str,
    model_name: str | None,
    output_path: Path,
) -> dict[str, Any]:
    gold = json.loads(gold_path.read_text(encoding="utf-8"))
    parser = PythonASTParser()
    provider = get_embedding_provider(provider=provider_name, model=model_name)

    target_data: dict[str, dict[str, Any]] = {}
    graph_stats: dict[str, Any] = {}

    for target, spec in gold["targets"].items():
        file_paths = [repos_root / rel for rel in spec["files"]]
        parsed = []
        raw_chars = 0
        for fp in file_paths:
            if not fp.is_file():
                raise FileNotFoundError(f"Benchmark repo file not found: {fp}")
            raw_chars += len(fp.read_text(encoding="utf-8"))
            pf = parser.parse_file(fp, root=repos_root)
            if pf is not None:
                parsed.append(pf)

        graph = build_graph(parsed)
        summary = summarize_graph(graph)
        graph_stats[target] = {
            **summary,
            "baseline_chars": raw_chars,
            "baseline_est_tokens": max(1, raw_chars // 4),
        }

        node_ids = list(graph.nodes())
        payloads = [
            f"node_id: {nid}\nentity_type: {graph.nodes[nid]['entity_type']}\n"
            f"qualified_name: {graph.nodes[nid]['qualified_name']}\n"
            f"file_path: {graph.nodes[nid]['file_path']}\n\n{graph.nodes[nid]['code']}"
            for nid in node_ids
        ]
        vecs = provider.embed(payloads)
        matrix = np.vstack(vecs).astype(np.float32)
        target_data[target] = {
            "graph": graph,
            "node_ids": node_ids,
            "matrix": matrix,
            "baseline_chars": raw_chars,
        }

    scenarios_out: list[dict[str, Any]] = []
    for sc in gold["scenarios"]:
        target = sc["target"]
        query = sc["query"]
        gold_qnames = sc["gold_qnames"]
        td = target_data[target]
        graph = td["graph"]
        node_ids: list[str] = td["node_ids"]
        matrix: np.ndarray = td["matrix"]

        q_vec = provider.embed([query])[0]
        sims = _cosine_scores(matrix, q_vec)
        sim_map = {node_ids[i]: float(sims[i]) for i in range(len(node_ids))}
        order = np.argsort(-sims)

        cos8 = [node_ids[int(i)] for i in order[:8]]
        cos_r, cos_h, g_tot = _recall_at_k(cos8, gold_qnames)
        cos_edges = graph.subgraph(set(cos8)).number_of_edges()

        seed_ids = [node_ids[int(i)] for i in order[:3]]
        candidates = collect_graph_neighborhood(graph, seed_ids, hops=1) or set(seed_ids)
        max_pr = max((float(graph.nodes[n].get("pagerank", 0.0)) for n in candidates), default=1.0) or 1.0

        ranked = sorted(
            (
                (
                    nid,
                    0.7 * max(0.0, sim_map.get(nid, 0.0))
                    + 0.3 * (float(graph.nodes[nid].get("pagerank", 0.0)) / max_pr)
                    + (0.15 if nid in seed_ids else 0.0),
                )
                for nid in candidates
            ),
            key=lambda x: x[1],
            reverse=True,
        )
        rag8 = [nid for nid, _ in ranked[:8]]
        rag_r, rag_h, _ = _recall_at_k(rag8, gold_qnames)
        rag_edges = graph.subgraph(set(rag8)).number_of_edges()

        ctx = build_compressed_context(graph, rag8)
        cmp_ratio = round(td["baseline_chars"] / max(1, len(ctx)), 2)
        savings_pct = round((1.0 - len(ctx) / max(1, td["baseline_chars"])) * 100.0, 2)

        scenarios_out.append(
            {
                "target": target,
                "query": query,
                "gold_total": g_tot,
                "cosine_top8": {"recall": cos_r, "hits": cos_h, "subgraph_edges": cos_edges},
                "graphrag_v2": {
                    "recall": rag_r,
                    "hits": rag_h,
                    "subgraph_edges": rag_edges,
                    "context_chars": len(ctx),
                    "compression_ratio": cmp_ratio,
                    "savings_pct": savings_pct,
                    "selected_nodes": rag8,
                },
            }
        )

    report = {
        "model_key": provider.model_key,
        "graph_stats": graph_stats,
        "scenarios": scenarios_out,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run isolated diploma benchmark on v2 GraphRAG core.")
    parser.add_argument(
        "--repos-root",
        type=Path,
        default=Path("../graphrag_legacy/graphrag-code-analyzer/repos"),
    )
    parser.add_argument("--gold", type=Path, default=Path("diploma/gold_6_scenarios.json"))
    parser.add_argument("--provider", default="hash")
    parser.add_argument("--model", default=None)
    parser.add_argument("--output", type=Path, default=Path("diploma/results/benchmark_v2.json"))
    args = parser.parse_args()

    report = run_benchmark(args.repos_root, args.gold, args.provider, args.model, args.output)
    print(json.dumps(report["graph_stats"], ensure_ascii=False, indent=2))
    for sc in report["scenarios"]:
        c = sc["cosine_top8"]
        r = sc["graphrag_v2"]
        print(
            f"{sc['target']:8} | Cos R@8={c['recall']:.2f} (edges={c['subgraph_edges']:2}) | "
            f"GraphRAG v2 R@8={r['recall']:.2f} (edges={r['subgraph_edges']:2}) | "
            f"Compression={r['compression_ratio']}x ({r['savings_pct']}%)"
        )


if __name__ == "__main__":
    main()
