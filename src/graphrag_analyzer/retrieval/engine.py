from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import networkx as nx
import numpy as np

from graphrag_analyzer.config import DEFAULT_INDEX_RELATIVE_PATH
from graphrag_analyzer.graph.builder import build_graph, export_graphml, summarize_graph
from graphrag_analyzer.models import IndexStats, QueryResult
from graphrag_analyzer.parsers.base import BaseCodeParser
from graphrag_analyzer.parsers.multi import MultiLanguageParser
from graphrag_analyzer.providers.base import EmbeddingProvider, LLMProvider
from graphrag_analyzer.security_gate import redact_secrets
from graphrag_analyzer.storage.sqlite_store import SQLiteIndexStore

logger = logging.getLogger(__name__)


def resolve_db_path(repo_path: Path, db_path: Path | None = None) -> Path:
    if db_path is not None:
        return Path(db_path)
    base = repo_path.parent if repo_path.is_file() else repo_path
    return base / DEFAULT_INDEX_RELATIVE_PATH


def collect_graph_neighborhood(graph: nx.DiGraph, seeds: list[str], hops: int) -> set[str]:
    """Collect bidirectional k-hop neighborhood around seed nodes."""
    visited: set[str] = {n for n in seeds if graph.has_node(n)}
    frontier: set[str] = set(visited)
    for _ in range(max(0, hops)):
        next_frontier: set[str] = set()
        for node in frontier:
            next_frontier.update(graph.successors(node))
            next_frontier.update(graph.predecessors(node))
        next_frontier -= visited
        visited.update(next_frontier)
        frontier = next_frontier
    return visited


def build_compressed_context(graph: nx.DiGraph, selected_nodes: list[str]) -> str:
    """Format selected graph nodes into a compact context string with canonical metadata."""
    blocks: list[str] = []
    for nid in selected_nodes:
        if not graph.has_node(nid):
            continue
        attrs = graph.nodes[nid]
        header = (
            f"=== NODE: {nid} | type={attrs.get('entity_type', 'unknown')} | "
            f"qname={attrs.get('qualified_name', attrs.get('name', nid))} | "
            f"file={attrs.get('file_path', '')}:{attrs.get('lineno', 0)} ==="
        )
        code = str(attrs.get("code", "")).strip()
        blocks.append(f"{header}\n{code}")
    return "\n\n".join(blocks)


def _format_node_payload(node_id: str, attrs: dict[str, Any]) -> str:
    code = str(attrs.get("code", "")).strip()
    if not code:
        return ""
    return (
        f"node_id: {node_id}\n"
        f"entity_type: {attrs.get('entity_type', 'unknown')}\n"
        f"qualified_name: {attrs.get('qualified_name', attrs.get('name', node_id))}\n"
        f"file_path: {attrs.get('file_path', '')}\n\n"
        f"{code}"
    )


