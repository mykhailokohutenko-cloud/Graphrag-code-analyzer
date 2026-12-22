from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any

from graphrag_analyzer.models import CallSite, CodeEntity, ParsedFile
from graphrag_analyzer.parsers.base import BaseCodeParser

logger = logging.getLogger(__name__)

MAX_POLYGLOT_FILE_BYTES = 1_000_000

_EXT_TO_LANG: dict[str, str] = {
    ".java": "java",
    ".cs": "csharp",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hxx": "cpp",
    ".go": "go",
    ".rs": "rust",
    ".php": "php",
}

_CLASS_TYPES = frozenset(
    {
        "class_declaration",
        "interface_declaration",
        "struct_declaration",
        "record_declaration",
        "class_specifier",
        "struct_specifier",
        "struct_item",
        "trait_item",
        "trait_declaration",
        "type_spec",
    }
)

_METHOD_TYPES = frozenset(
    {
        "method_declaration",
        "constructor_declaration",
        "function_definition",
        "function_declaration",
        "function_item",
    }
)

_CALL_TYPES = frozenset(
    {
        "call_expression",
        "method_invocation",
        "invocation_expression",
        "member_call_expression",
        "function_call_expression",
        "scoped_call_expression",
    }
)


def _load_parsers() -> dict[str, Any]:
    try:
        from tree_sitter import Language, Parser
    except ImportError:
        return {}

    loaders: list[tuple[str, str, str]] = [
        ("java", "tree_sitter_java", "language"),
        ("csharp", "tree_sitter_c_sharp", "language"),
        ("c", "tree_sitter_c", "language"),
        ("cpp", "tree_sitter_cpp", "language"),
        ("go", "tree_sitter_go", "language"),
        ("rust", "tree_sitter_rust", "language"),
        ("php", "tree_sitter_php", "language_php"),
    ]
    parsers: dict[str, Any] = {}
    for key, mod_name, fn_name in loaders:
        try:
            mod = __import__(mod_name)
            lang_fn = getattr(mod, fn_name)
            parsers[key] = Parser(Language(lang_fn()))
        except (ImportError, AttributeError, Exception) as exc:
            logger.debug("Optional tree-sitter grammar %s unavailable: %s", mod_name, exc)
    return parsers


