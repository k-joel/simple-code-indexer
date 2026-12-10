"""Writer runtime: the single per-workspace owner of the index.

Used by the embedded MCP server (``mode: embedded``) and by the sidecar daemon.
The runtime owns the workspace lease, the writer thread, the watcher, the sweep
timer, and the service probe. Shutdown always finalizes (persists vectors and
clears dirty flags) *before* releasing the lease.

Writer liveness is published once, as ``meta.writer_pid`` +
``meta.writer_started_at``; readers probe the pid rather than reading a
periodically refreshed row, so nothing here opens the index on a timer.
"""

from __future__ import annotations

import logging
import os
import queue
import sqlite3
import threading
import time
from datetime import UTC, datetime
from typing import Any

from watchdog.observers.api import BaseObserver

from simple_code_indexer import (
    db,
    indexer,
    parent_watch,
    services,
    vector_store,
    watcher,
    workspace_lock,
)
from simple_code_indexer.config import Settings, is_allowed
from simple_code_indexer.errors import VectorStoreUnavailable, WorkspaceBusy
from simple_code_indexer.languages import catalog
from simple_code_indexer.parse import detect_language
from simple_code_indexer.registry import start_prefetch_thread

logger = logging.getLogger(__name__)

# Long enough for an in-flight embedding request (EMBED_TIMEOUT_S default 15 s).
DRAIN_TIMEOUT_S = 30.0
# The probe is best-effort: the stop event ends its retries, so shutdown waits
# only for one in-flight HTTP attempt.
PROBE_JOIN_TIMEOUT_S = 2.0
_STOP_TICK_S = 0.5


