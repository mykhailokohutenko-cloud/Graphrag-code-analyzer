from __future__ import annotations

import contextlib
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

import networkx as nx

from graphrag_analyzer.providers.base import EmbeddingProvider, LLMProvider
from graphrag_analyzer.retrieval.engine import query_repository
from graphrag_analyzer.retrieval.flow import _translate_node_to_step
from graphrag_analyzer.retrieval.humanizer import (
    _classify_subsystem,
    _sanitize_mermaid_label,
    humanize_node,
)
from graphrag_analyzer.storage.sqlite_store import SQLiteIndexStore

VALID_DIAGRAM_TYPES = ("flowchart", "sequence", "architecture")
VALID_DIRECTIONS = ("TD", "BT", "LR", "RL")
_BRANCH_CODE_RE = re.compile(r"\b(if|elif|else|switch|case|match|try|catch|except)\b")


def _sanitize_seq_text(text: str, max_len: int = 44) -> str:
    """Clean text for Mermaid sequenceDiagram messages and participant aliases."""
    cleaned = re.sub(r"[\r\n\t:;\"'`#<>]+", " ", str(text or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned or "step"


def _compute_diagram_hash(
    graph: nx.DiGraph,
    diagram_type: str,
    query: str,
    lang: str,
    mode: str,
    max_nodes: int,
    direction: str = "TD",
) -> str:
    """Compute a stable cache key hash from graph content and request parameters."""
    h = hashlib.sha256()
    h.update(f"{diagram_type}|{direction}|{query.strip().lower()}|{lang}|{mode}|{max_nodes}".encode())
    node_sigs = sorted(
        f"{nid}:{attrs.get('code_hash', '')}:{attrs.get('pagerank', 0.0):.4f}"
        for nid, attrs in graph.nodes(data=True)
    )
    for sig in node_sigs[:500]:
        h.update(sig.encode("utf-8", errors="ignore"))
    return h.hexdigest()[:24]


def _pick_seed_nodes(
    graph: nx.DiGraph,
    db_path: Path,
    query: str,
    provider: EmbeddingProvider | None,
    max_seeds: int = 3,
) -> list[str]:
    """Select starting nodes for flowchart/sequence via retrieval or graph entry points."""
    q = query.strip()
    if q and provider is not None:
        try:
            res = query_repository(
                query=q,
                db_path=db_path,
                provider=provider,
                hops=1,
                max_nodes=max(4, max_seeds * 2),
            )
            if res.seed_nodes:
                return [str(nid) for nid, _ in res.seed_nodes[:max_seeds] if str(nid) in graph]
        except Exception:
            pass

    if q:
        q_tokens = [tok for tok in re.split(r"[\s_/.,:;-]+", q.lower()) if len(tok) >= 2]
        scored: list[tuple[str, float]] = []
        for nid, attrs in graph.nodes(data=True):
            hay = " ".join(
                str(attrs.get(k, "")).lower()
                for k in ("name", "qualified_name", "file_path", "code")
            )
            hits = sum(1 for tok in q_tokens if tok in hay)
            if hits > 0:
                score = hits * 10.0 + float(attrs.get("pagerank", 0.0)) * 50.0
                scored.append((str(nid), score))
        if scored:
            scored.sort(key=lambda x: (-x[1], x[0]))
            return [nid for nid, _ in scored[:max_seeds]]

    # Fallback: pick top entry-point nodes (non-test, high out-degree, low in-degree)
    candidates: list[tuple[str, float]] = []
    for nid, attrs in graph.nodes(data=True):
        fp = str(attrs.get("file_path", "")).replace("\\", "/").lower()
        if fp.startswith("tests/") or "/tests/" in fp:
            continue
        out_d = int(graph.out_degree(nid))
        in_d = int(graph.in_degree(nid))
        score = out_d * 2.5 + float(attrs.get("pagerank", 0.0)) * 100.0 - in_d * 0.8
        candidates.append((str(nid), score))
    if not candidates:
        candidates = [
            (str(nid), float(attrs.get("pagerank", 0.0)))
            for nid, attrs in graph.nodes(data=True)
        ]
    candidates.sort(key=lambda x: (-x[1], x[0]))
    return [nid for nid, _ in candidates[:max_seeds]]


def _collect_execution_subgraph(
    graph: nx.DiGraph,
    seeds: list[str],
    max_nodes: int,
) -> list[str]:
    """Traverse call/inheritance edges BFS-style from seed nodes."""
    ordered: list[str] = []
    visited: set[str] = set()
    frontier: list[str] = []

    for s in seeds:
        if s in graph and s not in visited:
            visited.add(s)
            ordered.append(s)
            frontier.append(s)

    while frontier and len(ordered) < max_nodes:
        next_frontier: list[str] = []
        for cur in frontier:
            nbrs = [
                str(v)
                for v in graph.successors(cur)
                if str(v) not in visited
                and graph[cur][v].get("edge_type", "calls") in ("calls", "inherits")
            ]
            if not nbrs:
                nbrs = [str(v) for v in graph.successors(cur) if str(v) not in visited]
            nbrs.sort(key=lambda v: -float(graph.nodes[v].get("pagerank", 0.0)))
            branch_limit = 8 if max_nodes >= 35 else 4
            for v in nbrs[:branch_limit]:
                visited.add(v)
                ordered.append(v)
                next_frontier.append(v)
                if len(ordered) >= max_nodes:
                    break
            if len(ordered) >= max_nodes:
                break
        frontier = next_frontier

    # If traversal was too sparse, pad with top PageRank nodes connected or overall
    if len(ordered) < min(4, graph.number_of_nodes()):
        rest = [
            (str(nid), float(attrs.get("pagerank", 0.0)))
            for nid, attrs in graph.nodes(data=True)
            if str(nid) not in visited
        ]
        rest.sort(key=lambda x: (-x[1], x[0]))
        for nid, _ in rest[: max_nodes - len(ordered)]:
            ordered.append(nid)

    return ordered[:max_nodes]


def _node_label_and_kind(
    attrs: dict[str, Any],
    nid: str,
    lang: str,
    mode: str,
    out_deg: int,
) -> tuple[str, str]:
    """Derive display label and semantic kind for a diagram node."""
    etype = str(attrs.get("entity_type", "function"))
    code = str(attrs.get("code", ""))
    has_branch = out_deg >= 2 or bool(_BRANCH_CODE_RE.search(code[:600]))

    if mode == "code":
        raw_lbl = str(attrs.get("qualified_name", "") or attrs.get("name", nid))
        kind = "class" if etype == "class" else ("branch" if has_branch else "logic")
        return _sanitize_mermaid_label(raw_lbl), kind

    kind, step_title, _ = _translate_node_to_step(attrs, lang)
    human_lbl, _ = humanize_node(attrs, lang)
    lbl = human_lbl or step_title
    if etype == "class":
        kind = "class"
    elif has_branch and kind == "logic":
        kind = "branch"
    return _sanitize_mermaid_label(lbl), kind


def _build_ir(
    graph: nx.DiGraph,
    db_path: Path,
    repo_name: str,
    diagram_type: str,
    query: str,
    lang: str,
    mode: str,
    max_nodes: int,
    provider: EmbeddingProvider | None,
    direction: str = "TD",
) -> dict[str, Any]:
    """Build deterministic intermediate representation (IR) for any diagram type."""
    if graph.number_of_nodes() == 0:
        empty_lbl = {
            "ru": "Нет проиндексированных узлов",
            "uk": "Немає проіндексованих вузлів",
            "en": "No indexed nodes",
        }[lang]
        return {
            "type": diagram_type,
            "direction": direction,
            "repo_name": repo_name,
            "lang": lang,
            "mode": mode,
            "nodes": [{"id": "N0", "node_id": "", "label": empty_lbl, "kind": "entry", "group": repo_name}],
            "edges": [],
            "groups": [{"id": "SG0", "label": repo_name, "node_ids": ["N0"]}],
            "node_map": {},
        }

    if diagram_type == "architecture":
        node_list = [(str(nid), dict(attrs)) for nid, attrs in graph.nodes(data=True)]
        node_list.sort(key=lambda x: (-float(x[1].get("pagerank", 0.0)), x[0]))
        selected_ids_ordered = [nid for nid, _ in node_list[:max_nodes]]
    else:
        seeds = _pick_seed_nodes(graph, db_path, query, provider)
        selected_ids_ordered = _collect_execution_subgraph(graph, seeds, max_nodes)

    selected_set = set(selected_ids_ordered)
    id_map: dict[str, str] = {}
    ir_nodes: list[dict[str, Any]] = []
    groups_map: dict[str, list[str]] = {}
    node_map: dict[str, str] = {}

    for idx, nid in enumerate(selected_ids_ordered):
        attrs = dict(graph.nodes[nid])
        mid = f"N{idx}"
        id_map[nid] = mid
        node_map[mid] = nid
        fp = str(attrs.get("file_path", ""))
        sub_title, _ = _classify_subsystem(fp, lang)
        group_name = (
            Path(fp).stem if mode == "code" and fp else sub_title
        )
        out_deg = sum(1 for v in graph.successors(nid) if str(v) in selected_set and str(v) != nid)
        lbl, kind = _node_label_and_kind(attrs, nid, lang, mode, out_deg)
        if idx == 0 and diagram_type != "architecture" and kind not in ("class", "branch"):
            kind = "entry"
        ir_nodes.append(
            {
                "id": mid,
                "node_id": nid,
                "label": lbl,
                "kind": kind,
                "group": _sanitize_mermaid_label(group_name, max_len=36),
                "file_path": fp,
                "lineno": int(attrs.get("lineno", 0) or 0),
            }
        )
        groups_map.setdefault(_sanitize_mermaid_label(group_name, max_len=36), []).append(mid)

    ir_edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str]] = set()
    for u, v, attrs in graph.edges(data=True):
        su, sv = str(u), str(v)
        if su not in selected_set or sv not in selected_set or su == sv:
            continue
        etype = str(attrs.get("edge_type", "calls"))
        if etype == "contains" and diagram_type == "architecture":
            continue
        key = (id_map[su], id_map[sv], etype)
        if key in seen_edges:
            continue
        seen_edges.add(key)
        ir_edges.append(
            {
                "source": id_map[su],
                "target": id_map[sv],
                "label": etype if mode == "code" else "",
                "style": "dashed" if etype == "inherits" else "solid",
            }
        )
        if len(ir_edges) >= 60:
            break

    # For flowchart, prune redundant transitive shortcut edges to minimize crossings
    if diagram_type == "flowchart" and len(ir_edges) > len(ir_nodes):
        sub_g = nx.DiGraph()
        for e in ir_edges:
            sub_g.add_edge(e["source"], e["target"])
        pruned_edges: list[dict[str, Any]] = []
        for e in ir_edges:
            u, v = e["source"], e["target"]
            sub_g.remove_edge(u, v)
            if nx.has_path(sub_g, u, v):
                continue
            sub_g.add_edge(u, v)
            pruned_edges.append(e)
        ir_edges = pruned_edges

    # Ensure flowchart/sequence shows progression even if edges are sparse
    if diagram_type in ("flowchart", "sequence") and not ir_edges and len(ir_nodes) > 1:
        for i in range(len(ir_nodes) - 1):
            ir_edges.append(
                {
                    "source": ir_nodes[i]["id"],
                    "target": ir_nodes[i + 1]["id"],
                    "label": "",
                    "style": "solid",
                }
            )

    ir_groups = [
        {"id": f"SG{i}", "label": g_label, "node_ids": nids}
        for i, (g_label, nids) in enumerate(groups_map.items())
    ]
    return {
        "type": diagram_type,
        "direction": direction,
        "repo_name": repo_name,
        "lang": lang,
        "mode": mode,
        "nodes": ir_nodes,
        "edges": ir_edges,
        "groups": ir_groups,
        "node_map": node_map,
    }