def _text(node: Any, src: bytes) -> str:
    return src[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _find_identifier(node: Any, src: bytes) -> str:
    name_node = node.child_by_field_name("name")
    if name_node is not None:
        return _text(name_node, src).strip()
    # C / C++ function_definition -> declarator -> function_declarator -> declarator
    decl = node.child_by_field_name("declarator")
    while decl is not None:
        if decl.type in ("identifier", "field_identifier", "type_identifier"):
            return _text(decl, src).strip()
        if decl.type == "qualified_identifier":
            n = decl.child_by_field_name("name")
            if n is not None:
                return _text(n, src).strip()
        nxt = decl.child_by_field_name("declarator")
        if nxt is None:
            for ch in decl.children:
                if ch.type in ("identifier", "field_identifier"):
                    return _text(ch, src).strip()
            break
        decl = nxt
    for ch in node.children:
        if ch.type in ("identifier", "type_identifier", "name"):
            return _text(ch, src).strip()
    return ""


def _extract_bases(node: Any, src: bytes) -> list[str]:
    bases: list[str] = []
    for ch in node.children:
        if ch.type in (
            "superclass",
            "super_interfaces",
            "base_list",
            "base_class_clause",
            "base_clause",
            "class_interface_clause",
        ):
            stack = [ch]
            while stack:
                cur = stack.pop()
                if cur.type in ("type_identifier", "identifier", "name"):
                    val = _text(cur, src).strip()
                    if val and val not in ("extends", "implements", "public", "private", "protected") and val not in bases:
                        bases.append(val)
                else:
                    stack.extend(cur.children)
    return bases[:6]


def _extract_calls(root: Any, src: bytes) -> list[CallSite]:
    calls: list[CallSite] = []
    seen: set[tuple[str, str | None, str | None]] = set()
    stack = [root]
    while stack:
        cur = stack.pop()
        if cur.type in _CALL_TYPES:
            cs = _parse_call_node(cur, src)
            if cs is not None:
                key = (cs.raw_name, cs.receiver, cs.attr_name)
                if key not in seen:
                    seen.add(key)
                    calls.append(cs)
        for ch in cur.children:
            if ch.type not in _CLASS_TYPES:
                stack.append(ch)
    return calls


def _parse_call_node(node: Any, src: bytes) -> CallSite | None:
    if node.type == "method_invocation":
        name_n = node.child_by_field_name("name")
        obj_n = node.child_by_field_name("object")
        if name_n is not None:
            attr = _text(name_n, src).strip()
            if obj_n is not None:
                recv_raw = _text(obj_n, src).strip()
                recv = "self" if recv_raw == "this" else recv_raw
                return CallSite(raw_name=f"{recv}.{attr}", receiver=recv, attr_name=attr)
            return CallSite(raw_name=attr)
    if node.type == "member_call_expression":
        name_n = node.child_by_field_name("name")
        obj_n = node.child_by_field_name("object")
        if name_n is not None:
            attr = _text(name_n, src).strip()
            recv_raw = _text(obj_n, src).strip() if obj_n is not None else ""
            recv = "self" if recv_raw in ("$this", "this") else recv_raw.lstrip("$")
            if recv:
                return CallSite(raw_name=f"{recv}.{attr}", receiver=recv, attr_name=attr)
            return CallSite(raw_name=attr)

    fn = node.child_by_field_name("function")
    if fn is None and node.children:
        fn = node.children[0]
    if fn is None:
        return None
    if fn.type in ("identifier", "name"):
        nm = _text(fn, src).strip()
        return CallSite(raw_name=nm) if nm else None
    if fn.type in (
        "member_access_expression",
        "field_expression",
        "selector_expression",
        "scoped_identifier",
    ):
        raw = _text(fn, src).strip().replace("->", ".").replace("::", ".")
        parts = [p.strip() for p in raw.split(".") if p.strip()]
        if len(parts) >= 2:
            recv = "self" if parts[-2] in ("this", "self", "$this") else parts[-2]
            attr = parts[-1]
            return CallSite(raw_name=f"{recv}.{attr}", receiver=recv, attr_name=attr)
        if parts:
            return CallSite(raw_name=parts[-1])
    return None


def _go_receiver_type(node: Any, src: bytes) -> str | None:
    recv = node.child_by_field_name("receiver")
    if recv is None:
        return None
    stack = [recv]
    while stack:
        cur = stack.pop()
        if cur.type == "type_identifier":
            return _text(cur, src).strip()
        stack.extend(cur.children)
    return None


class PolyglotTreeSitterParser(BaseCodeParser):
    """Multi-language tree-sitter parser for Java, C#, C, C++, Go, Rust, and PHP."""

    def __init__(self) -> None:
        self._parsers = _load_parsers()

    @property
    def extensions(self) -> tuple[str, ...]:
        return tuple(ext for ext, lang in _EXT_TO_LANG.items() if lang in self._parsers)

    def parse_file(self, path: Path, root: Path | None = None) -> ParsedFile | None:
        ext = path.suffix.lower()
        lang = _EXT_TO_LANG.get(ext)
        if not lang or lang not in self._parsers:
            return None
        try:
            if path.stat().st_size > MAX_POLYGLOT_FILE_BYTES:
                return None
            raw_text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            logger.warning("Could not read UTF-8 %s file %s: %s", lang, path, exc)
            return None

        src = raw_text.encode("utf-8")
        sha256 = hashlib.sha256(src).hexdigest()
        rel_path = (
            path.resolve().relative_to(root.resolve()).as_posix()
            if root is not None
            else path.name
        )

        tree = self._parsers[lang].parse(src)
        entities: list[CodeEntity] = []
        seen_ids: set[str] = set()

        def _add_entity(ent: CodeEntity) -> None:
            if ent.id not in seen_ids:
                seen_ids.add(ent.id)
                entities.append(ent)

        def _walk(node: Any, parent_class: str | None = None) -> None:
            ntype = node.type

            # Rust `impl Foo { fn bar() {} }`
            if lang == "rust" and ntype == "impl_item":
                type_n = node.child_by_field_name("type")
                impl_cls = _text(type_n, src).strip() if type_n is not None else None
                for ch in node.children:
                    _walk(ch, parent_class=impl_cls)
                return

            # Go `type User struct { ... }`
            if lang == "go" and ntype == "type_spec":
                cname = _find_identifier(node, src)
                if cname:
                    code = _text(node, src)
                    _add_entity(
                        CodeEntity(
                            id=f"{rel_path}::{cname}",
                            name=cname,
                            qualified_name=cname,
                            entity_type="class",
                            file_path=rel_path,
                            lineno=int(node.start_point[0]) + 1,
                            end_lineno=int(node.end_point[0]) + 1,
                            code=code[:1200],
                        )
                    )
                return

            if ntype in _CLASS_TYPES and ntype != "type_spec":
                cname = _find_identifier(node, src)
                if cname:
                    bases = _extract_bases(node, src)
                    body_lines = _text(node, src).splitlines()
                    skeleton = "\n".join(body_lines[:24])
                    _add_entity(
                        CodeEntity(
                            id=f"{rel_path}::{cname}",
                            name=cname,
                            qualified_name=cname,
                            entity_type="class",
                            file_path=rel_path,
                            bases=bases,
                            lineno=int(node.start_point[0]) + 1,
                            end_lineno=int(node.end_point[0]) + 1,
                            code=skeleton,
                        )
                    )
                    for ch in node.children:
                        _walk(ch, parent_class=cname)
                    return

            if ntype in _METHOD_TYPES:
                fname = _find_identifier(node, src)
                if fname:
                    eff_parent = parent_class
                    if lang == "go" and ntype == "method_declaration":
                        eff_parent = _go_receiver_type(node, src) or parent_class
                    qname = f"{eff_parent}.{fname}" if eff_parent else fname
                    etype = "method" if eff_parent else "function"
                    _add_entity(
                        CodeEntity(
                            id=f"{rel_path}::{qname}",
                            name=fname,
                            qualified_name=qname,
                            entity_type=etype,
                            file_path=rel_path,
                            parent_class=eff_parent,
                            calls=_extract_calls(node, src),
                            lineno=int(node.start_point[0]) + 1,
                            end_lineno=int(node.end_point[0]) + 1,
                            code=_text(node, src)[:3500],
                        )
                    )
                return

            for ch in node.children:
                _walk(ch, parent_class=parent_class)

        _walk(tree.root_node, parent_class=None)
        return ParsedFile(file_path=rel_path, sha256=sha256, imports={}, entities=entities)
