import logging
import sqlite3
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import make_settings
from simple_code_indexer import db, embed, indexer, logging_setup, watcher
from simple_code_indexer.config import Settings
from simple_code_indexer.errors import EmbedError


@pytest.fixture(autouse=True)
def _no_embed_network(monkeypatch) -> None:
    """Watcher tests index lexically; embedding failure path is test_embed's job."""

    def _stub(settings, texts):
        raise EmbedError("stubbed out in unit tests")

    monkeypatch.setattr(embed, "embed_texts", _stub)


def _settings(workspace: Path, *, debounce_ms: int = 100) -> Settings:
    return make_settings(
        workspace,
        embed_model="Qwen3-Embedding-4B-Q6_K",
        embed_dim=2560,
        qdrant_collection="code_index_2560",
        sweep_seconds=3600.0,
        debounce_ms=debounce_ms,
    )


def _wait_for(predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def _drain_after_sentinel(handler, work_queue, tmp_path: Path) -> list:
    """Queue a valid sentinel event and drain everything it flushes past.

    Replaces fixed-sleep absence assertions (F-31): ignored events fired
    before the sentinel had the same debounce window to (wrongly) enqueue,
    so once the sentinel lands, anything else in the queue is a real leak.
    """
    from watchdog.events import FileCreatedEvent

    handler.on_created(FileCreatedEvent(str(tmp_path / "sentinel.cpp")))
    assert _wait_for(lambda: not work_queue.empty(), timeout=3.0)
    items = []
    while not work_queue.empty():
        items.append(work_queue.get_nowait())
    return items


def test_watcher_indexes_file_on_save(tmp_path: Path) -> None:
    """Index on save: create a file → found without a manual reindex."""
    settings = _settings(tmp_path)
    work_queue: indexer.WorkQueue = indexer.new_work_queue()
    writer = threading.Thread(
        target=indexer.writer_loop, args=(settings, work_queue), daemon=True
    )
    writer.start()
    observer = watcher.start_watcher(settings, work_queue)
    try:
        assert watcher.wait_until_ready(timeout=5.0)
        # ISS-7 regression guard: one watch => one emitter thread, not one per dir.
        assert len(observer.emitters) == 1
        assert next(iter(observer.emitters)).watch.is_recursive
        fresh = tmp_path / "fresh_symbol.cpp"
        fresh.write_text("int fresh_symbol_xyzzy() { return 1; }\n", encoding="utf-8")
        found = _wait_for(
            lambda: _symbol_in_index(settings, "fresh_symbol_xyzzy"), timeout=5.0
        )
        assert found, "file saved on disk was not indexed within 5 s"

        # No-op save is a no-op; content change re-indexes.
        fresh.write_text(
            "int fresh_symbol_xyzzy() { return 42; }  // v2\n", encoding="utf-8"
        )
        assert _wait_for(lambda: _chunk_contains(settings, "return 42"), 5.0)

        # Delete removes rows.
        fresh.unlink()
        assert _wait_for(
            lambda: not _symbol_in_index(settings, "fresh_symbol_xyzzy"), 5.0
        )
    finally:
        observer.stop()
        observer.join(timeout=2.0)


def test_debounce_collapses_event_burst(tmp_path: Path) -> None:
    settings = _settings(tmp_path, debounce_ms=150)
    work_queue: indexer.WorkQueue = indexer.new_work_queue()
    handler = watcher.build_handler(settings, work_queue)
    path = str(tmp_path / "burst.cpp")
    from watchdog.events import FileModifiedEvent

    for _ in range(6):
        handler.on_modified(FileModifiedEvent(path))
    assert work_queue.empty(), "event enqueued before the debounce window closed"
    assert _wait_for(lambda: not work_queue.empty(), timeout=2.0)
    # Sentinel with the same debounce: any duplicate burst item was due in
    # the same window and would already be queued alongside the sentinel.
    from watchdog.events import FileCreatedEvent

    handler.on_created(FileCreatedEvent(str(tmp_path / "sentinel.cpp")))
    assert _wait_for(lambda: work_queue.qsize() >= 2, timeout=2.0)
    items = []
    while not work_queue.empty():
        items.append(work_queue.get_nowait())
    assert [item.path.name for item in items if hasattr(item, "path")] == [
        "burst.cpp",
        "sentinel.cpp",
    ], "burst was not collapsed to one work item"


def test_distinct_path_burst_uses_one_scheduler_thread(tmp_path: Path) -> None:
    """F-04: 2,000 distinct paths must not spawn 2,000 Timer threads."""
    settings = _settings(tmp_path, debounce_ms=50)
    work_queue: indexer.WorkQueue = indexer.new_work_queue()
    handler = watcher.build_handler(settings, work_queue)
    from watchdog.events import FileModifiedEvent

    def schedulers() -> int:
        return sum(1 for t in threading.enumerate() if t.name == "watcher-scheduler")

    try:
        before = schedulers()
        for i in range(2000):
            handler.on_modified(FileModifiedEvent(str(tmp_path / f"f{i}.cpp")))
        assert schedulers() - before <= 1
        assert _wait_for(lambda: work_queue.qsize() >= 100, timeout=5.0)
    finally:
        handler.close()  # type: ignore[attr-defined]


def test_directory_move_and_delete_queue_a_sweep(tmp_path: Path) -> None:
    """F-05: directory moves/deletes queue SWEEP_REQUEST, not just a log."""
    settings = _settings(tmp_path)
    work_queue: indexer.WorkQueue = indexer.new_work_queue()
    handler = watcher.build_handler(settings, work_queue)
    from watchdog.events import DirDeletedEvent, DirMovedEvent

    src = tmp_path / "src"
    dest = tmp_path / "lib"
    src.mkdir()
    handler.on_moved(DirMovedEvent(str(src), str(dest)))
    handler.on_deleted(DirDeletedEvent(str(dest)))

    items = []
    while not work_queue.empty():
        items.append(work_queue.get_nowait())
    assert items.count(indexer.SWEEP_REQUEST) == 2


def test_queued_events_are_watcher_activity(tmp_path: Path) -> None:
    """The sweep backoff resets on real work, never on ignored events."""
    settings = _settings(tmp_path, debounce_ms=50)
    work_queue: indexer.WorkQueue = indexer.new_work_queue()
    handler = watcher.build_handler(settings, work_queue)
    from watchdog.events import FileCreatedEvent, FileModifiedEvent

    before = indexer.watcher_activity()
    handler.on_created(FileCreatedEvent(str(tmp_path / "activity.cpp")))
    assert _wait_for(lambda: indexer.watcher_activity() > before, timeout=2.0), (
        "a queued index event did not count as watcher activity"
    )
    while not work_queue.empty():  # drain the activity item before the negatives
        work_queue.get_nowait()

    ignored = indexer.watcher_activity()
    handler.on_created(FileCreatedEvent(str(tmp_path / "notes.md")))
    handler.on_modified(FileModifiedEvent(str(tmp_path / ".venv" / "x.py")))
    items = _drain_after_sentinel(handler, work_queue, tmp_path)
    assert [item.path.name for item in items if hasattr(item, "path")] == [
        "sentinel.cpp"
    ]
    assert indexer.watcher_activity() > ignored  # only the sentinel counted


def test_ignored_and_temp_events_are_dropped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    settings = _settings(tmp_path)
    work_queue: indexer.WorkQueue = indexer.new_work_queue()
    handler = watcher.build_handler(settings, work_queue)
    from watchdog.events import (
        DirCreatedEvent,
        FileCreatedEvent,
        FileDeletedEvent,
        FileModifiedEvent,
    )

    with caplog.at_level(logging.DEBUG, logger="simple_code_indexer.watcher"):
        caplog.clear()
        handler.on_created(FileCreatedEvent(str(tmp_path / "notes.md")))
        handler.on_created(FileCreatedEvent(str(tmp_path / ".#scratch.cpp")))
        handler.on_created(FileCreatedEvent(str(tmp_path / "lib.cpp.tmp")))
        handler.on_modified(FileModifiedEvent(str(tmp_path / ".venv" / "x.py")))
        handler.on_modified(
            FileModifiedEvent(str(tmp_path / ".simple-ci" / "index.db"))
        )
        handler.on_created(DirCreatedEvent(str(tmp_path / "node_modules")))
        handler.on_deleted(FileDeletedEvent(str(tmp_path / ".git" / "config")))
    items = _drain_after_sentinel(handler, work_queue, tmp_path)
    assert [item.path.name for item in items if hasattr(item, "path")] == [
        "sentinel.cpp"
    ]
    # Ignored dirs/files must be dropped before any event logging: a logged
    # event writes the active log file, which is itself watched (ISS-9 loop).
    assert [
        record
        for record in caplog.records
        if ".venv" in record.getMessage()
        or ".simple-ci" in record.getMessage()
        or "node_modules" in record.getMessage()
        or ".git" in record.getMessage()
    ] == []


def test_gitignored_events_are_dropped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / ".gitignore").write_text("artifacts/\n", encoding="utf-8")
    (tmp_path / "artifacts").mkdir()
    settings = _settings(tmp_path)
    work_queue: indexer.WorkQueue = indexer.new_work_queue()
    handler = watcher.build_handler(settings, work_queue)
    from watchdog.events import FileCreatedEvent

    with caplog.at_level(logging.DEBUG, logger="simple_code_indexer.watcher"):
        caplog.clear()
        handler.on_created(FileCreatedEvent(str(tmp_path / "artifacts" / "probe.py")))
        items = _drain_after_sentinel(handler, work_queue, tmp_path)
    assert [item.path.name for item in items if hasattr(item, "path")] == [
        "sentinel.cpp"
    ]
    # Only the sentinel's own lines may be logged; nothing for artifacts/.
    assert not [r for r in caplog.records if "artifacts" in r.getMessage()]


