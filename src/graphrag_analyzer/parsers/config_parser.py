from __future__ import annotations

import hashlib
import json
import re
import tomllib
from pathlib import Path

from graphrag_analyzer.models import CallSite, CodeEntity, ParsedFile
from graphrag_analyzer.parsers.base import BaseCodeParser

_COMPOSE_SERVICE_RE = re.compile(r"^  ([A-Za-z0-9_.-]+):\s*$")
_WORKFLOW_JOB_RE = re.compile(r"^  ([A-Za-z0-9_.-]+):\s*$")
_WORKFLOW_STEP_RE = re.compile(r"^\s*-\s+name:\s*(.+?)\s*$")
_DOCKER_CMD_RE = re.compile(r"^(FROM|EXPOSE|ENTRYPOINT|CMD)\s+(.+)$", re.IGNORECASE)


class ConfigInfraParser(BaseCodeParser):
    """Lightweight parser for Dockerfile, YAML (CI/Compose), pyproject.toml, and package.json."""

    @property
    def extensions(self) -> tuple[str, ...]:
        return (".yml", ".yaml", ".toml", ".json")

    def supports_path(self, path: Path) -> bool:
        name = path.name.lower()
        if name == "dockerfile" or name.startswith("dockerfile."):
            return True
        ext = path.suffix.lower()
        if ext in (".yml", ".yaml", ".toml"):
            return True
        if ext == ".json":
            return name in ("package.json", "tsconfig.json", "mcp.json")
        return False

    def parse_file(self, path: Path, root: Path | None = None) -> ParsedFile | None:
        if not self.supports_path(path):
            return None
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

        rel = str(path.relative_to(root) if root else path).replace("\\", "/")
        name = path.name.lower()
        entities: list[CodeEntity] = []

        if name == "dockerfile" or name.startswith("dockerfile."):
            entities.extend(self._parse_dockerfile(rel, text))
        elif path.suffix.lower() in (".yml", ".yaml"):
            entities.extend(self._parse_yaml(rel, text))
        elif path.suffix.lower() == ".toml":
            entities.extend(self._parse_toml(rel, text))
        elif name == "package.json":
            entities.extend(self._parse_package_json(rel, text))

        if not entities:
            entities.append(
                CodeEntity(
                    id=f"{rel}::{path.name}",
                    name=path.name,
                    qualified_name=f"config:{path.name}",
                    entity_type="function",
                    file_path=rel,
                    lineno=1,
                    end_lineno=max(1, len(text.splitlines())),
                    code=f"# Configuration file {rel}\n{text[:2000]}",
                )
            )
        sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return ParsedFile(file_path=rel, sha256=sha256, entities=entities)

    def _parse_dockerfile(self, rel: str, text: str) -> list[CodeEntity]:
        lines = text.splitlines()
        highlights = [ln.strip() for ln in lines if _DOCKER_CMD_RE.match(ln.strip())]
        summary = "# Docker: " + "; ".join(highlights[:5]) if highlights else "# Dockerfile"
        return [
            CodeEntity(
                id=f"{rel}::Dockerfile",
                name="Dockerfile",
                qualified_name=f"infra:{rel}",
                entity_type="class",
                file_path=rel,
                lineno=1,
                end_lineno=max(1, len(lines)),
                code=f"{summary}\n{text[:2500]}",
            )
        ]

    def _parse_yaml(self, rel: str, text: str) -> list[CodeEntity]:
        lines = text.splitlines()
        entities: list[CodeEntity] = []
        in_services = False
        in_jobs = False
        for idx, raw in enumerate(lines, start=1):
            stripped = raw.strip()
            if stripped == "services:":
                in_services, in_jobs = True, False
                continue
            if stripped == "jobs:":
                in_jobs, in_services = True, False
                continue
            if raw and not raw[0].isspace():
                in_services = False
                in_jobs = False

            if in_services:
                m = _COMPOSE_SERVICE_RE.match(raw)
                if m:
                    svc = m.group(1)
                    snippet = "\n".join(lines[idx - 1 : min(len(lines), idx + 15)])
                    entities.append(
                        CodeEntity(
                            id=f"{rel}::service:{svc}",
                            name=svc,
                            qualified_name=f"service:{svc}",
                            entity_type="class",
                            file_path=rel,
                            lineno=idx,
                            end_lineno=min(len(lines), idx + 15),
                            code=f"# Compose service '{svc}'\n{snippet}",
                        )
                    )
            elif in_jobs:
                m = _WORKFLOW_JOB_RE.match(raw)
                if m:
                    job = m.group(1)
                    snippet = "\n".join(lines[idx - 1 : min(len(lines), idx + 25)])
                    steps = [_WORKFLOW_STEP_RE.match(ln).group(1) for ln in snippet.splitlines() if _WORKFLOW_STEP_RE.match(ln)]
                    entities.append(
                        CodeEntity(
                            id=f"{rel}::job:{job}",
                            name=job,
                            qualified_name=f"ci_job:{job}",
                            entity_type="function",
                            file_path=rel,
                            lineno=idx,
                            end_lineno=min(len(lines), idx + 25),
                            code=f"# CI job '{job}' steps: {', '.join(steps[:5])}\n{snippet}",
                        )
                    )
        return entities

    def _parse_toml(self, rel: str, text: str) -> list[CodeEntity]:
        try:
            data = tomllib.loads(text)
        except Exception:
            return []
        entities: list[CodeEntity] = []
        proj = data.get("project") if isinstance(data, dict) else None
        if isinstance(proj, dict):
            pname = str(proj.get("name") or Path(rel).stem)
            scripts = proj.get("scripts") or {}
            calls = [CallSite(raw_name=str(v).split(":")[0].strip()) for v in scripts.values()] if isinstance(scripts, dict) else []
            deps = proj.get("dependencies") or []
            entities.append(
                CodeEntity(
                    id=f"{rel}::project:{pname}",
                    name=pname,
                    qualified_name=f"package:{pname}",
                    entity_type="class",
                    file_path=rel,
                    lineno=1,
                    end_lineno=max(1, len(text.splitlines())),
                    code=f"# Python package '{pname}' ({len(deps)} deps, {len(scripts)} scripts)\n{text[:2500]}",
                    calls=calls,
                )
            )
        return entities

    def _parse_package_json(self, rel: str, text: str) -> list[CodeEntity]:
        try:
            data = json.loads(text)
        except Exception:
            return []
        if not isinstance(data, dict):
            return []
        pname = str(data.get("name") or "package.json")
        scripts = data.get("scripts") or {}
        deps = data.get("dependencies") or {}
        return [
            CodeEntity(
                id=f"{rel}::package:{pname}",
                name=pname,
                qualified_name=f"npm:{pname}",
                entity_type="class",
                file_path=rel,
                lineno=1,
                end_lineno=max(1, len(text.splitlines())),
                code=f"// Node package '{pname}' ({len(deps)} deps, scripts: {', '.join(list(scripts.keys())[:6])})\n{text[:2500]}",
            )
        ]
