from __future__ import annotations

import re
from collections import Counter, deque
from pathlib import Path
from typing import Any

import networkx as nx

from graphrag_analyzer.models import CodeEntity, ParsedFile


def _file_stem_matches_import(file_path: str, import_target: str) -> bool:
    """Check whether a relative file path (e.g. 'pkg/a.py') matches an import target ('pkg.a.helper' or 'a')."""
    normalized = file_path.replace("\\", "/")
    if normalized.endswith(".py"):
        normalized = normalized[:-3]
    mod_path = normalized.replace("/", ".")
    if mod_path.endswith(".__init__"):
        mod_path = mod_path[: -len(".__init__")]

    cleaned = import_target.lstrip(".")
    if not cleaned:
        return False
    parts = cleaned.split(".")
    # Match full module path or suffix (handles src/ layouts like src.requests.models)
    for i in range(len(parts)):
        candidate_mod = ".".join(parts[: len(parts) - i])
        if candidate_mod and (mod_path == candidate_mod or mod_path.endswith(f".{candidate_mod}")):
            return True
    return False


def _resolve_class_method(
    start_class_id: str,
    method_name: str,
    graph: nx.DiGraph,
    class_methods: dict[str, dict[str, str]],
    skip_self_class: bool = False,
) -> str | None:
    """BFS through class and its inherited base classes to find a method definition."""
    visited: set[str] = set()
    queue: deque[str] = deque([start_class_id])

    while queue:
        cls_id = queue.popleft()
        if cls_id in visited:
            continue
        visited.add(cls_id)

        if not (skip_self_class and cls_id == start_class_id):
            hit = class_methods.get(cls_id, {}).get(method_name)
            if hit:
                return hit

        for succ in graph.successors(cls_id):
            if graph.edges[cls_id, succ].get("edge_type") == "inherits":
                queue.append(succ)
    return None