def _render_mermaid_from_ir(ir: dict[str, Any]) -> str:
    """Render guaranteed-valid Mermaid syntax from the structured IR."""
    dtype = ir["type"]
    repo_name = ir["repo_name"]
    nodes: list[dict[str, Any]] = ir["nodes"]
    edges: list[dict[str, Any]] = ir["edges"]
    groups: list[dict[str, Any]] = ir["groups"]
    node_by_id = {n["id"]: n for n in nodes}

    if dtype == "sequence":
        lines = [f"%% GraphRAG Sequence Diagram: {repo_name}", "sequenceDiagram"]
        actor_map: dict[str, str] = {}
        for g_idx, grp in enumerate(groups):
            aid = f"A{g_idx}"
            actor_map[grp["label"]] = aid
            lines.append(f"  participant {aid} as {_sanitize_seq_text(grp['label'], 32)}")

        if len(actor_map) == 1 and nodes:
            only_aid = next(iter(actor_map.values()))
            lines.append(f"  participant Client as {_sanitize_seq_text('Caller', 24)}")
            first_lbl = _sanitize_seq_text(nodes[0]["label"], 40)
            lines.append(f"  Client->>{only_aid}: {first_lbl}")

        for edge in edges:
            src_node = node_by_id.get(edge["source"])
            dst_node = node_by_id.get(edge["target"])
            if not src_node or not dst_node:
                continue
            src_a = actor_map.get(src_node["group"], "A0")
            dst_a = actor_map.get(dst_node["group"], "A0")
            arrow = "-->>" if edge.get("style") == "dashed" else "->>"
            msg = _sanitize_seq_text(edge.get("label") or dst_node["label"], 42)
            lines.append(f"  {src_a}{arrow}{dst_a}: {msg}")

        if not edges and len(nodes) == 1:
            aid = actor_map.get(nodes[0]["group"], "A0")
            lines.append(f"  Note over {aid}: {_sanitize_seq_text(nodes[0]['label'], 44)}")
        return "\n".join(lines)

    # flowchart or architecture -> flowchart <direction>
    direction = ir.get("direction", "TD")
    if direction not in VALID_DIRECTIONS:
        direction = "TD"
    lines = [f"%% GraphRAG {dtype.capitalize()} Diagram: {repo_name}", f"flowchart {direction}"]
    if dtype == "architecture":
        for grp in groups:
            safe_sub = _sanitize_mermaid_label(grp["label"], max_len=48)
            lines.append(f'  subgraph {grp["id"]}["{safe_sub}"]')
            for nid in grp["node_ids"]:
                n = node_by_id[nid]
                lbl = _sanitize_mermaid_label(n["label"])
                lines.append(f'    {nid}[["{lbl}"]] ' if n["kind"] == "class" else f'    {nid}["{lbl}"]')
            lines.append("  end")
    else:
        for n in nodes:
            nid = n["id"]
            lbl = _sanitize_mermaid_label(n["label"])
            kind = n["kind"]
            if kind in ("entry", "output"):
                lines.append(f'  {nid}(["{lbl}"])')
            elif kind in ("branch", "security"):
                lines.append(f'  {nid}{{"{lbl}"}}')
            elif kind == "input":
                lines.append(f'  {nid}[/"{lbl}"/]')
            elif kind == "storage":
                lines.append(f'  {nid}[("{lbl}")]')
            elif kind == "class":
                lines.append(f'  {nid}[["{lbl}"]]')
            else:
                lines.append(f'  {nid}["{lbl}"]')

    for edge in edges:
        src = edge["source"]
        dst = edge["target"]
        lbl = _sanitize_mermaid_label(edge.get("label", ""), max_len=24) if edge.get("label") else ""
        if edge.get("style") == "dashed":
            arrow = f'-. "{lbl}" .->' if lbl else "-.->"
        else:
            arrow = f'-- "{lbl}" -->' if lbl else "-->"
        lines.append(f"  {src} {arrow} {dst}")

    return "\n".join(lines)


