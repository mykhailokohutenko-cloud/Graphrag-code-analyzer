from __future__ import annotations

import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

import networkx as nx

from graphrag_analyzer.retrieval.engine import get_impact
from graphrag_analyzer.retrieval.humanizer import humanize_node
from graphrag_analyzer.security_gate import safe_git_cmd
from graphrag_analyzer.storage.sqlite_store import SQLiteIndexStore

_ENTRYPOINT_PREFIXES = ("main", "cli", "cmd_", "api_", "serve_", "test_", "run_", "create_app")
_ROUTE_MARKERS = ("@app.", "@router.", "@bp.", "@celery.", "@click.", "@pytest.")


def _collect_git_file_churn(repo_dir: Path | None, max_commits: int = 200) -> dict[str, int]:
    """Count recent git commit touches per relative file path (fails gracefully if not a git repo)."""
    if repo_dir is None or not Path(repo_dir).exists():
        return {}
    try:
        proc = subprocess.run(
            safe_git_cmd("-C", str(repo_dir), "log", f"-n{max_commits}", "--name-only", "--pretty=format:"),
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if proc.returncode != 0:
        return {}

    counts: Counter[str] = Counter()
    for line in proc.stdout.splitlines():
        clean = line.strip().replace("\\", "/")
        if clean:
            counts[clean] += 1
    return dict(counts)


def _match_churn_for_file(file_path: str, churn_map: dict[str, int]) -> int:
    norm = (file_path or "").replace("\\", "/").lstrip("./")
    if not norm or not churn_map:
        return 0
    if norm in churn_map:
        return churn_map[norm]
    # Repo root might be a subdirectory of git root (e.g. projects/graphrag_code_analyzer/src/...)
    suffix = "/" + norm
    for git_fp, cnt in churn_map.items():
        if git_fp.endswith(suffix) or git_fp == norm:
            return cnt
    return 0


def analyze_architecture_health(
    db_path: Path,
    repo_dir: Path | None = None,
    lang: str = "ru",
) -> dict[str, Any]:
    """Compute circular dependencies, dead-code candidates, Git hotspots, and per-node risk metrics."""
    use_lang = lang if lang in ("ru", "uk", "en") else "ru"
    store = SQLiteIndexStore(db_path)
    graph = store.load_graph()

    total_nodes = graph.number_of_nodes()
    if total_nodes == 0:
        return {
            "health_score": 100,
            "total_nodes": 0,
            "cycles": [],
            "dead_code": [],
            "hotspots": [],
            "node_metrics": {},
        }

    # 1. Dependency-only subgraph (calls + inherits, excluding contains)
    dep_graph = nx.DiGraph()
    for nid in graph.nodes():
        dep_graph.add_node(str(nid))
    for u, v, attrs in graph.edges(data=True):
        etype = str(attrs.get("edge_type", ""))
        if etype in ("calls", "inherits") and str(u) != str(v):
            dep_graph.add_edge(str(u), str(v), edge_type=etype)

    # Bounded cycle detection (max 20 cycles, length <= 6)
    cycles: list[dict[str, Any]] = []
    cycle_node_ids: set[str] = set()
    try:
        for cyc in nx.simple_cycles(dep_graph, length_bound=6):
            if len(cyc) < 2:
                continue
            cycle_node_ids.update(cyc)
            labels = []
            for nid in cyc:
                attrs = dict(graph.nodes[nid])
                ht, _ = humanize_node(attrs, use_lang)
                labels.append(
                    {
                        "node_id": nid,
                        "human_title": ht,
                        "technical_name": str(attrs.get("qualified_name", nid)),
                        "file_path": str(attrs.get("file_path", "")),
                    }
                )
            cycles.append({"length": len(cyc), "nodes": labels})
            if len(cycles) >= 20:
                break
    except TypeError:
        # Fallback for older networkx without length_bound
        for cyc in nx.simple_cycles(dep_graph):
            if 2 <= len(cyc) <= 6:
                cycle_node_ids.update(cyc)
                cycles.append(
                    {
                        "length": len(cyc),
                        "nodes": [
                            {
                                "node_id": nid,
                                "human_title": humanize_node(dict(graph.nodes[nid]), use_lang)[0],
                                "technical_name": str(graph.nodes[nid].get("qualified_name", nid)),
                                "file_path": str(graph.nodes[nid].get("file_path", "")),
                            }
                            for nid in cyc
                        ],
                    }
                )
            if len(cycles) >= 20:
                break

    # 2. Dead-code candidates (functions/methods with 0 incoming calls/inherits and not obvious entrypoints)
    dead_code: list[dict[str, Any]] = []
    dead_node_ids: set[str] = set()
    for nid, attrs in graph.nodes(data=True):
        s_nid = str(nid)
        etype = str(attrs.get("entity_type", ""))
        if etype not in ("function", "method"):
            continue
        name = str(attrs.get("name", ""))
        fp = str(attrs.get("file_path", "")).replace("\\", "/").lower()
        code = str(attrs.get("code", ""))
        if (
            (name.startswith("__") and name.endswith("__"))
            or any(name.lower().startswith(p) for p in _ENTRYPOINT_PREFIXES)
            or any(m in code[:240] for m in _ROUTE_MARKERS)
            or fp.startswith("tests/")
            or "/tests/" in fp
        ):
            continue
        if dep_graph.in_degree(s_nid) == 0:
            dead_node_ids.add(s_nid)
            ht, _ = humanize_node(dict(attrs), use_lang)
            dead_code.append(
                {
                    "node_id": s_nid,
                    "human_title": ht,
                    "technical_name": str(attrs.get("qualified_name", s_nid)),
                    "file_path": str(attrs.get("file_path", "")),
                    "lineno": int(attrs.get("lineno", 0)),
                }
            )
    dead_code.sort(key=lambda x: (x["file_path"], x["lineno"]))

    # 3. Git Hotspots (commits * structural importance)
    churn_map = _collect_git_file_churn(repo_dir)
    file_stats: dict[str, dict[str, Any]] = {}
    max_pr = max((float(a.get("pagerank", 0.0)) for _, a in graph.nodes(data=True)), default=1.0) or 1.0

    for nid, attrs in graph.nodes(data=True):
        fp = str(attrs.get("file_path", "")).replace("\\", "/")
        pr = float(attrs.get("pagerank", 0.0))
        entry = file_stats.setdefault(fp, {"file_path": fp, "max_pr": 0.0, "node_ids": []})
        entry["max_pr"] = max(entry["max_pr"], pr)
        entry["node_ids"].append(str(nid))

    hotspots: list[dict[str, Any]] = []
    file_hotspot_norm: dict[str, float] = {}
    raw_hot: list[tuple[str, int, float]] = []
    for fp, info in file_stats.items():
        commits = _match_churn_for_file(fp, churn_map)
        if commits > 0:
            score = round(commits * (1.0 + (info["max_pr"] / max_pr) * 3.0), 2)
            raw_hot.append((fp, commits, score))
    raw_hot.sort(key=lambda x: -x[2])
    max_hot = raw_hot[0][2] if raw_hot else 1.0
    for fp, commits, score in raw_hot[:15]:
        norm = round(score / max_hot, 3)
        file_hotspot_norm[fp] = norm
        hotspots.append(
            {
                "file_path": fp,
                "commits": commits,
                "risk_score": score,
                "normalized": norm,
                "node_count": len(file_stats[fp]["node_ids"]),
                "top_node_id": file_stats[fp]["node_ids"][0] if file_stats[fp]["node_ids"] else "",
            }
        )

    # 4. Per-node metrics for 2D canvas color modes
    node_metrics: dict[str, dict[str, Any]] = {}
    for nid, attrs in graph.nodes(data=True):
        s_nid = str(nid)
        fp = str(attrs.get("file_path", "")).replace("\\", "/")
        pr_norm = round(float(attrs.get("pagerank", 0.0)) / max_pr, 3)
        node_metrics[s_nid] = {
            "risk": pr_norm,
            "hotspot": file_hotspot_norm.get(fp, 0.0),
            "is_cycle": s_nid in cycle_node_ids,
            "is_dead": s_nid in dead_node_ids,
        }

    # Health Score (0..100)
    penalty = min(45, len(cycles) * 7) + min(30, int((len(dead_code) / max(1, total_nodes)) * 60))
    health_score = max(15, 100 - penalty)

    return {
        "health_score": health_score,
        "total_nodes": total_nodes,
        "cycles_count": len(cycles),
        "dead_code_count": len(dead_code),
        "hotspots_count": len(hotspots),
        "cycles": cycles[:15],
        "dead_code": dead_code[:30],
        "hotspots": hotspots,
        "node_metrics": node_metrics,
    }


def analyze_git_diff_impact(
    db_path: Path,
    repo_dir: Path,
    ref: str = "HEAD",
    depth: int = 2,
) -> dict[str, Any]:
    """Find changed files via git diff/status and compute upstream PR blast-radius on the code graph."""
    changed_files: list[str] = []
    try:
        proc = subprocess.run(
            safe_git_cmd("-C", str(repo_dir), "diff", "--name-only", ref),
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
        if proc.returncode == 0:
            changed_files.extend(
                line.strip().replace("\\", "/") for line in proc.stdout.splitlines() if line.strip()
            )
        status_proc = subprocess.run(
            safe_git_cmd("-C", str(repo_dir), "status", "--porcelain"),
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
        if status_proc.returncode == 0:
            for line in status_proc.stdout.splitlines():
                if len(line) > 3:
                    fp = line[3:].strip().replace("\\", "/")
                    if fp and fp not in changed_files:
                        changed_files.append(fp)
    except (OSError, subprocess.SubprocessError):
        pass

    store = SQLiteIndexStore(db_path)
    graph = store.load_graph()

    changed_node_ids: list[str] = []
    for nid, attrs in graph.nodes(data=True):
        g_fp = str(attrs.get("file_path", "")).replace("\\", "/").lstrip("./")
        if any(cf == g_fp or cf.endswith("/" + g_fp) or g_fp.endswith("/" + cf) for cf in changed_files):
            changed_node_ids.append(str(nid))

    affected_callers: set[str] = set()
    affected_callees: set[str] = set()
    for nid in changed_node_ids[:25]:
        imp = get_impact(db_path=db_path, symbol=nid, depth=depth)
        for c in imp.get("upstream_callers", []):
            affected_callers.add(str(c["node_id"]))
        for c in imp.get("downstream_callees", []):
            affected_callees.add(str(c["node_id"]))

    affected_callers -= set(changed_node_ids)
    affected_callees -= set(changed_node_ids)

    return {
        "ref": ref,
        "changed_files": changed_files,
        "changed_nodes": changed_node_ids,
        "blast_radius_callers": sorted(affected_callers),
        "downstream_callees": sorted(affected_callees),
        "total_impacted_nodes": len(set(changed_node_ids) | affected_callers),
    }
