from __future__ import annotations

import hashlib
import logging
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from graphrag_analyzer.models import CallSite, CodeEntity, ParsedFile
from graphrag_analyzer.parsers.base import BaseCodeParser

logger = logging.getLogger(__name__)

MAX_DOC_BYTES = 2_000_000
MAX_PDF_BYTES = 12_000_000
MAX_PDF_PAGES = 60
_MD_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
_WIKI_LINK_RE = re.compile(r"\[\[([^\]|#]+)")
_MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#]+?)(?:\.(?:md|txt|rst|docx))?\)")


def _slug_symbol(text: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9А-Яа-яЁёІіЇїЄє_]+", "_", text.strip()).strip("_")
    return clean[:48] or "Section"


def _extract_doc_links(text: str) -> list[CallSite]:
    calls: list[CallSite] = []
    seen: set[str] = set()
    for match in _WIKI_LINK_RE.findall(text):
        sym = _slug_symbol(Path(match.strip()).stem)
        if sym and sym not in seen:
            seen.add(sym)
            calls.append(CallSite(raw_name=sym))
    for match in _MD_LINK_RE.findall(text):
        raw = match.strip()
        if raw.startswith(("http://", "https://", "mailto:")):
            continue
        sym = _slug_symbol(Path(raw).stem)
        if sym and sym not in seen:
            seen.add(sym)
            calls.append(CallSite(raw_name=sym))
    return calls


def _read_docx_text(path: Path) -> str:
    """Extract clean text from a .docx archive using Python stdlib only."""
    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            return ""
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for p in root.iter():
        if p.tag.endswith("}p"):
            chunks = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
            line = "".join(chunks).strip()
            if line:
                paragraphs.append(line)
    return "\n\n".join(paragraphs)


def _read_pdf_text(path: Path) -> str:
    """Extract clean text from a .pdf file using pypdf (capped at MAX_PDF_PAGES)."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        return ""
    chunks: list[str] = []
    for idx, page in enumerate(reader.pages[:MAX_PDF_PAGES], start=1):
        txt = (page.extract_text() or "").strip()
        if txt:
            chunks.append(f"## Page {idx}\n{txt}")
    return "\n\n".join(chunks)


class DocumentKnowledgeParser(BaseCodeParser):
    """Parses Markdown, TXT, RST, DOCX, and PDF folders into a Knowledge Graph of documents & sections."""

    @property
    def extensions(self) -> tuple[str, ...]:
        return (".md", ".txt", ".rst", ".docx", ".pdf")

    def parse_file(self, path: Path, root: Path | None = None) -> ParsedFile | None:
        ext = path.suffix.lower()
        if ext not in self.extensions:
            return None
        try:
            max_sz = MAX_PDF_BYTES if ext == ".pdf" else MAX_DOC_BYTES
            if path.stat().st_size > max_sz:
                return None
            if ext == ".docx":
                raw_text = _read_docx_text(path)
                sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
            elif ext == ".pdf":
                raw_text = _read_pdf_text(path)
                sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
            else:
                raw_bytes = path.read_bytes()
                raw_text = raw_bytes.decode("utf-8")
                sha256 = hashlib.sha256(raw_bytes).hexdigest()
        except (OSError, UnicodeDecodeError, zipfile.BadZipFile, ET.ParseError, Exception) as exc:
            logger.warning("Could not parse document %s: %s", path, exc)
            return None

        if not raw_text.strip():
            return None

        rel_path = (
            path.resolve().relative_to(root.resolve()).as_posix()
            if root is not None
            else path.name
        )
        doc_sym = _slug_symbol(path.stem)
        lines = raw_text.splitlines()

        sections: list[tuple[str, int, int, str]] = []
        cur_title = ""
        cur_start = 1
        cur_buf: list[str] = []

        for idx, line in enumerate(lines, start=1):
            m = _MD_HEADING_RE.match(line)
            if m:
                if cur_buf and cur_title:
                    sections.append((cur_title, cur_start, idx - 1, "\n".join(cur_buf).strip()))
                cur_title = m.group(2).strip()
                cur_start = idx
                cur_buf = [line]
            else:
                cur_buf.append(line)

        if cur_title and cur_buf:
            sections.append((cur_title, cur_start, len(lines), "\n".join(cur_buf).strip()))

        # Fallback for plain .txt / .docx without Markdown headings: split into logical chunks
        if not sections:
            paragraphs = [p.strip() for p in re.split(r"\n\s*\n", raw_text) if p.strip()]
            for s_idx, para in enumerate(paragraphs[:12], start=1):
                first_line = para.splitlines()[0].strip()[:60]
                sections.append((first_line or f"Section_{s_idx}", s_idx, s_idx, para))

        sec_summaries = [f"- {t}" for t, _, _, _ in sections[:20]]
        doc_skeleton = f"# Document: {path.name}\n" + "\n".join(sec_summaries)

        entities: list[CodeEntity] = [
            CodeEntity(
                id=f"{rel_path}::{doc_sym}",
                name=doc_sym,
                qualified_name=doc_sym,
                entity_type="class",
                file_path=rel_path,
                calls=_extract_doc_links(raw_text),
                lineno=1,
                end_lineno=max(1, len(lines)),
                code=doc_skeleton,
            )
        ]

        seen_sec_ids: set[str] = set()
        for idx, (stitle, start_ln, end_ln, body) in enumerate(sections[:20], start=1):
            sec_sym = _slug_symbol(stitle)
            if sec_sym in seen_sec_ids:
                sec_sym = f"{sec_sym}_{idx}"
            seen_sec_ids.add(sec_sym)
            entities.append(
                CodeEntity(
                    id=f"{rel_path}::{doc_sym}.{sec_sym}",
                    name=sec_sym,
                    qualified_name=f"{doc_sym}.{sec_sym}",
                    entity_type="method",
                    file_path=rel_path,
                    parent_class=doc_sym,
                    calls=_extract_doc_links(body),
                    lineno=start_ln,
                    end_lineno=end_ln,
                    code=body[:3000],
                )
            )

        return ParsedFile(file_path=rel_path, sha256=sha256, imports={}, entities=entities)
