from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any

from graphrag_analyzer.models import CallSite, CodeEntity, ParsedFile
from graphrag_analyzer.parsers.base import BaseCodeParser

logger = logging.getLogger(__name__)

MAX_JS_FILE_BYTES = 1_000_000

try:
    import tree_sitter_javascript as ts_js
    import tree_sitter_typescript as ts_ts
    from tree_sitter import Language, Parser

    TREE_SITTER_AVAILABLE = True
except ImportError:  # pragma: no cover
    TREE_SITTER_AVAILABLE = False


def _node_text(node: Any, src_bytes: bytes) -> str:
    return src_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _extract_calls(root_node: Any, src_bytes: bytes) -> list[CallSite]:
    calls: list[CallSite] = []
    seen: set[tuple[str, str | None, str | None]] = set()
    stack = [root_node]
    while stack:
        cur = stack.pop()
        if cur.type == "call_expression":
            fn = cur.child_by_field_name("function")
            if fn is not None:
                if fn.type == "identifier":
                    name = _node_text(fn, src_bytes)
                    key = (name, None, None)
                    if name and key not in seen:
                        seen.add(key)
                        calls.append(CallSite(raw_name=name))
                elif fn.type == "member_expression":
                    obj = fn.child_by_field_name("object")
                    prop = fn.child_by_field_name("property")
                    if obj is not None and prop is not None:
                        recv_raw = _node_text(obj, src_bytes)
                        attr = _node_text(prop, src_bytes)
                        recv = "self" if recv_raw == "this" else recv_raw
                        raw_name = f"{recv}.{attr}"
                        key = (raw_name, recv, attr)
                        if attr and key not in seen:
                            seen.add(key)
                            calls.append(CallSite(raw_name=raw_name, receiver=recv, attr_name=attr))
        # Avoid recursing into nested class declarations when collecting outer function calls
        for ch in cur.children:
            if ch.type not in ("class_declaration", "abstract_class_declaration"):
                stack.append(ch)
    return calls


