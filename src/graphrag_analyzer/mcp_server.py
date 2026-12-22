from __future__ import annotations

import json
import logging
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, TextIO

from graphrag_analyzer import __version__
from graphrag_analyzer.analysis.health import analyze_architecture_health, analyze_git_diff_impact
from graphrag_analyzer.providers.base import EmbeddingProvider
from graphrag_analyzer.retrieval.engine import (
    get_impact,
    get_node_details,
    index_repository,
    inspect_repository,
    query_repository,
    resolve_db_path,
)
from graphrag_analyzer.security_gate import distill_log, redact_secrets

logger = logging.getLogger(__name__)

MCP_PROTOCOL_VERSION = "2024-11-05"

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "search_code_graph",
        "description": (
            "Search the indexed repository using topological GraphRAG (semantic seeds + k-hop "
            "call/inheritance neighborhood + PageRank) and return a compact code context."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Natural language question or concept to locate."},
                "top_k_seeds": {"type": "integer", "default": 3},
                "hops": {"type": "integer", "default": 1},
                "max_nodes": {"type": "integer", "default": 8},
                "alpha": {"type": "number", "default": 0.7},
                "budget_tokens": {"type": "integer", "default": 4000},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_impact",
        "description": (
            "Analyze blast radius for a class, method, or function: returns upstream callers "
            "(what may break if modified) and downstream callees up to the requested depth."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Symbol name, qualified_name, or node_id."},
                "depth": {"type": "integer", "default": 2},
                "budget_tokens": {"type": "integer", "default": 4000},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "get_architecture_map",
        "description": (
            "Return graph statistics and top PageRank architectural hubs to quickly understand "
            "the main entry points and central classes/methods of the repository."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "top_n": {"type": "integer", "default": 15},
            },
        },
    },
    {
        "name": "get_node_code",
        "description": "Retrieve full code/skeleton, file location, and direct callers/callees for an exact node_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "node_id": {"type": "string", "description": "Exact node_id (e.g. 'app/models.py::Client.send')."},
                "budget_tokens": {"type": "integer", "default": 4000},
            },
            "required": ["node_id"],
        },
    },
    {
        "name": "get_architecture_health",
        "description": (
            "Audit repository architecture health: returns health score (0-100), circular dependencies, "
            "dead-code candidates, and Git commit hotspots."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "lang": {"type": "string", "default": "en"},
            },
        },
    },
    {
        "name": "get_diff_impact",
        "description": (
            "Compute PR / git diff blast-radius: identifies changed files against a git ref and returns "
            "all upstream callers across the repository that may be affected."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string", "default": "HEAD"},
                "depth": {"type": "integer", "default": 2},
                "budget_tokens": {"type": "integer", "default": 4000},
            },
        },
    },
    {
        "name": "distill_log",
        "description": (
            "Strip noise from test/build output while keeping errors, tracebacks, and failed tests "
            "to save context tokens."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "log_text": {"type": "string", "description": "Raw console/test output to distill."},
                "max_lines": {"type": "integer", "default": 80},
                "budget_tokens": {"type": "integer", "default": 2000},
            },
            "required": ["log_text"],
        },
    },
]


