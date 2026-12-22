"""Automated Cross-Lingual Code Embedding Benchmark (RU / UK / EN -> Code Graph).

Usage (100% free local baseline):
    $env:PYTHONPATH="src"; python benchmarks/eval_embeddings.py --providers hash

Usage (with local Ollama or commercial APIs in Stage 16):
    $env:PYTHONPATH="src"; python benchmarks/eval_embeddings.py --providers hash ollama:qwen3-embedding:0.6b mistral:codestral-embed voyage:voyage-code-3
"""
from __future__ import annotations

import argparse
import json
import math
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np

from graphrag_analyzer.providers.registry import get_embedding_provider
from graphrag_analyzer.retrieval.engine import index_repository, query_repository
from graphrag_analyzer.storage.quantization import dequantize_int8, quantize_int8
from graphrag_analyzer.storage.sqlite_store import SQLiteIndexStore

# 15 curated cross-lingual queries (RU / UK / EN) targeting real symbols in src/graphrag_analyzer/
BENCHMARK_QUERIES: list[tuple[str, str, tuple[str, ...]]] = [
    ("en", "SQLite FTS5 BM25 full-text search", ("search_fts", "sqlite_store.py")),
    ("en", "Paddle webhook HMAC signature verification", ("api_paddle_webhook", "set_user_plan")),
    ("en", "6-digit email verification code register", ("verify_email_code", "issue_verification_code")),
    ("en", "tree-sitter Java Go Rust polyglot parser", ("PolyglotTreeSitterParser", "polyglot_ts.py")),
    ("en", "SQL CREATE TABLE foreign keys parser", ("SQLSchemaParser", "sql_parser.py")),
    ("ru", "поиск циклических зависимостей и мертвого кода", ("analyze_architecture_health", "health.py")),
    ("ru", "генерация mermaid диаграммы архитектуры", ("build_mermaid_diagram", "humanizer.py")),
    ("ru", "упаковка контекста для ChatGPT и Claude", ("build_llm_context_pack", "humanizer.py")),
    ("ru", "поиск дубликатов кода по векторам", ("_detect_semantic_duplicates", "auditor.py")),
    ("ru", "симуляция изменений what if радиус влияния", ("simulate_what_if_change", "auditor.py")),
    ("uk", "перевірка сили пароля і реєстрація користувача", ("evaluate_password_strength", "auth.py")),
    ("uk", "автовизначення провайдера за API ключем", ("detect_provider_from_key", "discovery.py")),
    ("uk", "генерація юніт тестів pytest vitest", ("generate_unit_tests_for_node", "auditor.py")),
    ("uk", "парсинг документів markdown docx pdf", ("DocumentKnowledgeParser", "documents.py")),
    ("uk", "відстеження шляхів атак taint flow", ("_detect_taint_flows", "auditor.py")),
]


def _dcg(relevances: list[int]) -> float:
    return sum(rel / math.log2(idx + 2) for idx, rel in enumerate(relevances))


def evaluate_provider(repo_path: Path, provider_spec: str) -> dict[str, Any]:
    """Run full Recall@5, MRR, NDCG@10, latency, and int8 compression evaluation for one provider."""
    if ":" in provider_spec:
        prov_name, model_name = provider_spec.split(":", 1)
    else:
        prov_name, model_name = provider_spec, None

    prov = get_embedding_provider(provider=prov_name, model=model_name)

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "bench.db"
        t0 = time.perf_counter()
        stats = index_repository(repo_path=repo_path, db_path=db_path, provider=prov, force=True)
        index_ms = round((time.perf_counter() - t0) * 1000, 1)

        store = SQLiteIndexStore(db_path)
        node_ids, matrix = store.load_embedding_matrix(prov.model_key)

        # Measure int8 quantization retention & byte savings
        f32_bytes = int(matrix.nbytes)
        q_mat, scales = quantize_int8(matrix)
        int8_bytes = int(q_mat.nbytes + scales.nbytes)
        recon = dequantize_int8(q_mat, scales)
        cos_retention = 1.0
        if matrix.shape[0] > 0:
            dots = np.sum(matrix * recon, axis=1)
            den = np.linalg.norm(matrix, axis=1) * np.linalg.norm(recon, axis=1)
            valid = den > 0
            if np.any(valid):
                cos_retention = float(np.mean(dots[valid] / den[valid]))

        hits_at_5 = 0
        mrr_sum = 0.0
        ndcg_sum = 0.0
        latencies: list[float] = []

        for _lang, q_text, targets in BENCHMARK_QUERIES:
            qt0 = time.perf_counter()
            res = query_repository(
                query=q_text,
                db_path=db_path,
                provider=prov,
                top_k_seeds=5,
                hops=1,
                max_nodes=10,
            )
            latencies.append((time.perf_counter() - qt0) * 1000)

            ranked = res.selected_nodes[:10]
            rels = [1 if any(t.lower() in nid.lower() for t in targets) else 0 for nid in ranked]
            if any(rels[:5]):
                hits_at_5 += 1
            first_rank = next((i + 1 for i, r in enumerate(rels) if r == 1), 0)
            if first_rank > 0:
                mrr_sum += 1.0 / first_rank
            ideal = sorted(rels, reverse=True)
            idcg = _dcg(ideal)
            ndcg_sum += (_dcg(rels) / idcg) if idcg > 0 else 0.0

        n_q = len(BENCHMARK_QUERIES)
        return {
            "provider_spec": provider_spec,
            "model_key": prov.model_key,
            "nodes": stats.total_nodes,
            "dim": int(matrix.shape[1]) if matrix.ndim == 2 else 0,
            "index_ms": index_ms,
            "avg_query_ms": round(sum(latencies) / max(1, n_q), 2),
            "recall_at_5": round(hits_at_5 / n_q, 4),
            "mrr": round(mrr_sum / n_q, 4),
            "ndcg_at_10": round(ndcg_sum / n_q, 4),
            "f32_kb": round(f32_bytes / 1024, 1),
            "int8_kb": round(int8_bytes / 1024, 1),
            "int8_cosine_retention": round(cos_retention, 5),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="GraphRAG Cross-Lingual Code Embedding Benchmark")
    parser.add_argument("--repo", type=Path, default=Path("src/graphrag_analyzer"))
    parser.add_argument("--providers", nargs="+", default=["hash"])
    args = parser.parse_args()

    results = []
    for spec in args.providers:
        try:
            results.append(evaluate_provider(args.repo, spec))
        except Exception as exc:
            results.append({"provider_spec": spec, "error": str(exc)})

    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