class JSTreeSitterParser(BaseCodeParser):
    """Tree-sitter parser for JavaScript (.js/.jsx/.mjs/.cjs) and TypeScript (.ts/.tsx)."""

    def __init__(self) -> None:
        self._parsers: dict[str, Any] = {}
        if TREE_SITTER_AVAILABLE:
            js_lang = Language(ts_js.language())
            ts_lang = Language(ts_ts.language_typescript())
            tsx_lang = Language(ts_ts.language_tsx())
            self._parsers = {
                ".js": Parser(js_lang),
                ".jsx": Parser(js_lang),
                ".mjs": Parser(js_lang),
                ".cjs": Parser(js_lang),
                ".ts": Parser(ts_lang),
                ".tsx": Parser(tsx_lang),
            }

    @property
    def extensions(self) -> tuple[str, ...]:
        return (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")

    def parse_file(self, path: Path, root: Path | None = None) -> ParsedFile | None:
        if not TREE_SITTER_AVAILABLE:
            return None
        ext = path.suffix.lower()
        parser = self._parsers.get(ext)
        if parser is None:
            return None
        try:
            if path.stat().st_size > MAX_JS_FILE_BYTES:
                return None
            raw_text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            logger.warning("Could not read UTF-8 JS/TS file %s: %s", path, exc)
            return None

        src_bytes = raw_text.encode("utf-8")
        sha256 = hashlib.sha256(src_bytes).hexdigest()
        rel_path = (
            path.resolve().relative_to(root.resolve()).as_posix()
            if root is not None
            else path.name
        )

        tree = parser.parse(src_bytes)
        root_node = tree.root_node

        imports: dict[str, str] = {}
        entities: list[CodeEntity] = []

        def _visit_top(node: Any) -> None:
            ntype = node.type
            if ntype == "export_statement":
                for ch in node.children:
                    _visit_top(ch)
                return

            if ntype == "import_statement":
                source_node = node.child_by_field_name("source")
                mod_name = _node_text(source_node, src_bytes).strip("'\"") if source_node else ""
                for ch in node.children:
                    if ch.type == "import_clause":
                        for sub in ch.children:
                            if sub.type == "identifier":
                                local = _node_text(sub, src_bytes)
                                imports[local] = f"{mod_name}.{local}" if mod_name else local
                            elif sub.type == "named_imports":
                                for spec in sub.children:
                                    if spec.type == "import_specifier":
                                        orig = spec.child_by_field_name("name")
                                        alias = spec.child_by_field_name("alias")
                                        if orig is not None:
                                            orig_s = _node_text(orig, src_bytes)
                                            alias_s = _node_text(alias, src_bytes) if alias else orig_s
                                            imports[alias_s] = f"{mod_name}.{orig_s}" if mod_name else orig_s
                return

            if ntype in ("class_declaration", "abstract_class_declaration"):
                self._extract_class(node, src_bytes, rel_path, entities)
                return

            if ntype in ("function_declaration", "generator_function_declaration"):
                name_node = node.child_by_field_name("name")
                if name_node is not None:
                    fname = _node_text(name_node, src_bytes)
                    code = _node_text(node, src_bytes)
                    entities.append(
                        CodeEntity(
                            id=f"{rel_path}::{fname}",
                            name=fname,
                            qualified_name=fname,
                            entity_type="function",
                            file_path=rel_path,
                            calls=_extract_calls(node, src_bytes),
                            lineno=int(node.start_point[0]) + 1,
                            end_lineno=int(node.end_point[0]) + 1,
                            code=code,
                        )
                    )
                return

            if ntype in ("lexical_declaration", "variable_declaration"):
                for decl in node.children:
                    if decl.type != "variable_declarator":
                        continue
                    name_node = decl.child_by_field_name("name")
                    val_node = decl.child_by_field_name("value")
                    if name_node is None or val_node is None:
                        continue
                    if val_node.type in ("arrow_function", "function_expression", "function"):
                        fname = _node_text(name_node, src_bytes)
                        code = _node_text(node, src_bytes)
                        entities.append(
                            CodeEntity(
                                id=f"{rel_path}::{fname}",
                                name=fname,
                                qualified_name=fname,
                                entity_type="function",
                                file_path=rel_path,
                                calls=_extract_calls(val_node, src_bytes),
                                lineno=int(node.start_point[0]) + 1,
                                end_lineno=int(node.end_point[0]) + 1,
                                code=code,
                            )
                        )
                return

        for child in root_node.children:
            _visit_top(child)

        return ParsedFile(file_path=rel_path, sha256=sha256, imports=imports, entities=entities)

    def _extract_class(
        self,
        node: Any,
        src_bytes: bytes,
        rel_path: str,
        entities: list[CodeEntity],
    ) -> None:
        name_node = node.child_by_field_name("name")
        if name_node is None:
            return
        cname = _node_text(name_node, src_bytes)
        bases: list[str] = []
        for ch in node.children:
            if ch.type == "class_heritage":
                for sub in ch.children:
                    if sub.type in ("identifier", "type_identifier"):
                        bases.append(_node_text(sub, src_bytes))
                    elif sub.type == "extends_clause":
                        for ext_ch in sub.children:
                            if ext_ch.type in ("identifier", "type_identifier"):
                                bases.append(_node_text(ext_ch, src_bytes))

        body = node.child_by_field_name("body")
        method_sigs: list[str] = []
        methods_to_add: list[CodeEntity] = []
        if body is not None:
            for member in body.children:
                if member.type != "method_definition":
                    continue
                m_name_node = member.child_by_field_name("name")
                if m_name_node is None:
                    continue
                mname = _node_text(m_name_node, src_bytes)
                mcode = _node_text(member, src_bytes)
                first_line = mcode.splitlines()[0].strip() if mcode else mname
                method_sigs.append(f"  {first_line}")
                methods_to_add.append(
                    CodeEntity(
                        id=f"{rel_path}::{cname}.{mname}",
                        name=mname,
                        qualified_name=f"{cname}.{mname}",
                        entity_type="method",
                        file_path=rel_path,
                        parent_class=cname,
                        calls=_extract_calls(member, src_bytes),
                        lineno=int(member.start_point[0]) + 1,
                        end_lineno=int(member.end_point[0]) + 1,
                        code=mcode,
                    )
                )

        bases_str = f" extends {', '.join(bases)}" if bases else ""
        skeleton_lines = [f"class {cname}{bases_str} {{"]
        skeleton_lines.extend(method_sigs or ["  // ..."])
        skeleton_lines.append("}")

        entities.append(
            CodeEntity(
                id=f"{rel_path}::{cname}",
                name=cname,
                qualified_name=cname,
                entity_type="class",
                file_path=rel_path,
                bases=bases,
                lineno=int(node.start_point[0]) + 1,
                end_lineno=int(node.end_point[0]) + 1,
                code="\n".join(skeleton_lines),
            )
        )
        entities.extend(methods_to_add)
