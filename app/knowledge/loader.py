from __future__ import annotations

import logging
import threading
from pathlib import Path

from app.knowledge.parsers import KnowledgeError, load_site_content
from app.models.content import SiteContent

logger = logging.getLogger(__name__)


class KnowledgeRepository:
    def __init__(self, knowledge_dir: Path) -> None:
        self._dir = Path(knowledge_dir)
        self._lock = threading.Lock()
        self._snapshot: SiteContent | None = None
        self._fingerprint: tuple[tuple[str, int, int], ...] | None = None
        self.last_reload_ok = True
        self._load(initial=True)

    @property
    def directory(self) -> Path:
        return self._dir

    @property
    def snapshot(self) -> SiteContent:
        if self._snapshot is None:
            raise RuntimeError("Knowledge repository has not been loaded")
        return self._snapshot

    def _compute_fingerprint(self) -> tuple[tuple[str, int, int], ...]:
        if not self._dir.is_dir():
            return ()
        entries: list[tuple[str, int, int]] = []
        for path in sorted(self._dir.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            entries.append((path.relative_to(self._dir).as_posix(), stat.st_size, stat.st_mtime_ns))
        return tuple(entries)

    def _load(self, *, initial: bool = False) -> SiteContent:
        fingerprint = self._compute_fingerprint()
        try:
            snapshot = load_site_content(self._dir)
        except Exception:
            self._fingerprint = fingerprint
            self.last_reload_ok = False
            if initial:
                raise
            logger.exception("Knowledge reload failed; keeping the last valid snapshot")
            return self._snapshot or load_site_content(self._dir)
        self._snapshot = snapshot
        self._fingerprint = fingerprint
        self.last_reload_ok = True
        logger.info(
            "Knowledge content loaded",
            extra={
                "event": "knowledge_loaded",
                "skills": len(snapshot.skills),
                "projects": len(snapshot.projects),
                "experience": len(snapshot.experience),
                "resume": bool(snapshot.resume),
                "photo": bool(snapshot.photo),
            },
        )
        return snapshot

    def get(self) -> SiteContent:
        current = self._compute_fingerprint()
        if current != self._fingerprint:
            with self._lock:
                if current != self._fingerprint:
                    self._load()
        return self.snapshot

    def reload(self) -> SiteContent:
        with self._lock:
            return self._load(initial=True)


__all__ = ["KnowledgeError", "KnowledgeRepository", "load_site_content"]
