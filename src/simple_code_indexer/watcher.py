"""Filesystem watcher: one recursive watch on the workspace root, save events
→ debounced queue (never index in callback).

Watchdog maps `recursive=True` to a single `ReadDirectoryChangesW` with
`bWatchSubtree=TRUE` on Windows, so the whole tree is one emitter thread. The
old one-watch-per-directory schedule created one thread per directory (ISS-7:
3,227 threads on a Visual Studio workspace). Events under ignored paths
(`config.IGNORE_DIRS`, the active log file, and `.gitignore`) are dropped
silently before any event logging, so the watcher can never log its own log
writes; watchdog walks a newly created directory to synthesize sub-events, and
the reconciliation sweep (when enabled) or the next startup pass remains the
backstop for anything missed.
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
from pathlib import Path

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer
from watchdog.observers.api import BaseObserver

from simple_code_indexer import indexer, logging_setup
from simple_code_indexer.config import Settings, is_allowed, is_temp_name
from simple_code_indexer.ignore import GITIGNORE_NAME, IgnoreRules
from simple_code_indexer.indexer import (
    SWEEP_REQUEST,
    WorkItem,
    WorkQueue,
    relative_path,
)

logger = logging.getLogger(__name__)

_OBSERVER: BaseObserver | None = None
_HANDLER: FileSystemEventHandler | None = None
_READY = threading.Event()


def build_handler(settings: Settings, work_queue: WorkQueue) -> FileSystemEventHandler:
    debounce_s = settings.debounce_ms / 1000.0
    logger.debug("watcher: debounce %.0f ms", settings.debounce_ms)
    rules = IgnoreRules(settings.workspace_root)

    _log_cache: dict[str, Path] = {}

    def _resolved_log_file() -> Path | None:
        log_file = logging_setup.active_log_file()
        if log_file is None:
            return None
        key = str(log_file)
        cached = _log_cache.get(key)
        if cached is None:
            try:
                cached = log_file.resolve()
            except OSError:
                return None
            _log_cache[key] = cached
        return cached

    def is_log_file(path: Path) -> bool:
        """The active log file and its rotation siblings (never log those)."""
        log_file = _resolved_log_file()
        if log_file is None:
            return False
        try:
            resolved = path.resolve()
        except OSError:
            return False
        if resolved.parent != log_file.parent:
            return False
        name = os.path.normcase(resolved.name)
        target = os.path.normcase(log_file.name)
        return name == target or name.startswith(target + ".")

    def _classify(path: str, *, is_dir: bool = False) -> str | None:
        """The one rel-path/rule decision per event (F-16); None = excluded.

        Silent drop: outside the workspace, ignored dirs, log file, .gitignore.
        This runs before any event logging. Logging a path inside the workspace
        writes to the active log file (`embed.log`, `writer.log`, or `reader.log`),
        which is itself watched, so logging first would schedule another event
        forever (ISS-9).
        """
        p = Path(path)
        rel = relative_path(settings, p)
        if rel is None:
            return None
        if any(part in settings.ignore_dirs for part in rel.split("/")):
            return None
        if is_log_file(p):
            return None
        if rules.is_ignored(rel, is_dir=is_dir):
            return None
        return rel

    def excluded(path: str, *, is_dir: bool = False) -> bool:
        return _classify(path, is_dir=is_dir) is None

    def workspace_relative(path: str) -> str | None:
        rel = relative_path(settings, Path(path))
        if rel is None:
            logger.debug("watcher: ignoring %s (outside the workspace)", path)
            return None
        if any(part in settings.ignore_dirs for part in rel.split("/")):
            logger.debug("watcher: ignoring %s (ignored dir)", path)
            return None
        return rel

    def interesting(
        path: str, rel: str | None = None, *, prechecked: bool = False
    ) -> bool:
        p = Path(path)
        if not is_allowed(settings, p) or is_temp_name(p.name):
            logger.debug("watcher: ignoring %s (not allowlisted)", path)
            return False
        if prechecked:
            return True
        if rel is None:
            rel = workspace_relative(path)
        if rel is None:
            return False
        if rules.is_ignored(rel):
            logger.debug("watcher: ignoring %s (.gitignore)", path)
            return False
        return True

    def enqueue(item: WorkItem) -> None:
        try:
            work_queue.put_nowait(item)
        except queue.Full:
            # Writer is behind; a later sweep or the next startup pass covers it.
            logger.warning("work queue full, dropping %s", item.path)
        else:
            indexer.note_watcher_event()

    def gitignore_changed(path: str) -> bool:
        """Reload is implicit (mtime cache); queue a sweep for the index."""
        if Path(path).name != GITIGNORE_NAME:
            return False
        rel = workspace_relative(path)
        if rel is None:
            return False
        rules.invalidate()
        try:
            work_queue.put_nowait(SWEEP_REQUEST)
        except queue.Full:
            logger.warning("work queue full, dropping sweep for %s", rel)
        else:
            indexer.note_watcher_event()
            logger.debug("watcher: %s changed; queued a sweep", rel)
        return True

    def queue_sweep(reason: str) -> None:
        """Queue a reconciliation sweep (directory move/delete, F-05)."""
        try:
            work_queue.put_nowait(SWEEP_REQUEST)
        except queue.Full:
            logger.warning("work queue full, dropping sweep for %s", reason)
        else:
            indexer.note_watcher_event()
            logger.debug("watcher: %s; queued a sweep", reason)

    class Handler(FileSystemEventHandler):
        # One scheduler thread + deadline dict (F-04): a Timer per path is a
        # thread per path. Touched from the observer thread and the scheduler
        # thread; worst case of a missed deadline is one idempotent extra
        # index. The thread starts lazily on first schedule so handlers built
        # in tests that never schedule cost nothing.
        def __init__(self) -> None:
            super().__init__()
            self._pending: dict[str, float] = {}
            self._cond = threading.Condition()
            self._stopped = threading.Event()
            self._thread: threading.Thread | None = None

        def _ensure_thread(self) -> None:
            if self._thread is None and not self._stopped.is_set():
                self._thread = threading.Thread(
                    target=self._run_scheduler,
                    name="watcher-scheduler",
                    daemon=True,
                )
                self._thread.start()

        def _run_scheduler(self) -> None:
            while not self._stopped.is_set():
                with self._cond:
                    while not self._pending and not self._stopped.is_set():
                        self._cond.wait(timeout=0.5)
                    if self._stopped.is_set():
                        return
                    now = time.monotonic()
                    due = [p for p, d in self._pending.items() if d <= now]
                    if not due:
                        wait_s = max(0.0, min(self._pending.values()) - now)
                        self._cond.wait(timeout=wait_s)
                        continue
                    for path in due:
                        self._pending.pop(path, None)
                for path in due:
                    self._fire(path)

        def close(self) -> None:
            """Stop the scheduler thread; pending paths are dropped."""
            self._stopped.set()
            with self._cond:
                self._cond.notify_all()

        def _schedule_index(self, path: str, rel: str | None = None) -> None:
            if not interesting(path, rel, prechecked=rel is not None):
                return
            with self._cond:
                self._ensure_thread()
                self._pending[path] = time.monotonic() + debounce_s
                self._cond.notify_all()
            logger.debug("watcher: debounced %s", path)

        def _fire(self, path: str) -> None:
            enqueue(WorkItem(Path(path)))
            logger.debug("watcher: index queued for %s", path)

        def on_created(self, event: FileSystemEvent) -> None:
            path = str(event.src_path)
            rel = _classify(path, is_dir=event.is_directory)
            if rel is None:
                return
            if event.is_directory:
                # The recursive root watch already covers the new subtree.
                logger.debug("watcher: directory created %s", path)
                return
            logger.debug("watcher: file created %s", path)
            if not gitignore_changed(path):
                self._schedule_index(path, rel)

        def on_modified(self, event: FileSystemEvent) -> None:
            path = str(event.src_path)
            rel = _classify(path, is_dir=event.is_directory)
            if rel is None:
                return
            if not event.is_directory:
                logger.debug("watcher: file modified %s", path)
                if not gitignore_changed(path):
                    self._schedule_index(path, rel)

        def on_moved(self, event: FileSystemEvent) -> None:
            src = str(event.src_path)
            dest = str(event.dest_path)
            src_rel = _classify(src, is_dir=event.is_directory)
            dest_rel = _classify(dest, is_dir=event.is_directory)
            src_excluded = src_rel is None
            dest_excluded = dest_rel is None
            if src_excluded and dest_excluded:
                return
            if event.is_directory:
                logger.debug("watcher: directory moved %s -> %s", src, dest)
                queue_sweep(f"directory moved {src} -> {dest}")
                return
            logger.debug("watcher: file moved %s -> %s", src, dest)
            if not src_excluded and gitignore_changed(src):
                return
            if not dest_excluded and gitignore_changed(dest):
                return
            if not src_excluded and interesting(src, src_rel, prechecked=True):
                enqueue(WorkItem(Path(src), deleted=True))
            if not dest_excluded:
                self._schedule_index(dest, dest_rel)

        def on_deleted(self, event: FileSystemEvent) -> None:
            path = str(event.src_path)
            rel = _classify(path, is_dir=event.is_directory)
            if rel is None:
                return
            if event.is_directory:
                logger.debug("watcher: directory deleted %s", path)
                queue_sweep(f"directory deleted {path}")
                return
            if gitignore_changed(path):
                return
            if interesting(path, rel, prechecked=True):
                logger.debug("watcher: file deleted %s", path)
                enqueue(WorkItem(Path(path), deleted=True))

    return Handler()


def start_watcher(settings: Settings, work_queue: WorkQueue) -> BaseObserver:
    """Start a single recursive root watch on a daemon thread; returns without
    blocking serve."""
    global _OBSERVER, _HANDLER

    observer = Observer()
    handler = build_handler(settings, work_queue)
    _HANDLER = handler

    def _start() -> None:
        started = time.perf_counter()
        try:
            observer.schedule(handler, str(settings.workspace_root), recursive=True)
            observer.start()
            _READY.set()
            logger.info(
                "watcher ready: recursive watch on %s in %d ms",
                settings.workspace_root,
                int((time.perf_counter() - started) * 1000),
            )
        except Exception:
            logger.exception("watcher failed to start; sweeps continue")

    logger.info("watcher starting in %s", settings.workspace_root)

    _READY.clear()
    threading.Thread(target=_start, name="watcher", daemon=True).start()
    _OBSERVER = observer
    return observer


def wait_until_ready(timeout: float) -> bool:
    """Block until the observer has started (tests / diagnostics)."""
    return _READY.wait(timeout)


def stop_watcher(observer: BaseObserver | None = None, timeout: float = 5.0) -> None:
    """Stop the recursive watch and join its emitter thread; never raises."""
    global _OBSERVER, _HANDLER

    close = getattr(_HANDLER, "close", None)
    if close is not None:
        try:
            close()
        except Exception:
            logger.warning("watcher scheduler did not stop cleanly", exc_info=True)
    _HANDLER = None
    target = observer if observer is not None else _OBSERVER
    if target is not None:
        try:
            target.stop()
            target.join(timeout)
        except Exception:
            logger.warning("watcher did not stop cleanly", exc_info=True)
    if target is _OBSERVER:
        _OBSERVER = None
        _READY.clear()


def is_alive() -> bool:
    return _OBSERVER is not None and _OBSERVER.is_alive()
