"""WriterRuntime: lease ownership, shutdown ordering, and idempotence."""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import make_settings
from simple_code_indexer import db, indexer, runtime, vector_store, watcher
from simple_code_indexer.config import Settings
from simple_code_indexer.errors import WorkspaceBusy
from simple_code_indexer.workspace_lock import WorkspaceLock


def _settings(workspace: Path) -> Settings:
    return make_settings(
        workspace,
        embed_base_url="http://127.0.0.1:9",
        embed_timeout_s=1.0,
        sweep_seconds=0.0,
        debounce_ms=100,
        vector_store="faiss",
        heartbeat_s=0.2,
    )


@pytest.fixture(autouse=True)
def _no_grammar_prefetch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIMPLE_CI_PREFETCH_GRAMMARS", "0")


def _start(settings: Settings) -> runtime.WriterRuntime:
    writer = runtime.WriterRuntime(settings)
    writer.start()
    return writer


def test_vector_index_age_delegates_to_the_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    monkeypatch.setattr(vector_store, "vector_index_age_s", lambda _s: 12.5)
    assert runtime.vector_index_age(settings) == 12.5


def test_start_acquires_the_lease_and_stop_releases_it(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    writer = _start(settings)
    try:
        other = WorkspaceLock(settings.index_db_path)
        assert other.acquire() is False
    finally:
        writer.stop()

    other = WorkspaceLock(settings.index_db_path)
    assert other.acquire() is True
    other.release()


def test_a_second_runtime_raises_workspace_busy(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    first = _start(settings)
    try:
        with pytest.raises(WorkspaceBusy):
            runtime.WriterRuntime(settings).start()
    finally:
        first.stop()


def test_stop_is_idempotent(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    writer = _start(settings)
    writer.stop()
    writer.stop()
    assert writer.status()["writer_ok"] is False


def test_stop_flushes_before_releasing_the_lease(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    seen: list[bool] = []

    def fake_flush(settings: Settings) -> None:
        probe = WorkspaceLock(settings.index_db_path)
        seen.append(probe.acquire())
        if seen[-1]:
            probe.release()

    def idle_writer(settings: Settings, queue, stop_event) -> None:
        stop_event.wait()

    monkeypatch.setattr(indexer, "writer_loop", idle_writer)
    monkeypatch.setattr(vector_store, "flush", fake_flush)

    writer = _start(settings)
    writer.stop()

    assert seen == [False], "flush must run while index.db.lock is still held"


def test_stop_holds_lease_while_writer_outlives_drain_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F-06: join timeout must never flush+release under a live writer."""
    settings = _settings(tmp_path)
    release_writer = threading.Event()

    def blocking_writer(settings: Settings, queue, stop_event) -> None:
        release_writer.wait(timeout=10.0)

    monkeypatch.setattr(indexer, "writer_loop", blocking_writer)
    monkeypatch.setattr(runtime, "DRAIN_TIMEOUT_S", 0.2)

    writer = _start(settings)
    held_at_release: list[bool] = []

    def releaser() -> None:
        # Runs while stop() is still joining past the drain timeout: the
        # lease must still be held at this point (F-06).
        held_at_release.append(writer._lease._held)
        release_writer.set()

    threading.Timer(1.0, releaser).start()
    writer.stop()  # same thread that started the runtime (filelock affinity)
    assert held_at_release == [True]
    other = WorkspaceLock(settings.index_db_path)
    assert other.acquire() is True
    other.release()


def test_periodic_sweep_does_not_queue_behind_a_running_sweep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F-14: no completed sweep since last request => no new request."""
    settings = replace(_settings(tmp_path), sweep_seconds=0.05)
    monkeypatch.setattr(indexer, "next_sweep_delay", lambda b, d, idle: 0.05)
    work_queue: indexer.WorkQueue = indexer.new_work_queue()
    stop_event = threading.Event()
    timer = threading.Thread(
        target=runtime._periodic_sweep,
        args=(settings, work_queue, stop_event),
        daemon=True,
    )
    timer.start()
    try:
        time.sleep(0.35)
        queued = work_queue.qsize()
        assert queued <= 1, f"redundant sweeps queued behind a running one: {queued}"
    finally:
        stop_event.set()
        timer.join(timeout=2.0)


def test_periodic_sweep_queues_when_startup_sweep_completed_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ISS-004: generation captured before the startup sweep was queued, so its
    completion (generation + 1) still counts and the first tick queues a sweep."""
    settings = replace(_settings(tmp_path), sweep_seconds=0.05)
    monkeypatch.setattr(indexer, "next_sweep_delay", lambda b, d, idle: 0.05)
    generation = indexer.SWEEP_GENERATION
    monkeypatch.setattr(indexer, "SWEEP_GENERATION", generation + 1)
    work_queue: indexer.WorkQueue = indexer.new_work_queue()
    stop_event = threading.Event()
    timer = threading.Thread(
        target=runtime._periodic_sweep,
        args=(settings, work_queue, stop_event, generation),
        daemon=True,
    )
    timer.start()
    try:
        time.sleep(0.35)
        assert work_queue.qsize() == 1
    finally:
        stop_event.set()
        timer.join(timeout=2.0)


def test_stop_order_is_logged_for_the_parent_watch_test(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    settings = _settings(tmp_path)
    caplog.set_level(logging.INFO, logger="simple_code_indexer")

    writer = _start(settings)
    watcher.wait_until_ready(5.0)
    writer.stop()

    messages = [record.getMessage() for record in caplog.records]
    shutdown = next(
        i for i, line in enumerate(messages) if "shutting down after" in line
    )
    released = next(
        i for i, line in enumerate(messages) if "workspace lock released" in line
    )
    assert shutdown < released
    assert not watcher.is_alive()


def test_stop_joins_the_service_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    order: list[str] = []

    def idle_probe(_settings: Settings, stop_event: threading.Event) -> None:
        stop_event.wait(5.0)
        order.append("probe")

    monkeypatch.setattr(runtime, "_probe_services", idle_probe)

    writer = _start(settings)
    writer.stop()
    order.append("stop-returned")

    assert order == ["probe", "stop-returned"]


def test_writer_state_is_written_once_and_then_clears(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    writer = _start(settings)
    with db.connect(settings.index_db_path) as conn:
        assert db.get_meta(conn, db.WRITER_PID_KEY) == str(os.getpid())
        assert db.get_meta(conn, db.WRITER_STARTED_AT_KEY)

    state = runtime.writer_state(settings)
    assert state["writer_pid"] == os.getpid()
    assert state["writer_ok"] is True
    assert state["writer_age_s"] is not None and state["writer_age_s"] >= 0.0

    writer.stop()
    with db.connect(settings.index_db_path) as conn:
        assert db.get_meta(conn, db.WRITER_PID_KEY) == ""

    state = runtime.writer_state(settings)
    assert state["writer_pid"] is None
    assert state["writer_ok"] is False


def test_writer_state_reports_a_dead_pid_as_not_ok(tmp_path: Path) -> None:
    """The pid row outliving the process must not read as a live writer."""
    settings = _settings(tmp_path)
    with db.connect(settings.index_db_path) as conn:
        db.ensure_schema(conn)
        with conn:
            db.set_meta(conn, db.WRITER_PID_KEY, "999999999")
            db.set_meta(conn, db.WRITER_STARTED_AT_KEY, "2026-01-01T00:00:00+00:00")

    state = runtime.writer_state(settings)

    assert state["writer_pid"] == 999999999
    assert state["writer_ok"] is False
    assert state["writer_age_s"] is not None and state["writer_age_s"] > 0.0