def index_repository(
    repo_path: Path,
    provider: EmbeddingProvider,
    db_path: Path | None = None,
    parser: BaseCodeParser | None = None,
    force: bool = False,
    batch_size: int = 16,
) -> IndexStats:
    """Parse repository, build scope-aware graph, and incrementally compute embeddings."""
    t0 = time.perf_counter()
    resolved_repo = Path(repo_path).resolve()
    resolved_db = resolve_db_path(resolved_repo, db_path)
    active_parser = parser or MultiLanguageParser()

    parsed_files = active_parser.parse_directory(resolved_repo)
    file_hashes = {pf.file_path: pf.sha256 for pf in parsed_files}

    store = SQLiteIndexStore(resolved_db)
    prev_hashes = store.get_file_hashes()
    files_reindexed = sum(
        1 for fp, sha in file_hashes.items() if force or prev_hashes.get(fp) != sha
    )

    graph = build_graph(parsed_files)
    audit_log = resolved_db.parent / "audit.jsonl"
    for _nid, attrs in graph.nodes(data=True):
        fp = str(attrs.get("file_path") or "")
        for field in ("source_code", "docstring", "signature"):
            val = attrs.get(field)
            if isinstance(val, str) and val:
                clean, _ = redact_secrets(val, file_path=fp, audit_log_path=audit_log)
                attrs[field] = clean
    store.save_graph(graph, file_hashes)

    cached_hashes = {} if force else store.get_cached_hashes(provider.model_key)
    to_embed: list[tuple[str, str, str]] = []
    cached_hits = 0

    for nid, attrs in graph.nodes(data=True):
        node_str = str(nid)
        payload = _format_node_payload(node_str, dict(attrs))
        if not payload:
            continue
        code_hash = str(attrs.get("code_hash", ""))
        if not force and cached_hashes.get(node_str) == code_hash:
            cached_hits += 1
            continue
        to_embed.append((node_str, code_hash, payload))

    newly_embedded = 0
    errors: list[str] = []
    step = max(1, batch_size)
    for start in range(0, len(to_embed), step):
        chunk = to_embed[start : start + step]
        texts = [item[2] for item in chunk]
        try:
            vectors = provider.embed(texts)
            upsert_items = [
                (chunk[i][0], chunk[i][1], vectors[i])
                for i in range(min(len(chunk), len(vectors)))
            ]
            store.upsert_embeddings(provider.model_key, upsert_items)
            newly_embedded += len(upsert_items)
        except Exception as exc:
            msg = f"Embedding batch {start}..{start + len(chunk)} failed: {exc}"
            logger.error(msg)
            errors.append(msg)

    elapsed = round(time.perf_counter() - t0, 3)
    return IndexStats(
        repo_path=str(resolved_repo),
        db_path=str(resolved_db),
        files_scanned=len(parsed_files),
        files_reindexed=files_reindexed,
        total_nodes=graph.number_of_nodes(),
        total_edges=graph.number_of_edges(),
        newly_embedded=newly_embedded,
        cached_embeddings=cached_hits,
        model_key=provider.model_key,
        elapsed_sec=elapsed,
        errors=errors,
    )