def build_graph(parsed_files: list[ParsedFile]) -> nx.DiGraph:
    """Build a directed scope-aware code graph with PageRank scores."""
    graph = nx.DiGraph()

    entities: list[CodeEntity] = []
    file_imports: dict[str, dict[str, str]] = {}
    for pf in parsed_files:
        file_imports[pf.file_path] = pf.imports
        entities.extend(pf.entities)

    by_id: dict[str, CodeEntity] = {}
    by_file_qname: dict[tuple[str, str], str] = {}
    by_file_name: dict[tuple[str, str], list[str]] = {}
    by_qname: dict[str, list[str]] = {}
    by_name: dict[str, list[str]] = {}
    class_methods: dict[str, dict[str, str]] = {}

    for ent in entities:
        by_id[ent.id] = ent
        by_file_qname[(ent.file_path, ent.qualified_name)] = ent.id
        by_file_name.setdefault((ent.file_path, ent.name), []).append(ent.id)
        by_qname.setdefault(ent.qualified_name, []).append(ent.id)
        by_name.setdefault(ent.name, []).append(ent.id)

        graph.add_node(
            ent.id,
            name=ent.name,
            qualified_name=ent.qualified_name,
            entity_type=ent.entity_type,
            file_path=ent.file_path,
            parent_class=ent.parent_class or "",
            lineno=ent.lineno,
            end_lineno=ent.end_lineno,
            code=ent.code,
            code_hash=ent.code_hash,
            pagerank=0.0,
        )

    # 1. contains_method / nested class ownership edges
    for ent in entities:
        if not ent.parent_class:
            continue
        parent_id = by_file_qname.get((ent.file_path, ent.parent_class))
        if parent_id and parent_id != ent.id:
            graph.add_edge(parent_id, ent.id, edge_type="contains_method", confidence="exact")
            if ent.entity_type == "method":
                class_methods.setdefault(parent_id, {})[ent.name] = ent.id

    # 2. inherits edges (child_class -> base_class)
    for ent in entities:
        if ent.entity_type != "class":
            continue
        imports = file_imports.get(ent.file_path, {})
        for base_ref in ent.bases:
            short_base = base_ref.split(".")[-1]
            # Prefer same-file class first
            same_file_id = by_file_qname.get((ent.file_path, base_ref))
            if same_file_id and same_file_id != ent.id:
                graph.add_edge(ent.id, same_file_id, edge_type="inherits", confidence="exact")
                continue

            # Next check imported symbol
            imp_target = imports.get(base_ref.split(".")[0])
            resolved = False
            if imp_target:
                for cand_id in by_name.get(short_base, []):
                    cand = by_id[cand_id]
                    if cand.entity_type == "class" and cand_id != ent.id and _file_stem_matches_import(
                        cand.file_path, imp_target
                    ):
                        graph.add_edge(ent.id, cand_id, edge_type="inherits", confidence="exact")
                        resolved = True
            if resolved:
                continue

            # Fallback: unique class with matching qname or short name
            candidates = [
                cid
                for cid in (by_qname.get(base_ref) or by_name.get(short_base) or [])
                if cid != ent.id and by_id[cid].entity_type == "class"
            ]
            if len(candidates) == 1:
                graph.add_edge(ent.id, candidates[0], edge_type="inherits", confidence="inferred")

    # 3. Scope-aware calls edges (caller -> callee)
    for ent in entities:
        caller_id = ent.id
        imports = file_imports.get(ent.file_path, {})
        owner_class_id = (
            by_file_qname.get((ent.file_path, ent.parent_class)) if ent.parent_class else None
        )

        for call in ent.calls:
            target_name = call.attr_name or call.raw_name
            if not target_name:
                continue

            # Tier 1: self.method() / cls.method() / super().method()
            if call.receiver in ("self", "cls", "super") and owner_class_id:
                callee_id = _resolve_class_method(
                    owner_class_id,
                    target_name,
                    graph,
                    class_methods,
                    skip_self_class=(call.receiver == "super"),
                )
                if callee_id and callee_id != caller_id:
                    graph.add_edge(caller_id, callee_id, edge_type="calls", confidence="exact")
                continue

            # Tier 2: bare call foo() -> same file -> imported -> unique global
            if call.receiver is None:
                same_file_cands = [
                    cid
                    for cid in by_file_name.get((ent.file_path, target_name), [])
                    if cid != caller_id and by_id[cid].entity_type in ("function", "class")
                ]
                if same_file_cands:
                    for cid in same_file_cands:
                        graph.add_edge(caller_id, cid, edge_type="calls", confidence="exact")
                    continue

                imp_target = imports.get(target_name)
                if imp_target:
                    imp_sym = imp_target.split(".")[-1]
                    matched = [
                        cid
                        for cid in by_name.get(imp_sym, [])
                        if cid != caller_id and _file_stem_matches_import(by_id[cid].file_path, imp_target)
                    ]
                    if matched:
                        for cid in matched:
                            graph.add_edge(caller_id, cid, edge_type="calls", confidence="exact")
                        continue

                global_cands = [
                    cid
                    for cid in by_name.get(target_name, [])
                    if cid != caller_id and by_id[cid].entity_type in ("function", "class")
                ]
                if len(global_cands) == 1:
                    graph.add_edge(caller_id, global_cands[0], edge_type="calls", confidence="inferred")
                continue

            # Tier 3: receiver.attr() -> imported module or class -> unique global method
            recv_root = call.receiver.split(".")[0]
            imp_target = imports.get(recv_root)
            if imp_target:
                matched = [
                    cid
                    for cid in by_name.get(target_name, [])
                    if cid != caller_id and _file_stem_matches_import(by_id[cid].file_path, imp_target)
                ]
                if matched:
                    for cid in matched:
                        graph.add_edge(caller_id, cid, edge_type="calls", confidence="exact")
                    continue

            # ClassName.method() in same file or unique class globally
            cls_cands = [
                cid
                for cid in by_name.get(recv_root, [])
                if by_id[cid].entity_type == "class"
            ]
            if len(cls_cands) == 1:
                callee_id = _resolve_class_method(cls_cands[0], target_name, graph, class_methods)
                if callee_id and callee_id != caller_id:
                    graph.add_edge(caller_id, callee_id, edge_type="calls", confidence="exact")
                    continue

            # Fallback only when unambiguous across the repo
            global_cands = [cid for cid in by_name.get(target_name, []) if cid != caller_id]
            if len(global_cands) == 1:
                graph.add_edge(caller_id, global_cands[0], edge_type="calls", confidence="inferred")

    # 3b. Link code functions/methods referencing SQL table names (FROM/INTO/UPDATE/JOIN <table>)
    sql_tables: dict[str, str] = {
        ent.name.lower(): ent.id
        for ent in by_id.values()
        if ent.file_path.lower().endswith(".sql") and ent.entity_type == "class" and len(ent.name) >= 3
    }
    if sql_tables:
        sql_ref_re = re.compile(
            r"\b(?:FROM|INTO|UPDATE|JOIN)\s+[`\"'\[]?([A-Za-z_][A-Za-z0-9_]*)[`\"'\]]?",
            re.IGNORECASE,
        )
        for ent in by_id.values():
            if ent.file_path.lower().endswith(".sql"):
                continue
            for tbl in sql_ref_re.findall(ent.code or ""):
                target_id = sql_tables.get(tbl.lower())
                if target_id and target_id != ent.id:
                    graph.add_edge(ent.id, target_id, edge_type="calls", confidence="exact")

    # 3c. Cross-language HTTP/API route linking (JS/TS/Client fetch -> Python/Backend route handler)
    def _norm_route(raw_path: str) -> str:
        clean = raw_path.split("?", 1)[0].strip().rstrip("/") or "/"
        return re.sub(r"(\{[^}]+\}|:[A-Za-z_][A-Za-z0-9_]*|\$\{[^}]+\})", "*", clean)

    route_def_re = re.compile(
        r"@?(?:app|router|bp|blueprint)\.(?:get|post|put|patch|delete|api_route|route)\(\s*['\"](/[^'\"]+)['\"]",
        re.IGNORECASE,
    )
    route_call_re = re.compile(
        r"(?:fetch|axios\.(?:get|post|put|patch|delete)|httpx\.(?:get|post|put|patch|delete)|requests\.(?:get|post|put|patch|delete))\(\s*[`'\"](/[^`'\"]+)[`'\"]",
        re.IGNORECASE,
    )
    route_handlers: dict[str, list[str]] = {}
    for ent in by_id.values():
        for m in route_def_re.findall(ent.code or ""):
            norm = _norm_route(m)
            route_handlers.setdefault(norm, []).append(ent.id)
    if route_handlers:
        for ent in by_id.values():
            for m in route_call_re.findall(ent.code or ""):
                norm = _norm_route(m)
                for target_id in route_handlers.get(norm, []):
                    if target_id != ent.id:
                        graph.add_edge(ent.id, target_id, edge_type="calls", confidence="exact")

    # 4. Compute PageRank safely
    num_nodes = graph.number_of_nodes()
    if num_nodes > 0:
        try:
            pr = nx.pagerank(graph, alpha=0.85)
        except (nx.NetworkXError, ZeroDivisionError, ValueError):
            uniform = 1.0 / num_nodes
            pr = {n: uniform for n in graph.nodes()}
        for nid, score in pr.items():
            graph.nodes[nid]["pagerank"] = float(score)

    return graph