def _enhance_ir_with_llm(ir: dict[str, Any], llm: LLMProvider, lang: str) -> bool:
    """Optionally humanize IR node labels via LLM without altering graph structure."""
    nodes = ir.get("nodes", [])
    if not nodes:
        return False
    lang_name = {"ru": "русском", "uk": "украинском", "en": "English"}[lang]
    compact_nodes = [{"id": n["id"], "label": n["label"], "kind": n["kind"]} for n in nodes[:30]]
    prompt = (
        f"Переименуй шаги схемы на {lang_name} языке так, чтобы логика работы была максимально понятна человеку "
        "без технических имён файлов и функций.\n"
        "Верни ТОЛЬКО валидный JSON вида: {\"labels\": {\"N0\": \"Короткое название (до 5 слов)\", ...}}.\n"
        f"Узлы: {json.dumps(compact_nodes, ensure_ascii=False)}"
    )
    try:
        raw = llm.generate(prompt)
        m = re.search(r"\{[\s\S]*\}", raw)
        if not m:
            return False
        parsed = json.loads(m.group(0))
        labels = parsed.get("labels")
        if not isinstance(labels, dict):
            return False
        updated = False
        for n in nodes:
            new_lbl = labels.get(n["id"])
            if isinstance(new_lbl, str) and new_lbl.strip():
                n["label"] = _sanitize_mermaid_label(new_lbl.strip(), max_len=44)
                updated = True
        return updated
    except Exception:
        return False


