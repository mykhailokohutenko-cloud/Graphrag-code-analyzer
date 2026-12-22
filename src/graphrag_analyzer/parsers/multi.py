from __future__ import annotations

from pathlib import Path

from graphrag_analyzer.models import ParsedFile
from graphrag_analyzer.parsers.base import BaseCodeParser
from graphrag_analyzer.parsers.config_parser import ConfigInfraParser
from graphrag_analyzer.parsers.documents import DocumentKnowledgeParser
from graphrag_analyzer.parsers.js_ts_parser import TREE_SITTER_AVAILABLE, JSTreeSitterParser
from graphrag_analyzer.parsers.polyglot_ts import PolyglotTreeSitterParser
from graphrag_analyzer.parsers.python_ast import PythonASTParser
from graphrag_analyzer.parsers.sql_parser import SQLSchemaParser


class MultiLanguageParser(BaseCodeParser):
    """Unified multi-language parser: Python, JS/TS, Java/C#/C/C++/Go/Rust/PHP, SQL, and Documents (MD/TXT/DOCX/PDF)."""

    def __init__(self, mode: str = "auto", include_documents: bool = True) -> None:
        """Initialize parser with mode='auto' (code+docs), 'code' (code+sql only), or 'docs' (documents only)."""
        self.mode = mode if mode in ("auto", "code", "docs") else "auto"
        self._by_ext: dict[str, BaseCodeParser] = {}

        if self.mode in ("auto", "code"):
            py_parser = PythonASTParser()
            for ext in py_parser.extensions:
                self._by_ext[ext] = py_parser
            if TREE_SITTER_AVAILABLE:
                js_parser = JSTreeSitterParser()
                for ext in js_parser.extensions:
                    self._by_ext[ext] = js_parser
                poly_parser = PolyglotTreeSitterParser()
                for ext in poly_parser.extensions:
                    self._by_ext[ext] = poly_parser
            sql_parser = SQLSchemaParser()
            for ext in sql_parser.extensions:
                self._by_ext[ext] = sql_parser

        self._config_parser: ConfigInfraParser | None = None
        if (self.mode == "docs") or (self.mode == "auto" and include_documents):
            doc_parser = DocumentKnowledgeParser()
            for ext in doc_parser.extensions:
                self._by_ext[ext] = doc_parser
        if self.mode in ("auto", "code"):
            self._config_parser = ConfigInfraParser()

    @property
    def extensions(self) -> tuple[str, ...]:
        exts = list(self._by_ext.keys())
        if self._config_parser is not None:
            for ext in self._config_parser.extensions:
                if ext not in exts:
                    exts.append(ext)
        return tuple(exts)

    def supports_file(self, path: Path) -> bool:
        if self._config_parser is not None and self._config_parser.supports_path(path):
            return True
        return path.suffix.lower() in self._by_ext

    def parse_file(self, path: Path, root: Path | None = None) -> ParsedFile | None:
        if self._config_parser is not None and self._config_parser.supports_path(path):
            return self._config_parser.parse_file(path, root=root)
        parser = self._by_ext.get(path.suffix.lower())
        if parser is None:
            return None
        return parser.parse_file(path, root=root)
