from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Literal

EntityType = Literal["class", "method", "function"]
EdgeType = Literal["contains_method", "inherits", "calls"]
EdgeConfidence = Literal["exact", "inferred"]


@dataclass(frozen=True)
class CallSite:
    """Structured call site extracted from AST."""

    raw_name: str
    receiver: str | None = None
    attr_name: str | None = None


@dataclass
class CodeEntity:
    """Canonical representation of a code entity (class, method, or function)."""

    id: str
    name: str
    qualified_name: str
    entity_type: EntityType
    file_path: str
    parent_class: str | None = None
    bases: list[str] = field(default_factory=list)
    calls: list[CallSite] = field(default_factory=list)
    lineno: int = 0
    end_lineno: int = 0
    code: str = ""
    code_hash: str = ""

    def __post_init__(self) -> None:
        if not self.code_hash:
            self.code_hash = hashlib.sha256(self.format_for_embedding().encode("utf-8")).hexdigest()

    def format_for_embedding(self) -> str:
        """Return canonical text payload used for embedding and hashing."""
        header = (
            f"node_id: {self.id}\n"
            f"entity_type: {self.entity_type}\n"
            f"qualified_name: {self.qualified_name}\n"
            f"file_path: {self.file_path}\n"
        )
        return f"{header}\n{self.code.strip()}"


@dataclass(frozen=True)
class CodeEdge:
    """Directed relationship between two code entities."""

    src_id: str
    dst_id: str
    edge_type: EdgeType
    confidence: EdgeConfidence = "exact"


@dataclass
class ParsedFile:
    """Result of parsing a single source file."""

    file_path: str
    sha256: str
    imports: dict[str, str] = field(default_factory=dict)
    entities: list[CodeEntity] = field(default_factory=list)


@dataclass
class IndexStats:
    """Summary metrics produced by an indexing run."""

    repo_path: str
    db_path: str
    files_scanned: int
    files_reindexed: int
    total_nodes: int
    total_edges: int
    newly_embedded: int
    cached_embeddings: int
    model_key: str
    elapsed_sec: float = 0.0
    errors: list[str] = field(default_factory=list)


@dataclass
class QueryResult:
    """Result of a topological retrieval (and optional LLM generation) query."""

    query: str
    model_key: str
    seed_nodes: list[tuple[str, float]]
    candidate_count: int
    selected_nodes: list[str]
    compressed_context: str
    context_chars: int
    context_tokens: int | None = None
    llm_model: str | None = None
    llm_answer: str | None = None
    elapsed_sec: float = 0.0
    errors: list[str] = field(default_factory=list)
