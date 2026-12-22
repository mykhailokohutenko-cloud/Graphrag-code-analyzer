from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from graphrag_analyzer.models import ParsedFile

DEFAULT_EXCLUDE_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        ".graphrag",
        "build",
        "dist",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
    }
)


class BaseCodeParser(ABC):
    """Abstract interface for language parsers (Python AST now; tree-sitter later)."""

    @property
    @abstractmethod
    def extensions(self) -> tuple[str, ...]:
        """File extensions handled by this parser (e.g. ('.py',))."""

    def supports_file(self, path: Path) -> bool:
        """Return True if this parser handles the given file path."""
        return path.suffix.lower() in self.extensions

    @abstractmethod
    def parse_file(self, path: Path, root: Path | None = None) -> ParsedFile | None:
        """Parse a single file into a ParsedFile, or return None on syntax/encoding error."""

    def parse_directory(
        self,
        root: Path,
        exclude_dirs: set[str] | frozenset[str] | None = None,
    ) -> list[ParsedFile]:
        """Recursively parse all supported files under root, skipping excluded directories."""
        excluded = DEFAULT_EXCLUDE_DIRS if exclude_dirs is None else frozenset(exclude_dirs)
        resolved_root = root.resolve()

        if resolved_root.is_file():
            pf = self.parse_file(resolved_root, root=resolved_root.parent)
            return [pf] if pf is not None else []

        results: list[ParsedFile] = []
        for path in sorted(resolved_root.rglob("*")):
            if not path.is_file():
                continue
            if not self.supports_file(path):
                continue
            rel_parts = path.relative_to(resolved_root).parts[:-1]
            if any(part in excluded for part in rel_parts):
                continue
            parsed = self.parse_file(path, root=resolved_root)
            if parsed is not None:
                results.append(parsed)
        return results
