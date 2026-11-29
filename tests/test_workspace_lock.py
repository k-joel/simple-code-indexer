from pathlib import Path

import pytest

from simple_code_indexer import server
from simple_code_indexer.workspace_lock import FileLock, WorkspaceLock


def test_file_lock_is_exclusive_until_released(tmp_path: Path) -> None:
    first = FileLock(tmp_path / "custom.lock")
    second = FileLock(tmp_path / "custom.lock")

    assert first.acquire() is True
    assert second.acquire() is False
    first.release()
    assert second.acquire() is True
    second.release()


def test_file_lock_acquire_is_idempotent_and_release_is_safe(tmp_path: Path) -> None:
    lock = FileLock(tmp_path / "custom.lock")
    lock.release()
    assert lock.acquire() is True
    assert lock.acquire() is True
    lock.release()
    lock.release()


def test_lock_is_exclusive_until_released(tmp_path: Path) -> None:
    first = WorkspaceLock(tmp_path / ".simple-ci" / "index.db")
    second = WorkspaceLock(tmp_path / ".simple-ci" / "index.db")

    assert first.acquire() is True
    assert (tmp_path / ".simple-ci" / "index.db.lock").exists()
    assert second.acquire() is False

    first.release()
    assert second.acquire() is True
    second.release()


def test_acquire_is_idempotent_and_release_is_safe(tmp_path: Path) -> None:
    lock = WorkspaceLock(tmp_path / "index.db")
    lock.release()
    assert lock.acquire() is True
    assert lock.acquire() is True
    lock.release()
    lock.release()


def test_the_lock_file_survives_release(tmp_path: Path) -> None:
    """The lease must never delete its own file: two writers would then be
    able to lock different inodes of the same path. `preserve_lock_file` is
    what guarantees this, so a dependency bump that drops it fails here."""
    path = tmp_path / "index.db.lock"
    lock = WorkspaceLock(tmp_path / "index.db")

    lock.acquire()
    lock.release()

    assert path.exists()


def test_server_refuses_a_second_writer(tmp_path: Path) -> None:
    first = server._acquire_workspace_lock(tmp_path / "index.db")
    try:
        with pytest.raises(SystemExit):
            server._acquire_workspace_lock(tmp_path / "index.db")
    finally:
        first.release()
