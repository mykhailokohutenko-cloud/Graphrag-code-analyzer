from __future__ import annotations

import ast
import hashlib
import logging
from pathlib import Path

from graphrag_analyzer.models import CallSite, CodeEntity, ParsedFile
from graphrag_analyzer.parsers.base import BaseCodeParser

logger = logging.getLogger(__name__)


def _dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parts: list[str] = []
        current: ast.AST | None = node
        while isinstance(current, ast.Attribute):
            parts.append(current.attr)
            current = current.value
        if isinstance(current, ast.Name):
            parts.append(current.id)
        return ".".join(reversed(parts))
    return ""


def _extract_call_sites(node: ast.AST) -> list[CallSite]:
    seen: set[CallSite] = set()
    for child in ast.walk(node):
        if not isinstance(child, ast.Call):
            continue
        func = child.func
        if isinstance(func, ast.Name):
            seen.add(CallSite(raw_name=func.id, receiver=None, attr_name=func.id))
        elif isinstance(func, ast.Attribute):
            attr = func.attr
            val = func.value
            if isinstance(val, ast.Name):
                seen.add(CallSite(raw_name=f"{val.id}.{attr}", receiver=val.id, attr_name=attr))
            elif (
                isinstance(val, ast.Call)
                and isinstance(val.func, ast.Name)
                and val.func.id == "super"
            ):
                seen.add(CallSite(raw_name=f"super().{attr}", receiver="super", attr_name=attr))
            else:
                dotted = _dotted_name(val)
                if dotted:
                    seen.add(CallSite(raw_name=f"{dotted}.{attr}", receiver=dotted, attr_name=attr))
                else:
                    seen.add(CallSite(raw_name=attr, receiver=None, attr_name=attr))
    return sorted(seen, key=lambda c: (c.raw_name, c.receiver or "", c.attr_name or ""))


def _format_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    args_str = ast.unparse(node.args)
    ret_str = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
    return f"{prefix} {node.name}({args_str}){ret_str}: ..."


def _build_class_skeleton(node: ast.ClassDef, source: str) -> str:
    """Build a compact skeleton of a class (header, docstring, class attrs, method signatures)."""
    lines: list[str] = []
    for dec in node.decorator_list:
        lines.append(f"@{ast.unparse(dec)}")

    bases_parts = [ast.unparse(b) for b in node.bases]
    for kw in node.keywords:
        if kw.arg:
            bases_parts.append(f"{kw.arg}={ast.unparse(kw.value)}")
        else:
            bases_parts.append(f"**{ast.unparse(kw.value)}")
    bases_clause = f"({', '.join(bases_parts)})" if bases_parts else ""
    lines.append(f"class {node.name}{bases_clause}:")

    doc = ast.get_docstring(node)
    if doc:
        first_doc_lines = doc.strip().splitlines()[:4]
        doc_preview = "\n    ".join(first_doc_lines)
        lines.append(f'    """{doc_preview}"""')

    body_lines: list[str] = []
    for stmt in node.body:
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
            continue
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in stmt.decorator_list:
                body_lines.append(f"    @{ast.unparse(dec)}")
            body_lines.append(f"    {_format_signature(stmt)}")
        elif isinstance(stmt, ast.ClassDef):
            body_lines.append(f"    class {stmt.name}: ...")
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            seg = ast.get_source_segment(source, stmt)
            if seg:
                first_line = seg.splitlines()[0].strip()
                body_lines.append(f"    {first_line}")

    if not body_lines and not doc:
        lines.append("    pass")
    else:
        lines.extend(body_lines)
    return "\n".join(lines)


def _extract_imports(tree: ast.Module) -> dict[str, str]:
    imports: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                local_name = alias.asname or alias.name.split(".")[0]
                imports[local_name] = alias.name
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            prefix = ("." * node.level) + mod
            for alias in node.names:
                if alias.name == "*":
                    continue
                local_name = alias.asname or alias.name
                target = f"{prefix}.{alias.name}" if prefix else alias.name
                imports[local_name] = target
    return imports


class _EntityVisitor(ast.NodeVisitor):
    def __init__(self, source: str, file_path: str) -> None:
        self._source = source
        self._file_path = file_path
        self._class_stack: list[str] = []
        self.entities: list[CodeEntity] = []

    def _qualified_name(self, name: str) -> str:
        if self._class_stack:
            return f"{'.'.join(self._class_stack)}.{name}"
        return name

    def _extract_bases(self, node: ast.ClassDef) -> list[str]:
        bases: list[str] = []
        for base in node.bases:
            name = _dotted_name(base)
            if name and name != "object":
                bases.append(name)
        return bases

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        qname = self._qualified_name(node.name)
        parent_class = ".".join(self._class_stack) if self._class_stack else None
        skeleton = _build_class_skeleton(node, self._source)

        self.entities.append(
            CodeEntity(
                id=f"{self._file_path}::{qname}",
                name=node.name,
                qualified_name=qname,
                entity_type="class",
                file_path=self._file_path,
                parent_class=parent_class,
                bases=self._extract_bases(node),
                calls=[],
                lineno=node.lineno,
                end_lineno=getattr(node, "end_lineno", node.lineno) or node.lineno,
                code=skeleton,
            )
        )

        self._class_stack.append(node.name)
        self.generic_visit(node)
        self._class_stack.pop()

    def _record_callable(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        is_method = len(self._class_stack) > 0
        qname = self._qualified_name(node.name)
        parent_class = ".".join(self._class_stack) if is_method else None
        source_segment = ast.get_source_segment(self._source, node) or ""
        if node.decorator_list:
            dec_lines = self._source.splitlines()[node.decorator_list[0].lineno - 1 : node.lineno - 1]
            if dec_lines:
                source_segment = "\n".join(dec_lines) + "\n" + source_segment

        self.entities.append(
            CodeEntity(
                id=f"{self._file_path}::{qname}",
                name=node.name,
                qualified_name=qname,
                entity_type="method" if is_method else "function",
                file_path=self._file_path,
                parent_class=parent_class,
                bases=[],
                calls=_extract_call_sites(node),
                lineno=node.lineno,
                end_lineno=getattr(node, "end_lineno", node.lineno) or node.lineno,
                code=source_segment,
            )
        )
        # Do not recurse into nested local helper functions as top-level methods,
        # unless a class is nested inside. Keep AST traversal clean.

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._record_callable(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._record_callable(node)


class PythonASTParser(BaseCodeParser):
    """Python AST parser producing class skeletons, methods/functions, imports, and call sites."""

    @property
    def extensions(self) -> tuple[str, ...]:
        return (".py",)

    def parse_file(self, path: Path, root: Path | None = None) -> ParsedFile | None:
        if not path.is_file():
            logger.warning("File not found, skipping: %s", path)
            return None

        try:
            raw_bytes = path.read_bytes()
            source = raw_bytes.decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            logger.warning("Could not read UTF-8 file %s: %s", path, exc)
            return None

        try:
            tree = ast.parse(source, filename=str(path))
        except SyntaxError as exc:
            logger.warning("SyntaxError in %s: %s", path, exc)
            return None

        if root is not None:
            try:
                rel_path = path.resolve().relative_to(root.resolve()).as_posix()
            except ValueError:
                rel_path = path.as_posix()
        else:
            rel_path = path.as_posix()

        visitor = _EntityVisitor(source=source, file_path=rel_path)
        visitor.visit(tree)

        return ParsedFile(
            file_path=rel_path,
            sha256=hashlib.sha256(raw_bytes).hexdigest(),
            imports=_extract_imports(tree),
            entities=visitor.entities,
        )