class WriterRuntime:
    """Owns every writer component for one workspace, in one process."""

    def __init__(self, settings: Settings, *, started_at: float | None = None) -> None:
        self.settings = settings
        self._started_at = time.monotonic() if started_at is None else started_at
        self._started_at_iso = datetime.now(UTC).isoformat(timespec="seconds")
        self._lease = workspace_lock.WorkspaceLock(settings.index_db_path)
        self._stop = threading.Event()
        self._stopped = False
        self._started = False
        self._work_queue: indexer.WorkQueue | None = None
        self._writer_thread: threading.Thread | None = None
        self._sweep_thread: threading.Thread | None = None
        self._probe_thread: threading.Thread | None = None
        self._observer: BaseObserver | None = None

    @property
    def lease(self) -> workspace_lock.WorkspaceLock:
        return self._lease

    def start(self) -> None:
        """Acquire the writer lease and start every writer component."""
        if self._started:
            return
        if not self._lease.acquire():
            raise WorkspaceBusy(str(self.settings.index_db_path))
        logger.info("workspace lock acquired: %s", self.settings.index_db_path)
        self._started = True
        try:
            self._start_components()
        except BaseException:
            self.stop()
            raise

    def _start_components(self) -> None:
        settings = self.settings
        phase = time.monotonic()
        services.ensure_managed_services(settings)
        logger.info(
            "startup: managed services in %d ms (%s)",
            int((time.monotonic() - phase) * 1000),
            dict(services.LAST_STATE),
        )
        start_prefetch_thread()
        backend = vector_store.backend(settings)
        phase = time.monotonic()
        with db.connect(settings.index_db_path) as conn:
            db.ensure_schema_once(conn, settings.index_db_path)
            with conn:
                invalidated = db.ensure_index_identity(
                    conn,
                    backend=backend,
                    identity=vector_store.identity(settings),
                )
        logger.info(
            "startup: schema + identity in %d ms (backend=%s, invalidated=%s)",
            int((time.monotonic() - phase) * 1000),
            backend,
            invalidated,
        )
        _reconcile_language_catalog(settings)
        if invalidated:
            logger.warning(
                "vector store %s changed — index cleared for a full re-index",
                vector_store.describe(settings),
            )
            try:
                vector_store.reset(settings)
            except VectorStoreUnavailable:
                logger.warning("cannot reset the vector index", exc_info=True)
        phase = time.monotonic()
        try:
            vector_store.ensure_ready(settings)
            flagged = vector_store.reconcile(settings)
            if flagged:
                logger.info("%d chunk(s) flagged for re-embedding", flagged)
        except VectorStoreUnavailable:
            logger.warning("vector store unavailable at startup", exc_info=True)
        logger.info(
            "startup: vector store in %d ms (%s)",
            int((time.monotonic() - phase) * 1000),
            vector_store.describe(settings),
        )
        self._probe_thread = threading.Thread(
            target=_probe_services,
            args=(settings, self._stop),
            name="service-probe",
            daemon=True,
        )
        self._probe_thread.start()

        # Single writer owns all index writes; startup reconcile goes through it.
        work_queue = indexer.new_work_queue()
        self._work_queue = work_queue
        self._writer_thread = threading.Thread(
            target=indexer.writer_loop,
            args=(settings, work_queue, self._stop),
            name="index-writer",
            daemon=True,
        )
        self._writer_thread.start()
        # Symbol maps can improve without any file changing, and both the
        # sha256 and (mtime, size) checks would skip those files forever. Queued
        # before the sweep so the backfill re-parses once and the sweep then only
        # picks up files that genuinely changed.
        # Capture the sweep generation before queueing (ISS-004): a thread that
        # captures after the startup sweep completed would never queue periodic
        # sweeps, because the generation it compares against never advances.
        startup_generation = indexer.SWEEP_GENERATION
        if _symbol_maps_stale(settings):
            work_queue.put(indexer.SYMBOLS_REQUEST)
        work_queue.put(indexer.SWEEP_REQUEST)
        self._observer = watcher.start_watcher(settings, work_queue)
        logger.info("startup: watcher started")
        self._sweep_thread = threading.Thread(
            target=_periodic_sweep,
            args=(settings, work_queue, self._stop, startup_generation),
            name="sweep-timer",
            daemon=True,
        )
        self._sweep_thread.start()

        writer_meta = {
            db.WRITER_PID_KEY: str(os.getpid()),
            db.WRITER_STARTED_AT_KEY: self._started_at_iso,
        }
        create_time = parent_watch.process_create_time(os.getpid())
        if create_time is not None:
            writer_meta[db.WRITER_CREATE_TIME_KEY] = str(create_time)
        _set_writer_meta(settings, **writer_meta)
        logger.info("writer runtime ready (pid=%d)", os.getpid())

    def stop(self) -> None:
        """Stop writers, flush while the lease is held, then release the lease."""
        if self._stopped:
            return
        self._stopped = True
        logger.info("shutting down after %.1fs", time.monotonic() - self._started_at)
        try:
            watcher.stop_watcher(self._observer)
        except Exception:
            logger.warning("cannot stop the watcher cleanly", exc_info=True)
        self._stop.set()
        self._join(self._probe_thread, PROBE_JOIN_TIMEOUT_S)
        self._join(self._sweep_thread, 2.0)
        # F-06: the lease must never be released under a still-running
        # writer. Join unboundedly (in slices, logged) rather than timing
        # out into flush+release while the writer may still write.
        self._join_writer()
        _set_writer_meta(
            self.settings,
            **{db.WRITER_PID_KEY: "", db.WRITER_CREATE_TIME_KEY: ""},
        )
        try:
            vector_store.flush(self.settings)
            logger.info(
                "vector store flushed (%s)", vector_store.describe(self.settings)
            )
        except Exception:
            logger.warning("vector store flush failed at shutdown", exc_info=True)
        try:
            with db.connect(self.settings.index_db_path, readonly=True) as conn:
                logger.info("final index: %s", db.stats(conn))
        except Exception:
            logger.debug("cannot read the final index stats", exc_info=True)
        self._lease.release()
        logger.info("workspace lock released")

    def status(self) -> dict[str, Any]:
        stats = indexer.LAST_SWEEP_STATS
        alive = not self._stopped
        return {
            "role": "writer",
            "writer_pid": os.getpid() if alive else None,
            "writer_ok": alive,
            "writer_age_s": (time.monotonic() - self._started_at) if alive else None,
            "watcher_alive": watcher.is_alive(),
            "last_sweep": indexer.LAST_SWEEP,
            "ignored_dirs": stats.ignored_dirs if stats else 0,
            "ignored_files": stats.ignored_files if stats else 0,
            "vector_store_ok": vector_store.last_ok(self.settings),
            "vector_index_age_s": vector_index_age(self.settings),
            "services": dict(services.LAST_STATE),
            "started_at": self._started_at_iso,
        }

    @staticmethod
    def _join(thread: threading.Thread | None, timeout: float) -> None:
        if thread is None:
            return
        thread.join(timeout)
        if thread.is_alive():
            logger.warning("thread %s did not stop within %.0f s", thread.name, timeout)

    def _join_writer(self) -> None:
        """Join the writer thread; never give up while it may still write."""
        thread = self._writer_thread
        if thread is None:
            return
        thread.join(DRAIN_TIMEOUT_S)
        while thread.is_alive():
            logger.warning(
                "writer thread still running after %.0f s drain; "
                "holding the lease and continuing to join",
                DRAIN_TIMEOUT_S,
            )
            thread.join(5.0)


