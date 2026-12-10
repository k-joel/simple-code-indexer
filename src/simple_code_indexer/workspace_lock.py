"""Cross-process advisory lock: one index writer per workspace (ADR-003)."""

from __future__ import annotations

from pathlib import Path

import filelock


class FileLock:
    """Non-blocking exclusive lease on an arbitrary lock file.

    The OS lock lives on the open handle, so a killed process never leaves a
    stale lock behind: the file stays, the lease does not. ``filelock`` is
    configured to keep that file (``preserve_lock_file``), because deleting it
    on release would let two writers lock different inodes of the same path.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        # is_singleton=False: two instances for one path must contend, not
        # share one object (the process-global default would hand the second
        # caller the first caller's lock).
        self._lock = filelock.FileLock(
            path, is_singleton=False, preserve_lock_file=True
        )
        self._held = False

    def acquire(self) -> bool:
        """Take the lock; False when another live process already owns it."""
        if self._held:
            return True
        self._path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._lock.acquire(timeout=0, blocking=False)
        except filelock.Timeout:
            return False
        self._held = True
        return True

    def release(self) -> None:
        if not self._held:
            return
        # F-30: clear _held only after the underlying release succeeds, so a
        # failed release does not leave this instance believing it is free.
        self._lock.release()
        self._held = False


class WorkspaceLock(FileLock):
    """Exclusive writer lease on ``<index.db>.lock``."""

    def __init__(self, index_db_path: Path) -> None:
        super().__init__(index_db_path.with_name(index_db_path.name + ".lock"))
