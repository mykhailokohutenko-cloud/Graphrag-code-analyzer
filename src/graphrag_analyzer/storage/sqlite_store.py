from __future__ import annotations

import re
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

import networkx as nx
import numpy as np

SCHEMA_VERSION = "1"

_SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS files (
    file_path TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS nodes (
    node_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    qualified_name TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    file_path TEXT NOT NULL,
    parent_class TEXT NOT NULL DEFAULT '',
    lineno INTEGER NOT NULL DEFAULT 0,
    end_lineno INTEGER NOT NULL DEFAULT 0,
    code TEXT NOT NULL DEFAULT '',
    code_hash TEXT NOT NULL DEFAULT '',
    pagerank REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS edges (
    src_id TEXT NOT NULL,
    dst_id TEXT NOT NULL,
    edge_type TEXT NOT NULL,
    confidence TEXT NOT NULL DEFAULT 'exact',
    PRIMARY KEY (src_id, dst_id, edge_type)
);

CREATE TABLE IF NOT EXISTS embeddings (
    node_id TEXT NOT NULL,
    model_key TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector BLOB NOT NULL,
    PRIMARY KEY (node_id, model_key)
);

CREATE TABLE IF NOT EXISTS audit_cache (
    cache_key TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_embeddings_model ON embeddings(model_key);
CREATE INDEX IF NOT EXISTS idx_nodes_file ON nodes(file_path);
"""


class SQLiteIndexStore:
    """Transactional SQLite + float32 NumPy BLOB store for code graphs and embeddings."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)
            with suppress(sqlite3.OperationalError):
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS nodes_fts USING fts5(
                        node_id UNINDEXED,
                        name,
                        qualified_name,
                        file_path,
                        code
                    )
                    """
                )
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
                ("schema_version", SCHEMA_VERSION),
            )

    def get_meta(self) -> dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM meta").fetchall()
        return {str(r["key"]): str(r["value"]) for r in rows}

    def get_audit_cache(self, cache_key: str, code_hash: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT code_hash, payload_json FROM audit_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        if row is None or str(row["code_hash"]) != code_hash:
            return None
        return str(row["payload_json"])

    def set_audit_cache(self, cache_key: str, code_hash: str, payload_json: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO audit_cache(cache_key, code_hash, payload_json, updated_at) VALUES (?, ?, ?, ?)",
                (cache_key, code_hash, payload_json, time.time()),
            )

    def set_meta(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value))

    def get_file_hashes(self) -> dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT file_path, sha256 FROM files").fetchall()
        return {str(r["file_path"]): str(r["sha256"]) for r in rows}

    def save_graph(self, graph: nx.DiGraph, file_hashes: dict[str, str]) -> None:
        """Atomically replace nodes, edges, and file hashes while preserving valid embeddings."""
        now = time.time()
        with self._connect() as conn:
            conn.execute("DELETE FROM edges")
            conn.execute("DELETE FROM nodes")
            conn.execute("DELETE FROM files")

            if file_hashes:
                conn.executemany(
                    "INSERT INTO files(file_path, sha256, updated_at) VALUES (?, ?, ?)",
                    [(fp, sha, now) for fp, sha in file_hashes.items()],
                )

            node_rows = [
                (
                    str(nid),
                    str(attrs.get("name", "")),
                    str(attrs.get("qualified_name", "")),
                    str(attrs.get("entity_type", "unknown")),
                    str(attrs.get("file_path", "")),
                    str(attrs.get("parent_class", "")),
                    int(attrs.get("lineno", 0)),
                    int(attrs.get("end_lineno", 0)),
                    str(attrs.get("code", "")),
                    str(attrs.get("code_hash", "")),
                    float(attrs.get("pagerank", 0.0)),
                )
                for nid, attrs in graph.nodes(data=True)
            ]
            if node_rows:
                conn.executemany(
                    """
                    INSERT INTO nodes(
                        node_id, name, qualified_name, entity_type, file_path,
                        parent_class, lineno, end_lineno, code, code_hash, pagerank
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    node_rows,
                )

            edge_rows = [
                (
                    str(u),
                    str(v),
                    str(attrs.get("edge_type", "unknown")),
                    str(attrs.get("confidence", "exact")),
                )
                for u, v, attrs in graph.edges(data=True)
            ]
            if edge_rows:
                conn.executemany(
                    "INSERT OR REPLACE INTO edges(src_id, dst_id, edge_type, confidence) VALUES (?, ?, ?, ?)",
                    edge_rows,
                )

            # Prune embeddings for deleted nodes
            conn.execute("DELETE FROM embeddings WHERE node_id NOT IN (SELECT node_id FROM nodes)")
            with suppress(sqlite3.OperationalError):
                conn.execute("DELETE FROM nodes_fts")
                if node_rows:
                    conn.executemany(
                        "INSERT INTO nodes_fts(node_id, name, qualified_name, file_path, code) VALUES (?, ?, ?, ?, ?)",
                        [(r[0], r[1], r[2], r[4], r[8]) for r in node_rows],
                    )
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
                ("updated_at", str(now)),
            )

    def search_fts(self, query: str, limit: int = 30) -> list[tuple[str, float]]:
        """Run BM25 full-text search via SQLite FTS5, returning [(node_id, norm_score 0..1)]."""
        tokens = [t for t in re.findall(r"[A-Za-z0-9_\u0400-\u04FF]{2,}", query or "") if len(t) >= 2]
        if not tokens:
            return []
        # Deduplicate while preserving order, cap at 12 terms
        uniq_tokens = list(dict.fromkeys(tokens))[:12]
        fts_expr = " OR ".join(f'"{t}"*' for t in uniq_tokens)
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT node_id, bm25(nodes_fts, 0.0, 4.0, 3.0, 1.5, 1.0) AS rank_score
                    FROM nodes_fts
                    WHERE nodes_fts MATCH ?
                    ORDER BY rank_score ASC
                    LIMIT ?
                    """,
                    (fts_expr, max(1, int(limit))),
                ).fetchall()
        except sqlite3.OperationalError:
            return []
        if not rows:
            return []
        # bm25() returns negative floats (more negative = stronger match)
        raw_vals = [abs(float(r["rank_score"])) for r in rows]
        max_val = max(raw_vals) or 1.0
        return [(str(rows[i]["node_id"]), round(raw_vals[i] / max_val, 4)) for i in range(len(rows))]

    def load_graph(self) -> nx.DiGraph:
        graph = nx.DiGraph()
        with self._connect() as conn:
            for r in conn.execute("SELECT * FROM nodes").fetchall():
                graph.add_node(
                    str(r["node_id"]),
                    name=str(r["name"]),
                    qualified_name=str(r["qualified_name"]),
                    entity_type=str(r["entity_type"]),
                    file_path=str(r["file_path"]),
                    parent_class=str(r["parent_class"]),
                    lineno=int(r["lineno"]),
                    end_lineno=int(r["end_lineno"]),
                    code=str(r["code"]),
                    code_hash=str(r["code_hash"]),
                    pagerank=float(r["pagerank"]),
                )
            for r in conn.execute("SELECT * FROM edges").fetchall():
                graph.add_edge(
                    str(r["src_id"]),
                    str(r["dst_id"]),
                    edge_type=str(r["edge_type"]),
                    confidence=str(r["confidence"]),
                )
        return graph

    def get_cached_hashes(self, model_key: str) -> dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT node_id, code_hash FROM embeddings WHERE model_key = ?",
                (model_key,),
            ).fetchall()
        return {str(r["node_id"]): str(r["code_hash"]) for r in rows}

    def upsert_embeddings(
        self,
        model_key: str,
        items: list[tuple[str, str, np.ndarray]],
    ) -> None:
        if not items:
            return
        rows = []
        dim: int | None = None
        for nid, code_hash, vec in items:
            arr = np.asarray(vec, dtype=np.float32).reshape(-1)
            if arr.size == 0:
                continue
            if dim is None:
                dim = int(arr.size)
            elif int(arr.size) != dim:
                raise ValueError(
                    f"Inconsistent embedding dimension for {model_key}: expected {dim}, got {arr.size}"
                )
            rows.append((nid, model_key, code_hash, int(arr.size), arr.tobytes()))

        if not rows:
            return
        with self._connect() as conn:
            existing_dims = [
                int(r["dim"])
                for r in conn.execute(
                    "SELECT DISTINCT dim FROM embeddings WHERE model_key = ?",
                    (model_key,),
                ).fetchall()
            ]
            if existing_dims and any(d != dim for d in existing_dims):
                raise ValueError(
                    f"Embedding dimension conflict for {model_key}: "
                    f"existing {existing_dims[0]} != new {dim}. "
                    "Use a distinct model_key or rebuild embeddings for this model."
                )
            conn.executemany(
                """
                INSERT OR REPLACE INTO embeddings(node_id, model_key, code_hash, dim, vector)
                VALUES (?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
                ("last_model_key", model_key),
            )

    def load_embedding_matrix(self, model_key: str) -> tuple[list[str], np.ndarray]:
        """Load all embeddings for a specific model_key into a contiguous float32 (N, D) matrix."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT e.node_id, e.dim, e.vector
                FROM embeddings e
                INNER JOIN nodes n ON n.node_id = e.node_id
                WHERE e.model_key = ?
                ORDER BY e.node_id
                """,
                (model_key,),
            ).fetchall()

        if not rows:
            return [], np.empty((0, 0), dtype=np.float32)

        expected_dim = int(rows[0]["dim"])
        node_ids: list[str] = []
        vectors: list[np.ndarray] = []
        for r in rows:
            row_dim = int(r["dim"])
            if row_dim != expected_dim:
                raise ValueError(
                    f"Dimension mismatch in index for {model_key}: expected {expected_dim}, found {row_dim}"
                )
            vec = np.frombuffer(r["vector"], dtype=np.float32)
            if vec.size != expected_dim:
                continue
            node_ids.append(str(r["node_id"]))
            vectors.append(vec)

        if not vectors:
            return [], np.empty((0, 0), dtype=np.float32)
        return node_ids, np.vstack(vectors).astype(np.float32, copy=False)
