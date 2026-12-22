from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass
from typing import Any

from graphrag_analyzer.graph.builder import build_graph
from graphrag_analyzer.parsers.multi import MultiLanguageParser
from graphrag_analyzer.providers.base import EmbeddingProvider
from graphrag_analyzer.retrieval.engine import _format_node_payload
from graphrag_analyzer.storage.sqlite_store import SQLiteIndexStore
from graphrag_analyzer.web.projects import ProjectRecord


@dataclass
class IndexJob:
    job_id: str
    project_id: str
    owner_id: str = ""
    status: str = "queued"  # queued | parsing | graph_ready | embedding | completed | failed
    phase: str = "В очереди"
    provider: str = ""
    model_key: str = ""
    total_files: int = 0
    total_nodes: int = 0
    total_edges: int = 0
    embedded_done: int = 0
    embedded_total: int = 0
    cached_embeddings: int = 0
    elapsed_sec: float = 0.0
    error: str = ""


class IndexJobManager:
    """Runs two-phase background indexing (Phase A: AST+Graph, Phase B: Embeddings) with SSE progress."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: dict[str, IndexJob] = {}
        self._latest_by_project: dict[str, str] = {}

    def start_job(
        self,
        project: ProjectRecord,
        provider: EmbeddingProvider,
        force: bool = False,
        batch_size: int = 16,
        parse_mode: str = "auto",
    ) -> IndexJob:
        job_id = f"job-{uuid.uuid4().hex[:10]}"
        provider_name = getattr(provider, "provider_name", provider.model_key.split(":", 1)[0])
        job = IndexJob(
            job_id=job_id,
            project_id=project.id,
            owner_id=project.owner_id,
            status="queued",
            phase="Подготовка к индексации",
            provider=provider_name,
            model_key=provider.model_key,
        )
        with self._lock:
            self._jobs[job_id] = job
            self._latest_by_project[project.id] = job_id

        worker = threading.Thread(
            target=self._run_job,
            args=(job_id, project, provider, force, max(1, batch_size), parse_mode),
            daemon=True,
            name=f"graphrag-{job_id}",
        )
        worker.start()
        return job

    def _update(self, job_id: str, **kwargs: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            for key, value in kwargs.items():
                setattr(job, key, value)

    def _run_job(
        self,
        job_id: str,
        project: ProjectRecord,
        provider: EmbeddingProvider,
        force: bool,
        batch_size: int,
        parse_mode: str = "auto",
    ) -> None:
        t0 = time.perf_counter()
        try:
            # Phase A: Parse AST + Build Graph + PageRank (fast, 1-5s)
            self._update(job_id, status="parsing", phase="Фаза A: парсинг кода и документов")
            parser = MultiLanguageParser(mode=parse_mode)
            parsed_files = parser.parse_directory(project.repo_dir)
            file_hashes = {pf.file_path: pf.sha256 for pf in parsed_files}
            graph = build_graph(parsed_files)

            store = SQLiteIndexStore(project.db_file)
            store.save_graph(graph, file_hashes)

            self._update(
                job_id,
                status="graph_ready",
                phase="Граф готов — вычисление эмбеддингов",
                total_files=len(parsed_files),
                total_nodes=graph.number_of_nodes(),
                total_edges=graph.number_of_edges(),
                elapsed_sec=round(time.perf_counter() - t0, 3),
            )

            # Phase B: Batched incremental embeddings with sha256 cache
            cached_hashes = {} if force else store.get_cached_hashes(provider.model_key)
            to_embed: list[tuple[str, str, str]] = []
            cached_hits = 0

            for nid, attrs in graph.nodes(data=True):
                node_str = str(nid)
                payload = _format_node_payload(node_str, dict(attrs))
                if not payload:
                    continue
                code_hash = str(attrs.get("code_hash", ""))
                if not force and cached_hashes.get(node_str) == code_hash:
                    cached_hits += 1
                    continue
                to_embed.append((node_str, code_hash, payload))

            total_embeddable = cached_hits + len(to_embed)
            self._update(
                job_id,
                status="embedding",
                phase=f"Фаза B: эмбеддинги ({cached_hits}/{total_embeddable})",
                embedded_done=cached_hits,
                embedded_total=total_embeddable,
                cached_embeddings=cached_hits,
                elapsed_sec=round(time.perf_counter() - t0, 3),
            )

            done_count = cached_hits
            # Local Ollama on CPU is much slower per text; smaller batches keep progress live and avoid timeouts
            effective_batch = min(batch_size, 4) if provider.model_key.startswith("ollama:") else max(1, batch_size)
            for start in range(0, len(to_embed), effective_batch):
                chunk = to_embed[start : start + effective_batch]
                texts = [item[2] for item in chunk]
                vectors = provider.embed(texts)
                upsert_items = [
                    (chunk[i][0], chunk[i][1], vectors[i])
                    for i in range(min(len(chunk), len(vectors)))
                ]
                store.upsert_embeddings(provider.model_key, upsert_items)
                done_count += len(upsert_items)
                self._update(
                    job_id,
                    phase=f"Фаза B: эмбеддинги ({done_count}/{total_embeddable})",
                    embedded_done=done_count,
                    elapsed_sec=round(time.perf_counter() - t0, 3),
                )

            provider_name = getattr(provider, "provider_name", provider.model_key.split(":", 1)[0])
            store.set_meta("last_indexed_at", f"{time.time():.0f}")
            store.set_meta("last_provider", provider_name)
            store.set_meta("last_model_key", provider.model_key)

            self._update(
                job_id,
                status="completed",
                phase="Индексация завершена",
                embedded_done=done_count,
                elapsed_sec=round(time.perf_counter() - t0, 3),
            )
        except Exception as exc:
            self._update(
                job_id,
                status="failed",
                phase="Ошибка индексации",
                error=str(exc),
                elapsed_sec=round(time.perf_counter() - t0, 3),
            )

    def get_job(self, job_id: str, owner_id: str | None = None) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.owner_id and owner_id is not None and job.owner_id != owner_id:
                return None
            return asdict(job)

    def latest_for_project(self, project_id: str) -> dict[str, Any] | None:
        with self._lock:
            jid = self._latest_by_project.get(project_id)
            if not jid:
                return None
            job = self._jobs.get(jid)
            return asdict(job) if job is not None else None

    async def stream_job(self, job_id: str) -> AsyncIterator[str]:
        last_sent: str | None = None
        while True:
            snapshot = self.get_job(job_id)
            if snapshot is None:
                payload = json.dumps({"status": "not_found", "job_id": job_id}, ensure_ascii=False)
                yield f"data: {payload}\n\n"
                return

            encoded = json.dumps(snapshot, ensure_ascii=False)
            if encoded != last_sent:
                yield f"data: {encoded}\n\n"
                last_sent = encoded

            if snapshot["status"] in ("completed", "failed"):
                return

            await asyncio.sleep(0.25)