def export_graphml(graph: nx.DiGraph, output_path: Path) -> None:
    """Export graph to GraphML (scalar attributes only)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    sanitized = nx.DiGraph()
    for node_id, attrs in graph.nodes(data=True):
        clean_attrs = {
            k: (v if isinstance(v, (str, int, float, bool)) else ("" if v is None else str(v)))
            for k, v in attrs.items()
        }
        sanitized.add_node(str(node_id), **clean_attrs)
    for src, dst, attrs in graph.edges(data=True):
        clean_attrs = {
            k: (v if isinstance(v, (str, int, float, bool)) else ("" if v is None else str(v)))
            for k, v in attrs.items()
        }
        sanitized.add_edge(str(src), str(dst), **clean_attrs)
    nx.write_graphml(sanitized, output_path)


def summarize_graph(graph: nx.DiGraph) -> dict[str, Any]:
    """Return node/edge totals and breakdowns by type."""
    node_types = Counter(str(attrs.get("entity_type", "unknown")) for _, attrs in graph.nodes(data=True))
    edge_types = Counter(str(attrs.get("edge_type", "unknown")) for _, _, attrs in graph.edges(data=True))
    conf_types = Counter(str(attrs.get("confidence", "exact")) for _, _, attrs in graph.edges(data=True))
    return {
        "nodes_total": graph.number_of_nodes(),
        "edges_total": graph.number_of_edges(),
        "nodes_by_type": dict(node_types),
        "edges_by_type": dict(edge_types),
        "edges_by_confidence": dict(conf_types),
    }