def query_repository(
    query: str,
    db_path: Path,
    provider: EmbeddingProvider,
    llm: LLMProvider | None = None,
    top_k_seeds: int = 3,
    hops: int = 1,
    max_nodes: int = 8,
    alpha_semantic: float = 0.7,
    seed_bonus: float = 0.15,
) -> QueryResult:
    """Run vectorized semantic + topological k-hop PageRank retrieval on an indexed repo."""
    t0 = time.perf_counter()
    store = SQLiteIndexStore(db_path)
    graph = store.load_graph()
    node_ids, matrix = store.load_embedding_matrix(provider.model_key)

    if graph.number_of_nodes() == 0 or len(node_ids) == 0 or matrix.size == 0:
        return QueryResult(
            query=query,
            model_key=provider.model_key,
            seed_nodes=[],
            candidate_count=0,
            selected_nodes=[],
            compressed_context="",
            context_chars=0,
            context_tokens=0,
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )

    q_vec = np.asarray(provider.embed([query])[0], dtype=np.float32).reshape(-1)
    if q_vec.size != matrix.shape[1]:
        raise ValueError(
            f"Query vector dim ({q_vec.size}) does not match index dim ({matrix.shape[1]}) "
            f"for model '{provider.model_key}'."
        )

    # Vectorized cosine similarity: M @ q / (||M|| * ||q||)
    q_norm = float(np.linalg.norm(q_vec))
    row_norms = np.linalg.norm(matrix, axis=1)
    denom = row_norms * q_norm
    sims = np.zeros(len(node_ids), dtype=np.float32)
    valid = denom > 0.0
    if np.any(valid):
        sims[valid] = (matrix[valid] @ q_vec) / denom[valid]

    sim_map = {node_ids[i]: float(sims[i]) for i in range(len(node_ids))}
    order = np.argsort(-sims)
    k_seeds = min(max(1, top_k_seeds), len(node_ids))

    # Hybrid Retrieval: Fuse Vector cosine ranks + SQLite FTS5 BM25 ranks via Reciprocal Rank Fusion (RRF)
    fts_hits = store.search_fts(query, limit=max(24, k_seeds * 6))
    fts_map = {nid: score for nid, score in fts_hits}

    rrf_k = 60.0
    rrf_scores: dict[str, float] = {}
    for rank_idx, idx in enumerate(order[: max(40, k_seeds * 8)]):
        nid = node_ids[int(idx)]
        rrf_scores[nid] = rrf_scores.get(nid, 0.0) + 1.0 / (rrf_k + rank_idx + 1)
    for rank_idx, (nid, _score) in enumerate(fts_hits):
        if graph.has_node(nid):
            rrf_scores[nid] = rrf_scores.get(nid, 0.0) + 1.15 / (rrf_k + rank_idx + 1)

    if rrf_scores:
        fused_order = sorted(rrf_scores.items(), key=lambda x: (-x[1], -sim_map.get(x[0], 0.0)))
        seed_nodes = [
            (nid, round(max(sim_map.get(nid, 0.0), fts_map.get(nid, 0.0)), 4))
            for nid, _ in fused_order[:k_seeds]
        ]
    else:
        seed_nodes = [(node_ids[int(i)], float(sims[int(i)])) for i in order[:k_seeds]]
    seed_ids = [nid for nid, _ in seed_nodes]

    candidate_ids = collect_graph_neighborhood(graph, seed_ids, hops=hops)
    if not candidate_ids:
        candidate_ids = set(seed_ids)

    max_pr = max((float(graph.nodes[n].get("pagerank", 0.0)) for n in candidate_ids), default=1.0) or 1.0

    ranked: list[tuple[str, float]] = []
    for nid in candidate_ids:
        vec_sem = max(0.0, sim_map.get(nid, 0.0))
        fts_sem = fts_map.get(nid, 0.0)
        sem = max(vec_sem, 0.65 * vec_sem + 0.35 * fts_sem) if fts_sem > 0 else vec_sem
        topo = float(graph.nodes[nid].get("pagerank", 0.0)) / max_pr
        bonus = seed_bonus if nid in seed_ids else 0.0
        score = alpha_semantic * sem + (1.0 - alpha_semantic) * topo + bonus
        ranked.append((nid, score))

    ranked.sort(key=lambda item: item[1], reverse=True)
    selected_nodes = [nid for nid, _ in ranked[: max(1, max_nodes)]]
    compressed_context = build_compressed_context(graph, selected_nodes)

    errors: list[str] = []
    context_tokens: int | None = max(1, len(compressed_context) // 4) if compressed_context else 0
    llm_answer: str | None = None
    llm_model: str | None = None

    if llm is not None:
        llm_model = llm.model_key
        try:
            context_tokens = llm.count_tokens(compressed_context)
        except Exception as exc:
            errors.append(f"count_tokens failed: {exc}")

        prompt = (
            "Answer strictly based on the provided Python code graph context. "
            "Do not invent classes, methods, or parameters not present in the context.\n\n"
            f"Question: {query}\n\n"
            f"Code context:\n{compressed_context}"
        )
        try:
            llm_answer = llm.generate(prompt)
        except Exception as exc:
            errors.append(f"generate failed: {exc}")

    return QueryResult(
        query=query,
        model_key=provider.model_key,
        seed_nodes=seed_nodes,
        candidate_count=len(candidate_ids),
        selected_nodes=selected_nodes,
        compressed_context=compressed_context,
        context_chars=len(compressed_context),
        context_tokens=context_tokens,
        llm_model=llm_model,
        llm_answer=llm_answer,
        elapsed_sec=round(time.perf_counter() - t0, 3),
        errors=errors,
    )


def inspect_repository(
    db_path: Path,
    top_pagerank: int = 10,
    symbol: str | None = None,
    export_graphml_path: Path | None = None,
) -> dict[str, Any]:
    """Inspect graph statistics, top PageRank hubs, a specific symbol's neighbors, or export GraphML."""
    store = SQLiteIndexStore(db_path)
    graph = store.load_graph()
    summary = summarize_graph(graph)

    ranked_pr = sorted(
        ((nid, float(attrs.get("pagerank", 0.0)), str(attrs.get("entity_type", "")))
         for nid, attrs in graph.nodes(data=True)),
        key=lambda x: x[1],
        reverse=True,
    )
    top_nodes = [
        {"node_id": nid, "entity_type": etype, "pagerank": round(score, 6)}
        for nid, score, etype in ranked_pr[: max(1, top_pagerank)]
    ]

    symbol_info: list[dict[str, Any]] = []
    if symbol:
        needle = symbol.lower()
        for nid, attrs in graph.nodes(data=True):
            qname = str(attrs.get("qualified_name", ""))
            if needle in nid.lower() or needle == qname.lower():
                symbol_info.append(
                    {
                        "node_id": nid,
                        "entity_type": attrs.get("entity_type"),
                        "pagerank": round(float(attrs.get("pagerank", 0.0)), 6),
                        "callers": list(graph.predecessors(nid)),
                        "callees": list(graph.successors(nid)),
                    }
                )

    if export_graphml_path is not None:
        export_graphml(graph, export_graphml_path)

    return {
        "db_path": str(db_path),
        "meta": store.get_meta(),
        "summary": summary,
        "top_pagerank": top_nodes,
        "symbol_matches": symbol_info,
        "exported_graphml": str(export_graphml_path) if export_graphml_path else None,
    }


def _bfs_directed(graph: nx.DiGraph, start: str, depth: int, reverse: bool = False) -> list[str]:
    visited: set[str] = {start}
    frontier: set[str] = {start}
    ordered: list[str] = []
    for _ in range(max(0, depth)):
        nxt: set[str] = set()
        for node in frontier:
            neighbors = graph.predecessors(node) if reverse else graph.successors(node)
            for nb in neighbors:
                if nb not in visited:
                    visited.add(nb)
                    nxt.add(nb)
                    ordered.append(nb)
        frontier = nxt
        if not frontier:
            break
    return ordered


def get_impact(db_path: Path, symbol: str, depth: int = 2) -> dict[str, Any]:
    """Analyze upstream callers (blast radius) and downstream dependencies for a symbol."""
    store = SQLiteIndexStore(db_path)
    graph = store.load_graph()
    needle = symbol.strip().lower()

    exact_hits: list[str] = []
    partial_hits: list[str] = []
    for nid, attrs in graph.nodes(data=True):
        qname = str(attrs.get("qualified_name", "")).lower()
        name = str(attrs.get("name", "")).lower()
        if needle in (nid.lower(), qname, name):
            exact_hits.append(nid)
        elif needle and needle in nid.lower():
            partial_hits.append(nid)

    matched_ids = exact_hits or partial_hits[:5]
    matches: list[dict[str, Any]] = []
    for nid in matched_ids:
        attrs = graph.nodes[nid]
        upstream = _bfs_directed(graph, nid, depth=depth, reverse=True)
        downstream = _bfs_directed(graph, nid, depth=depth, reverse=False)
        matches.append(
            {
                "node_id": nid,
                "entity_type": attrs.get("entity_type"),
                "file_path": attrs.get("file_path"),
                "lineno": attrs.get("lineno"),
                "pagerank": round(float(attrs.get("pagerank", 0.0)), 6),
                "upstream_callers": upstream,
                "downstream_callees": downstream,
            }
        )

    return {"symbol": symbol, "depth": depth, "matches": matches}


def get_node_details(db_path: Path, node_id: str) -> dict[str, Any] | None:
    """Return full code, metadata, and direct neighbors for an exact node_id."""
    store = SQLiteIndexStore(db_path)
    graph = store.load_graph()
    if not graph.has_node(node_id):
        return None
    attrs = graph.nodes[node_id]
    return {
        "node_id": node_id,
        "name": attrs.get("name"),
        "qualified_name": attrs.get("qualified_name"),
        "entity_type": attrs.get("entity_type"),
        "file_path": attrs.get("file_path"),
        "lineno": attrs.get("lineno"),
        "end_lineno": attrs.get("end_lineno"),
        "pagerank": round(float(attrs.get("pagerank", 0.0)), 6),
        "code": attrs.get("code", ""),
        "callers": list(graph.predecessors(node_id)),
        "callees": list(graph.successors(node_id)),
    }