def build_diagram(
    db_path: Path,
    repo_name: str,
    diagram_type: str = "flowchart",
    query: str = "",
    lang: str = "ru",
    mode: str = "human",
    max_nodes: int = 18,
    provider: EmbeddingProvider | None = None,
    llm: LLMProvider | None = None,
    use_cache: bool = True,
    direction: str = "TD",
) -> dict[str, Any]:
    """Build a flowchart, sequence, or architecture diagram with optional LLM labels and SQLite cache."""
    t0 = time.perf_counter()
    use_type = diagram_type if diagram_type in VALID_DIAGRAM_TYPES else "flowchart"
    use_dir = direction.upper() if str(direction).upper() in VALID_DIRECTIONS else "TD"
    use_lang = lang if lang in ("ru", "uk", "en") else "ru"
    use_mode = "code" if mode == "code" else "human"
    clamped_max = max(4, min(int(max_nodes), 120))

    store = SQLiteIndexStore(db_path)
    graph = store.load_graph()
    graph_hash = _compute_diagram_hash(graph, use_type, query, use_lang, use_mode, clamped_max, use_dir)
    cache_key = f"diagram:{use_type}:{use_dir}:{use_lang}:{use_mode}:{clamped_max}:{llm is not None}"

    if use_cache:
        cached_raw = store.get_audit_cache(cache_key, graph_hash)
        if cached_raw:
            try:
                payload = json.loads(cached_raw)
                payload["cached"] = True
                payload["elapsed_sec"] = round(time.perf_counter() - t0, 3)
                return payload
            except Exception:
                pass

    ir = _build_ir(
        graph=graph,
        db_path=db_path,
        repo_name=repo_name,
        diagram_type=use_type,
        query=query,
        lang=use_lang,
        mode=use_mode,
        max_nodes=clamped_max,
        provider=provider,
        direction=use_dir,
    )

    llm_enhanced = False
    if llm is not None and use_mode == "human":
        llm_enhanced = _enhance_ir_with_llm(ir, llm, use_lang)

    mermaid_code = _render_mermaid_from_ir(ir)
    payload = {
        "type": use_type,
        "direction": use_dir,
        "repo_name": repo_name,
        "lang": use_lang,
        "mode": use_mode,
        "query": query,
        "node_count": len(ir["nodes"]),
        "edge_count": len(ir["edges"]),
        "nodes": ir["nodes"],
        "edges": ir["edges"],
        "groups": ir["groups"],
        "node_map": ir["node_map"],
        "mermaid": mermaid_code,
        "llm_enhanced": llm_enhanced,
        "cached": False,
        "elapsed_sec": round(time.perf_counter() - t0, 3),
    }

    if use_cache:
        with contextlib.suppress(Exception):
            store.set_audit_cache(cache_key, graph_hash, json.dumps(payload, ensure_ascii=False))

    return payload
