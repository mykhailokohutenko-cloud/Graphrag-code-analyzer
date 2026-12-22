from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path

from graphrag_analyzer.models import CallSite, CodeEntity, ParsedFile
from graphrag_analyzer.parsers.base import BaseCodeParser

logger = logging.getLogger(__name__)

MAX_SQL_BYTES = 1_500_000

_CREATE_TABLE_RE = re.compile(
    r"CREATE\s+(?:TEMP(?:ORARY)?\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:[\w`\"'\[\]]+\.)?[`\"'\[]?([A-Za-z_][A-Za-z0-9_]*)[`\"'\]]?\s*\((.*?)\)\s*;",
    re.IGNORECASE | re.DOTALL,
)
_REFERENCES_RE = re.compile(
    r"REFERENCES\s+(?:[\w`\"'\[\]]+\.)?[`\"'\[]?([A-Za-z_][A-Za-z0-9_]*)[`\"'\]]?",
    re.IGNORECASE,
)
_CREATE_VIEW_RE = re.compile(
    r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:VIEW|FUNCTION|PROCEDURE)\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:[\w`\"'\[\]]+\.)?[`\"'\[]?([A-Za-z_][A-Za-z0-9_]*)[`\"'\]]?",
    re.IGNORECASE,
)


class SQLSchemaParser(BaseCodeParser):
    """Parses .sql schema/migration files into table nodes, FK edges, and views/procedures."""

    @property
    def extensions(self) -> tuple[str, ...]:
        return (".sql",)

    def parse_file(self, path: Path, root: Path | None = None) -> ParsedFile | None:
        if path.suffix.lower() != ".sql":
            return None
        try:
            if path.stat().st_size > MAX_SQL_BYTES:
                return None
            raw_bytes = path.read_bytes()
            text = raw_bytes.decode("utf-8")
            sha256 = hashlib.sha256(raw_bytes).hexdigest()
        except (OSError, UnicodeDecodeError) as exc:
            logger.warning("Could not read SQL file %s: %s", path, exc)
            return None

        rel_path = (
            path.resolve().relative_to(root.resolve()).as_posix()
            if root is not None
            else path.name
        )
        entities: list[CodeEntity] = []
        seen: set[str] = set()

        for match in _CREATE_TABLE_RE.finditer(text):
            tname = match.group(1)
            body = match.group(2)
            start_ln = text[: match.start()].count("\n") + 1
            end_ln = text[: match.end()].count("\n") + 1
            fk_targets = [
                CallSite(raw_name=ref)
                for ref in dict.fromkeys(_REFERENCES_RE.findall(body))
                if ref.lower() != tname.lower()
            ]
            eid = f"{rel_path}::{tname}"
            if eid not in seen:
                seen.add(eid)
                entities.append(
                    CodeEntity(
                        id=eid,
                        name=tname,
                        qualified_name=tname,
                        entity_type="class",
                        file_path=rel_path,
                        calls=fk_targets,
                        lineno=start_ln,
                        end_lineno=end_ln,
                        code=match.group(0).strip()[:2500],
                    )
                )

        for match in _CREATE_VIEW_RE.finditer(text):
            vname = match.group(1)
            start_ln = text[: match.start()].count("\n") + 1
            eid = f"{rel_path}::{vname}"
            if eid not in seen:
                seen.add(eid)
                snippet = text[match.start() : match.start() + 600].split(";")[0].strip()
                entities.append(
                    CodeEntity(
                        id=eid,
                        name=vname,
                        qualified_name=vname,
                        entity_type="function",
                        file_path=rel_path,
                        lineno=start_ln,
                        end_lineno=start_ln + snippet.count("\n"),
                        code=snippet,
                    )
                )

        return ParsedFile(file_path=rel_path, sha256=sha256, imports={}, entities=entities)