def test_a_nested_negation_cannot_queue_a_file_under_an_ignored_dir(
    tmp_path: Path,
) -> None:
    (tmp_path / ".gitignore").write_text("artifacts/\n", encoding="utf-8")
    (tmp_path / "artifacts" / "sub").mkdir(parents=True)
    (tmp_path / "artifacts" / "sub" / ".gitignore").write_text(
        "!keep.py\n", encoding="utf-8"
    )
    settings = _settings(tmp_path)
    work_queue: indexer.WorkQueue = indexer.new_work_queue()
    handler = watcher.build_handler(settings, work_queue)
    from watchdog.events import FileCreatedEvent

    handler.on_created(
        FileCreatedEvent(str(tmp_path / "artifacts" / "sub" / "keep.py"))
    )
    items = _drain_after_sentinel(handler, work_queue, tmp_path)
    assert [item.path.name for item in items if hasattr(item, "path")] == [
        "sentinel.cpp"
    ]


def test_idle_server_does_not_grow_its_own_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-9: the log write must never be observed, logged and re-triggered."""
    settings = replace(
        _settings(tmp_path), index_db_path=tmp_path / "state" / "index.db"
    )
    log_file = logging_setup.configure_file(settings)
    assert log_file is not None
    work_queue: indexer.WorkQueue = indexer.new_work_queue()
    observer = watcher.start_watcher(settings, work_queue)
    try:
        assert watcher.wait_until_ready(timeout=5.0)
        time.sleep(0.3)  # let the watcher-ready banner flush
        with caplog.at_level(logging.DEBUG, logger="simple_code_indexer.watcher"):
            logging.getLogger("simple_code_indexer.test").debug("idle-log probe")
            time.sleep(1.0)  # watchdog delivers the log write to the handler
            settled = log_file.stat().st_size
            time.sleep(1.5)  # a regressed loop writes again within ~0.4 s
            assert log_file.stat().st_size == settled, (
                "the watcher logged its own log write (ISS-9 regression)"
            )
            assert work_queue.empty()
        assert not [
            record
            for record in caplog.records
            if record.name == "simple_code_indexer.watcher"
            and log_file.name in record.getMessage()
        ]
    finally:
        observer.stop()
        observer.join(timeout=2.0)
        logging_setup.detach_file()


def test_gitignore_change_enqueues_sweep(tmp_path: Path) -> None:
    gitignore = tmp_path / ".gitignore"
    gitignore.write_text("artifacts/\n", encoding="utf-8")
    settings = _settings(tmp_path)
    work_queue: indexer.WorkQueue = indexer.new_work_queue()
    handler = watcher.build_handler(settings, work_queue)
    from watchdog.events import FileModifiedEvent

    handler.on_modified(FileModifiedEvent(str(gitignore)))
    assert work_queue.get_nowait() is indexer.SWEEP_REQUEST


def _symbol_in_index(settings: Settings, name: str) -> bool:
    if not settings.index_db_path.exists():
        return False
    try:
        with db.connect(settings.index_db_path, readonly=True) as conn:
            return bool(db.symbol_lookup(conn, name))
    except sqlite3.OperationalError:
        # The writer thread may not have created the schema yet; retry.
        return False


def _chunk_contains(settings: Settings, needle: str) -> bool:
    if not settings.index_db_path.exists():
        return False
    try:
        with db.connect(settings.index_db_path, readonly=True) as conn:
            return bool(db.fts_search(conn, needle, limit=5))
    except sqlite3.OperationalError:
        return False
