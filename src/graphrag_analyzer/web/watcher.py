from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from graphrag_analyzer.parsers.base import DEFAULT_EXCLUDE_DIRS


def _scan_py_mtimes(root: Path) -> dict[str, int]:
    """Snapshot relative paths and mtime_ns of all .py files under root."""
    snapshot: dict[str, int] = {}
    if not root.is_dir():
        return snapshot
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in DEFAULT_EXCLUDE_DIRS and not d.startswith(".")]
        for fname in filenames:
            if not fname.endswith(
                (
                    ".py",
                    ".js",
                    ".jsx",
                    ".mjs",
                    ".cjs",
                    ".ts",
                    ".tsx",
                    ".java",
                    ".cs",
                    ".c",
                    ".h",
                    ".cpp",
                    ".cc",
                    ".cxx",
                    ".hpp",
                    ".go",
                    ".rs",
                    ".php",
                    ".sql",
                    ".md",
                    ".txt",
                    ".rst",
                    ".docx",
                    ".pdf",
                )
            ):
                continue
            fpath = Path(dirpath) / fname
            try:
                snapshot[str(fpath)] = fpath.stat().st_mtime_ns
            except OSError:
                continue
    return snapshot


class LocalFileWatcher:
    """Zero-dependency polling watcher with debounce for local Python projects."""

    def __init__(
        self,
        on_change: Callable[[str], None],
        poll_interval: float = 1.0,
        debounce_sec: float = 2.5,
    ) -> None:
        self._on_change = on_change
        self._poll_interval = max(0.2, poll_interval)
        self._debounce_sec = max(0.5, debounce_sec)
        self._lock = threading.RLock()
        self._watched: dict[str, Path] = {}
        self._snapshots: dict[str, dict[str, int]] = {}
        self._dirty_since: dict[str, float] = {}
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def _ensure_started(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="graphrag-watcher")
        self._thread.start()

    def watch(self, project_id: str, repo_dir: Path) -> None:
        with self._lock:
            resolved = Path(repo_dir).resolve()
            self._watched[project_id] = resolved
            self._snapshots[project_id] = _scan_py_mtimes(resolved)
            self._dirty_since.pop(project_id, None)
            self._ensure_started()

    def unwatch(self, project_id: str) -> None:
        with self._lock:
            self._watched.pop(project_id, None)
            self._snapshots.pop(project_id, None)
            self._dirty_since.pop(project_id, None)

    def is_watching(self, project_id: str) -> bool:
        with self._lock:
            return project_id in self._watched

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _loop(self) -> None:
        while not self._stop_event.wait(self._poll_interval):
            to_trigger: list[str] = []
            now = time.monotonic()

            with self._lock:
                items = list(self._watched.items())

            for pid, repo_dir in items:
                current = _scan_py_mtimes(repo_dir)
                with self._lock:
                    if pid not in self._watched:
                        continue
                    prev = self._snapshots.get(pid, {})
                    if current != prev:
                        self._snapshots[pid] = current
                        self._dirty_since[pid] = now
                    elif pid in self._dirty_since and (now - self._dirty_since[pid]) >= self._debounce_sec:
                        self._dirty_since.pop(pid, None)
                        to_trigger.append(pid)

            for pid in to_trigger:
                with suppress(Exception):
                    # Keep watcher alive even if a reindex callback fails
                    self._on_change(pid)