def _set_writer_meta(settings: Settings, **values: str) -> None:
    """Best-effort writer state row; a failure must never stop indexing."""
    try:
        with db.connect(settings.index_db_path) as conn, conn:
            for key, value in values.items():
                db.set_meta(conn, key, value)
    except sqlite3.Error:
        logger.debug("cannot update the writer state", exc_info=True)


def writer_state(settings: Settings) -> dict[str, Any]:
    """Writer liveness from `meta` (readers use this when no daemon is reachable).

    The rows are written once at startup, so liveness comes from probing the
    recorded pid instead of from a periodically refreshed heartbeat. A pid that
    no longer exists -- or was reused by another process -- reads as not alive.
    """
    result: dict[str, Any] = {
        "writer_pid": None,
        "writer_age_s": None,
        "writer_ok": False,
    }
    try:
        with db.try_connect_readonly(settings.index_db_path) as conn:
            if conn is None:
                return result
            pid = db.get_meta(conn, db.WRITER_PID_KEY)
            started_at = db.get_meta(conn, db.WRITER_STARTED_AT_KEY)
            create_time_raw = db.get_meta(conn, db.WRITER_CREATE_TIME_KEY)
    except sqlite3.Error:
        logger.debug("cannot read the writer state", exc_info=True)
        return result
    if pid:
        try:
            result["writer_pid"] = int(pid)
        except ValueError:
            result["writer_pid"] = None
    if started_at:
        try:
            started = datetime.fromisoformat(started_at)
            result["writer_age_s"] = max(0.0, time.time() - started.timestamp())
        except ValueError:
            result["writer_age_s"] = None
    create_time: float | None = None
    if create_time_raw:
        try:
            create_time = float(create_time_raw)
        except ValueError:
            create_time = None
    result["writer_ok"] = _pid_alive(result["writer_pid"], create_time)
    return result


def _pid_alive(pid: int | None, create_time: float | None = None) -> bool:
    """True when `pid` is the live process recorded at writer startup (F-15)."""
    if pid is None:
        return False
    return parent_watch.pid_alive(pid, create_time)


def vector_index_age(settings: Settings) -> float | None:
    """Age of the vector index view; each backend knows its own freshness."""
    return vector_store.vector_index_age_s(settings)


def _request_sweep(work_queue: indexer.WorkQueue, stop_event: threading.Event) -> bool:
    """Queue a sweep unless shutting down; bounded so stop cannot hang."""
    while not stop_event.is_set():
        try:
            work_queue.put(indexer.SWEEP_REQUEST, timeout=_STOP_TICK_S)
            return True
        except queue.Full:
            continue
    return False


def _periodic_sweep(
    settings: Settings,
    work_queue: indexer.WorkQueue,
    stop_event: threading.Event,
    initial_generation: int | None = None,
) -> None:
    """Request reconciliation sweeps on a schedule that backs off when idle."""
    if not settings.sweep_enabled:
        logger.info(
            "periodic sweep: off (watcher only); checking pending embeddings "
            "every %.0f s",
            indexer.DORMANT_POLL_S,
        )
        _dormant_sweep(settings, work_queue, stop_event, initial_generation)
        return
    base = settings.sweep_seconds
    logger.info(
        "periodic sweep: on (base %.0f s, backoff cap %.0f s)",
        base,
        indexer.SWEEP_BACKOFF_MAX_S,
    )
    delay = base
    events = indexer.watcher_activity()
    generation = (
        indexer.SWEEP_GENERATION if initial_generation is None else initial_generation
    )
    while not stop_event.is_set():
        if stop_event.wait(delay):
            return
        stats = indexer.LAST_SWEEP_STATS
        completed = indexer.SWEEP_GENERATION > generation
        changed = bool(
            completed
            and stats is not None
            and (stats.indexed or stats.removed or stats.errors)
        )
        # Back off when nothing happened: no watcher events or an empty sweep.
        idle = indexer.watcher_activity() == events or not changed
        delay = indexer.next_sweep_delay(base, delay, idle=idle)
        events = indexer.watcher_activity()
        # F-14: do not pile requests behind a sweep that has not run yet
        # (same guard as the dormant path). `generation` only advances when
        # a request is actually queued.
        if indexer.SWEEP_GENERATION <= generation:
            continue
        generation = indexer.SWEEP_GENERATION
        try:
            if _request_sweep(work_queue, stop_event):
                logger.debug("periodic sweep requested (next in %.0f s)", delay)
        except Exception:
            # Keep the timer alive: one bad request must not stop all sweeps.
            logger.exception("cannot request a periodic sweep")


