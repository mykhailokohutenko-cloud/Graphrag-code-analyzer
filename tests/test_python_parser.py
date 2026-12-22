from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from graphrag_analyzer.parsers.python_ast import PythonASTParser


class TestPythonASTParser(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = PythonASTParser()

    def test_class_skeleton_excludes_method_bodies(self) -> None:
        code = (
            'import os\n'
            'from pkg.utils import helper as h\n\n'
            'class Client(BaseClient):\n'
            '    """HTTP client."""\n'
            '    timeout: int = 30\n\n'
            '    def send(self, url: str) -> str:\n'
            '        secret_internal_body_marker = 12345\n'
            '        return self.close(url)\n\n'
            '    async def aclose(self) -> None:\n'
            '        async_body_marker = 999\n'
            '        await h()\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "client.py"
            p.write_text(code, encoding="utf-8")
            parsed = self.parser.parse_file(p, root=Path(tmp))

        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.file_path, "client.py")
        self.assertEqual(parsed.imports["os"], "os")
        self.assertEqual(parsed.imports["h"], "pkg.utils.helper")

        by_qname = {e.qualified_name: e for e in parsed.entities}
        self.assertIn("Client", by_qname)
        self.assertIn("Client.send", by_qname)
        self.assertIn("Client.aclose", by_qname)

        cls_ent = by_qname["Client"]
        self.assertEqual(cls_ent.entity_type, "class")
        self.assertEqual(cls_ent.bases, ["BaseClient"])
        self.assertIn("class Client(BaseClient):", cls_ent.code)
        self.assertIn("HTTP client.", cls_ent.code)
        self.assertIn("def send(self, url: str) -> str:", cls_ent.code)
        self.assertIn("async def aclose(self) -> None:", cls_ent.code)
        self.assertNotIn("secret_internal_body_marker", cls_ent.code)
        self.assertNotIn("async_body_marker", cls_ent.code)

        send_ent = by_qname["Client.send"]
        self.assertEqual(send_ent.entity_type, "method")
        self.assertEqual(send_ent.parent_class, "Client")
        self.assertIn("secret_internal_body_marker", send_ent.code)

    def test_async_and_nested_classes(self) -> None:
        code = (
            "class Outer:\n"
            "    class Inner:\n"
            "        async def run(self):\n"
            "            return super().start()\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "nested.py"
            p.write_text(code, encoding="utf-8")
            parsed = self.parser.parse_file(p, root=Path(tmp))

        assert parsed is not None
        by_qname = {e.qualified_name: e for e in parsed.entities}
        self.assertIn("Outer", by_qname)
        self.assertIn("Outer.Inner", by_qname)
        self.assertIn("Outer.Inner.run", by_qname)
        self.assertEqual(by_qname["Outer.Inner"].parent_class, "Outer")
        self.assertEqual(by_qname["Outer.Inner.run"].parent_class, "Outer.Inner")

    def test_extracts_structured_calls(self) -> None:
        code = (
            "def f(self, mod):\n"
            "    self.helper()\n"
            "    super().init()\n"
            "    mod.func()\n"
            "    bare_func()\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "calls.py"
            p.write_text(code, encoding="utf-8")
            parsed = self.parser.parse_file(p, root=Path(tmp))

        assert parsed is not None
        fn = parsed.entities[0]
        call_map = {c.raw_name: (c.receiver, c.attr_name) for c in fn.calls}
        self.assertEqual(call_map["self.helper"], ("self", "helper"))
        self.assertEqual(call_map["super().init"], ("super", "init"))
        self.assertEqual(call_map["mod.func"], ("mod", "func"))
        self.assertEqual(call_map["bare_func"], (None, "bare_func"))

    def test_skips_syntax_error_and_non_utf8_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_syntax = Path(tmp) / "broken.py"
            bad_syntax.write_text("def broken(:\n    pass\n", encoding="utf-8")
            bad_utf8 = Path(tmp) / "binary.py"
            bad_utf8.write_bytes(b"\xff\xfe\x00\x80def x(): pass")
            good = Path(tmp) / "ok.py"
            good.write_text("def ok():\n    return 1\n", encoding="utf-8")

            self.assertIsNone(self.parser.parse_file(bad_syntax, root=Path(tmp)))
            self.assertIsNone(self.parser.parse_file(bad_utf8, root=Path(tmp)))

            all_parsed = self.parser.parse_directory(Path(tmp))
            self.assertEqual(len(all_parsed), 1)
            self.assertEqual(all_parsed[0].file_path, "ok.py")


if __name__ == "__main__":
    unittest.main()