class GraphRAGMCPServer:
    """Stdio JSON-RPC 2.0 MCP server exposing topological GraphRAG tools to AI agents."""

    def __init__(
        self,
        repo_path: Path,
        provider: EmbeddingProvider,
        db_path: Path | None = None,
        auto_index: bool = False,
    ) -> None:
        self.repo_path = Path(repo_path).resolve()
        self.db_path = resolve_db_path(self.repo_path, db_path)
        self.provider = provider
        self._last_call_sig: str | None = None
        self._repeat_count: int = 0
        if auto_index or not self.db_path.exists():
            index_repository(self.repo_path, db_path=self.db_path, provider=self.provider)

    def _call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        call_sig = f"{name}:{json.dumps(arguments, sort_keys=True, ensure_ascii=False)}"
        if call_sig == self._last_call_sig:
            self._repeat_count += 1
        else:
            self._last_call_sig = call_sig
            self._repeat_count = 1
        if self._repeat_count >= 3:
            return self._tool_error(
                f"Loop-Breaker: tool '{name}' was called {self._repeat_count} times with identical arguments. "
                "Narrow your query, change strategy, or ask the user."
            )

        budget = max(100, min(int(arguments.get("budget_tokens", 4000)), 32000))
        try:
            if name == "search_code_graph":
                query = str(arguments.get("query", "")).strip()
                if not query:
                    return self._tool_error("Parameter 'query' is required.")
                res = query_repository(
                    query=query,
                    db_path=self.db_path,
                    provider=self.provider,
                    top_k_seeds=int(arguments.get("top_k_seeds", 3)),
                    hops=int(arguments.get("hops", 1)),
                    max_nodes=int(arguments.get("max_nodes", 8)),
                    alpha_semantic=float(arguments.get("alpha", 0.7)),
                )
                return self._tool_ok(asdict(res), budget_tokens=budget)

            if name == "get_impact":
                symbol = str(arguments.get("symbol", "")).strip()
                if not symbol:
                    return self._tool_error("Parameter 'symbol' is required.")
                data = get_impact(self.db_path, symbol=symbol, depth=int(arguments.get("depth", 2)))
                return self._tool_ok(data, budget_tokens=budget)

            if name == "get_architecture_map":
                top_n = int(arguments.get("top_n", 15))
                data = inspect_repository(self.db_path, top_pagerank=top_n)
                return self._tool_ok(data, budget_tokens=budget)

            if name == "get_node_code":
                node_id = str(arguments.get("node_id", "")).strip()
                if not node_id:
                    return self._tool_error("Parameter 'node_id' is required.")
                details = get_node_details(self.db_path, node_id=node_id)
                if details is None:
                    return self._tool_error(f"Node not found: {node_id}")
                return self._tool_ok(details, budget_tokens=budget)

            if name == "get_architecture_health":
                lang = str(arguments.get("lang", "en"))
                data = analyze_architecture_health(self.db_path, repo_dir=self.repo_path, lang=lang)
                return self._tool_ok(data, budget_tokens=budget)

            if name == "get_diff_impact":
                ref = str(arguments.get("ref", "HEAD")).strip() or "HEAD"
                depth = int(arguments.get("depth", 2))
                data = analyze_git_diff_impact(self.db_path, repo_dir=self.repo_path, ref=ref, depth=depth)
                return self._tool_ok(data, budget_tokens=budget)

            if name == "distill_log":
                raw_log = str(arguments.get("log_text", ""))
                max_lines = max(5, min(int(arguments.get("max_lines", 80)), 300))
                return self._tool_ok(distill_log(raw_log, max_lines=max_lines), budget_tokens=budget)

            return self._tool_error(f"Unknown tool: {name}")
        except Exception as exc:
            logger.exception("MCP tool '%s' failed", name)
            return self._tool_error(f"Tool '{name}' failed: {exc}")

    def _tool_ok(self, payload: dict[str, Any], *, budget_tokens: int = 4000) -> dict[str, Any]:
        raw_text = json.dumps(payload, ensure_ascii=False, indent=2)
        audit_log = self.db_path.parent / "audit.jsonl"
        clean_text, _ = redact_secrets(raw_text, audit_log_path=audit_log)
        max_chars = max(400, budget_tokens * 4)
        if len(clean_text) > max_chars:
            suffix = "\n... [truncated to budget_tokens]"
            clean_text = clean_text[: max_chars - len(suffix)] + suffix
        return {
            "content": [{"type": "text", "text": clean_text}],
            "isError": False,
        }

    @staticmethod
    def _tool_error(message: str) -> dict[str, Any]:
        return {
            "content": [{"type": "text", "text": message}],
            "isError": True,
        }

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        method = msg.get("method")
        msg_id = msg.get("id")
        params = msg.get("params") or {}

        # Notifications have no id and expect no response
        if msg_id is None:
            return None

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "graphrag-code-analyzer", "version": __version__},
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOL_DEFINITIONS}}

        if method == "tools/call":
            tool_name = str(params.get("name", ""))
            tool_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            return {"jsonrpc": "2.0", "id": msg_id, "result": self._call_tool(tool_name, tool_args)}

        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def serve_streams(self, in_stream: TextIO, out_stream: TextIO) -> None:
        """Process line-delimited JSON-RPC 2.0 messages until EOF."""
        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError as exc:
                err = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                out_stream.write(json.dumps(err, ensure_ascii=False) + "\n")
                out_stream.flush()
                continue

            if not isinstance(msg, dict):
                continue
            resp = self.handle_message(msg)
            if resp is not None:
                out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out_stream.flush()

    def serve_stdio(self) -> None:
        self.serve_streams(sys.stdin, sys.stdout)