def _dormant_sweep(
    settings: Settings,
    work_queue: indexer.WorkQueue,
    stop_event: threading.Event,
    initial_generation: int | None = None,
) -> None:
    """Disabled sweeps: run one only while embeddings are behind."""
    delay = indexer.DORMANT_POLL_S
    pending_before: int | None = None
    generation = (
        indexer.SWEEP_GENERATION if initial_generation is None else initial_generation
    )
    while not stop_event.is_set():
        if stop_event.wait(delay):
            return
        pending = indexer.pending_embedding_count(settings)
        if pending == 0:
            delay = indexer.DORMANT_POLL_S
            pending_before = None
            continue
        changed = pending_before is not None and pending != pending_before
        delay = indexer.next_sweep_delay(
            indexer.DORMANT_POLL_S, delay, idle=not changed
        )
        pending_before = pending
        # Do not pile requests behind a sweep that is still running.
        if indexer.SWEEP_GENERATION <= generation:
            continue
        generation = indexer.SWEEP_GENERATION
        try:
            if _request_sweep(work_queue, stop_event):
                logger.info(
                    "temporary sweep: %d pending embedding(s); next check in %.0f s",
                    pending,
                    delay,
                )
        except Exception:
            logger.exception("cannot request a temporary sweep")


def _symbol_maps_stale(settings: Settings) -> bool:
    """True when the index was built with an older symbol map.

    The stamp lives in `meta`; it is written by `indexer.backfill_symbols`, which
    the writer queue drives. A database that does not exist yet is not stale —
    the startup sweep indexes everything with the current map anyway. Files that
    failed their last re-parse are recorded separately and keep the backfill
    armed without un-stamping the version (ISS-003).
    """
    if not settings.index_db_path.exists():
        return False
    try:
        with db.connect(settings.index_db_path) as conn:
            stored = db.get_meta(conn, db.SYMBOL_MAP_VERSION_KEY)
            failed = db.symbol_backfill_failures(conn)
    except sqlite3.Error:
        logger.debug("cannot read symbol map version", exc_info=True)
        return False
    if failed:
        logger.info(
            "symbol maps: retrying %d file(s) whose last re-parse failed",
            len(failed),
        )
        return True
    if stored == catalog.SYMBOL_MAP_VERSION:
        return False
    logger.info(
        "symbol maps changed (%s -> %s): re-parsing indexed files for symbols",
        stored or "none",
        catalog.SYMBOL_MAP_VERSION,
    )
    return True


def _reconcile_language_catalog(settings: Settings) -> None:
    """Drop rows the catalog no longer covers after a catalog change.

    Language ids can change between catalog versions (``c_sharp`` → ``csharp``)
    and a previously indexed path can become a denied data format. Dropping those
    rows is enough: the startup sweep re-indexes a path that is no longer stored,
    so the file comes back under its current language id. No schema change and no
    full re-embed.
    """
    with db.connect(settings.index_db_path) as conn:
        stored_version = db.get_meta(conn, "language_catalog_version")
        if stored_version == catalog.VERSION:
            return
        rows = conn.execute("SELECT path, language FROM files").fetchall()
        stale: list[str] = []
        for row in rows:
            path = str(row["path"])
            candidate = settings.workspace_root / path
            if not is_allowed(settings, candidate) or (
                detect_language(candidate) != str(row["language"])
            ):
                stale.append(path)
        with conn:
            for path in stale:
                db.delete_file(conn, path)
            db.set_meta(conn, "language_catalog_version", catalog.VERSION)
    if stale:
        logger.info(
            "language catalog %s: dropping %d stale path(s) for re-index",
            catalog.VERSION,
            len(stale),
        )
        for path in stale:
            try:
                vector_store.delete_by_path(settings, path)
            except VectorStoreUnavailable:
                logger.warning("cannot drop vectors for %s", path, exc_info=True)
    else:
        logger.debug("language catalog %s: no stale paths", catalog.VERSION)


def _probe_services(settings: Settings, stop_event: threading.Event) -> None:
    """Warm vector store + embed endpoint off the serve path; feeds status flags.

    The owner's stop event gates every attempt, so a shutdown neither waits for
    the probe's retries nor lets its records outlive the runtime.
    """
    from simple_code_indexer import embed

    if stop_event.is_set():
        return
    try:
        vector_store.ensure_ready(settings)
        logger.info(
            "service probe: vector store ready (%s)", vector_store.describe(settings)
        )
    except Exception:
        logger.exception("vector store probe failed")
    if stop_event.is_set():
        return
    try:
        embed.embed_texts(settings, ["service probe"], stop_event=stop_event)
        logger.info(
            "service probe: embedding endpoint answered (%s)", settings.embed_base_url
        )
    except Exception:
        if not stop_event.is_set():
            logger.exception("embed probe failed")
