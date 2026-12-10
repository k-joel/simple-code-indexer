"""Reader-side sidecar session: connect, register, heartbeat, respawn."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
import uuid
from multiprocessing.connection import Client
from multiprocessing.context import AuthenticationError
from pathlib import Path
from typing import Any

from simple_code_indexer import parent_watch, workspace_lock
from simple_code_indexer.config import Settings, normalize_workspace_path
from simple_code_indexer.sidecar import paths, protocol

logger = logging.getLogger("simple_code_indexer.sidecar")

ATTACH_TIMEOUT_S = 3.0
RECONNECT_INTERVAL_S = 5.0
REQUEST_TIMEOUT_S = 3.0
_SPAWN_COOLDOWN_S = 2.0
_MAX_SPAWN_COOLDOWN_S = 30.0
_SPAWN_CLAIM_MAX_AGE_S = 600.0

# Windows process creation flags; harmless constants on other platforms.
_CREATE_NO_WINDOW = 0x08000000
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_BREAKAWAY_FROM_JOB = 0x01000000


def _daemon_command(workspace_root: Path, index_db: Path | None = None) -> list[str]:
    """Argv for the detached daemon, skipping the Windows venv launcher.

    A venv's ``pythonw.exe`` is a redirector that re-executes the base
    interpreter and lives as long as its child, so launching the daemon through
    it keeps two OS processes alive per workspace. ``sys._base_executable`` is
    the real interpreter, and ``sys.path`` already resolves the venv's entries
    (the installed package comes from a ``.pth``), so the daemon can run there
    directly. Falls back to ``sys.executable`` when there is no distinct base.

    The workspace and index path are arguments, not environment variables: a
    child process is production, and production passes arguments (ADR-024).
    """
    arguments = ["--workspace", str(workspace_root)]
    if index_db is not None:
        arguments += ["--index-db", str(index_db)]
    base = getattr(sys, "_base_executable", "") if sys.platform == "win32" else ""
    if base and os.path.normcase(base) != os.path.normcase(sys.executable):
        entries = [str(Path(entry).resolve()) for entry in sys.path if entry]
        bootstrap = (
            f"import sys; sys.path[:0] = {entries!r}; "
            "from simple_code_indexer.sidecar.daemon import main; "
            "raise SystemExit(main())"
        )
        return [base, "-c", bootstrap, *arguments]
    return [sys.executable, "-m", "simple_code_indexer.sidecar.daemon", *arguments]


class ReaderSession:
    """One MCP server's registration with the workspace's sidecar writer."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.state_paths = paths.state_paths(settings)
        self.session_id = uuid.uuid4().hex
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._thread: threading.Thread | None = None
        self._conn: Any | None = None
        self._connected = False
        self._cached: dict[str, Any] | None = None
        self._cached_at: float | None = None
        self._children: list[subprocess.Popen[Any]] = []
        self._last_spawn_at = 0.0
        self._spawn_attempts = 0
        self._harness_pid, self._harness_name = self._harness_metadata()

    @property
    def connected(self) -> bool:
        return self._connected

    def _fresh_cached(self) -> dict[str, Any] | None:
        """Cached status until it expires (F-23): 3 heartbeat intervals.

        After expiry the caller falls back to local writer-state probing
        instead of reporting a long-dead daemon as healthy forever.
        """
        if self._cached is None or self._cached_at is None:
            return None
        if time.monotonic() - self._cached_at > max(
            10.0, 3.0 * self.settings.heartbeat_s
        ):
            return None
        return self._cached

    def cached_status(self) -> dict[str, Any] | None:
        return self._fresh_cached()

    def start(self) -> bool:
        """Try one bounded attach, then keep reconnecting in the background."""
        logger.info(
            "reader session %s: workspace=%s harness=%s(%s) mode=%s",
            self.session_id,
            self.settings.workspace_root,
            self._harness_name,
            self._harness_pid,
            self.settings.mode,
        )
        try:
            connected = self._ensure_connected(ATTACH_TIMEOUT_S)
        except Exception:
            logger.warning("sidecar attach failed; serving read-only", exc_info=True)
            connected = False
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._supervise, name="sidecar-session", daemon=True
            )
            self._thread.start()
        return connected

    def close(self) -> None:
        """Unregister and close the control connection; idempotent."""
        if self._closed.is_set():
            return
        self._closed.set()
        connection = self._conn
        if connection is not None:
            try:
                protocol.request(
                    connection,
                    {"type": protocol.UNREGISTER},
                    1.0,
                    self._lock,
                )
                logger.info("reader session %s unregistered", self.session_id)
            except (protocol.ProtocolError, OSError, EOFError):
                logger.debug("reader session %s could not unregister", self.session_id)
            try:
                connection.close()
            except OSError:
                pass
        self._conn = None
        self._connected = False
        if self._thread is not None:
            self._thread.join(2.0)
        logger.info("reader session %s closed", self.session_id)

    def status(self, timeout: float = REQUEST_TIMEOUT_S) -> dict[str, Any] | None:
        """Ask the daemon for its status; never blocks longer than `timeout`."""
        connection = self._conn
        if connection is None or self._closed.is_set():
            return self._fresh_cached()
        try:
            reply = protocol.request(
                connection, {"type": protocol.STATUS}, timeout, self._lock
            )
        except (protocol.ProtocolError, OSError, EOFError):
            self._disconnect()
            return self._fresh_cached()
        if reply.get("type") != protocol.STATUS:
            return self._fresh_cached()
        self._cached = reply
        self._cached_at = time.monotonic()
        return reply

    def _supervise(self) -> None:
        while not self._closed.is_set():
            if self._connected:
                if self._closed.wait(self.settings.heartbeat_s):
                    return
                try:
                    protocol.request(
                        self._conn,
                        {"type": protocol.HEARTBEAT},
                        REQUEST_TIMEOUT_S,
                        self._lock,
                    )
                except (protocol.ProtocolError, OSError, EOFError):
                    self._disconnect()
                continue
            if self._ensure_connected(1.0):
                continue
            self._closed.wait(RECONNECT_INTERVAL_S)

    def _ensure_connected(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while not self._closed.is_set() and time.monotonic() < deadline:
            if self._try_connect():
                return True
            self._spawn_if_needed()
            self._closed.wait(0.2)
        return False

    def _try_connect(self) -> bool:
        ready = paths.read_ready(self.settings)
        if ready is None:
            logger.debug("reader session %s: no sidecar ready file", self.session_id)
            return False
        if not self._pid_alive(ready["pid"], self._ready_create_time(ready)):
            logger.info(
                "reader session %s: stale sidecar pid %s; clearing discovery",
                self.session_id,
                ready["pid"],
            )
            self._clear_stale_ready(ready)
            return False
        token = paths.read_token(self.settings)
        if token is None:
            logger.debug("reader session %s: no sidecar token", self.session_id)
            return False
        try:
            connection = Client(ready["endpoint"], authkey=token.encode("ascii"))
        except (OSError, EOFError, AuthenticationError, ValueError):
            logger.debug(
                "reader session %s: cannot connect to %s",
                self.session_id,
                ready["endpoint"],
                exc_info=True,
            )
            return False
        try:
            hello = {
                "type": protocol.HELLO,
                "protocol": protocol.PROTOCOL_VERSION,
                "workspace": normalize_workspace_path(self.settings.workspace_root),
                "session_id": self.session_id,
                "server_pid": os.getpid(),
                "harness_pid": self._harness_pid,
                "harness_name": self._harness_name,
            }
            welcome = protocol.request(connection, hello, REQUEST_TIMEOUT_S, self._lock)
            if welcome.get("type") != protocol.WELCOME:
                raise protocol.ProtocolError("expected welcome")
            registered = protocol.request(
                connection, {"type": protocol.REGISTER}, REQUEST_TIMEOUT_S, self._lock
            )
            if registered.get("type") != protocol.REGISTERED:
                logger.info(
                    "reader session %s: registration refused (%s)",
                    self.session_id,
                    registered.get("code", "unknown"),
                )
                raise protocol.ProtocolError(
                    f"registration failed: {registered.get('code', 'unknown')}"
                )
        except (protocol.ProtocolError, OSError, EOFError):
            logger.debug(
                "reader session %s: handshake with the sidecar failed",
                self.session_id,
                exc_info=True,
            )
            try:
                connection.close()
            except OSError:
                pass
            return False
        self._conn = connection
        self._connected = True
        self._spawn_attempts = 0
        status = registered.get("status")
        if isinstance(status, dict):
            self._cached = status
            self._cached_at = time.monotonic()
        logger.info(
            "reader session %s registered with the sidecar writer "
            "(daemon=%s, endpoint=%s, sessions=%s)",
            self.session_id,
            ready["pid"],
            ready["endpoint"],
            registered.get("sessions"),
        )
        return True

    def _disconnect(self) -> None:
        connection, self._conn = self._conn, None
        self._connected = False
        if connection is not None:
            try:
                connection.close()
            except OSError:
                pass
        logger.info("sidecar connection lost; serving read-only until it returns")

    def _spawn_if_needed(self) -> None:
        now = time.monotonic()
        self._children = [child for child in self._children if child.poll() is None]
        if self._children:
            # The daemon we started is still starting (or running); a second
            # spawn would only race it for the lease and flash another window.
            return
        cooldown = min(
            _SPAWN_COOLDOWN_S * max(1, self._spawn_attempts), _MAX_SPAWN_COOLDOWN_S
        )
        if now - self._last_spawn_at < cooldown:
            return
        ready = paths.read_ready(self.settings)
        if ready is not None and self._pid_alive(
            ready["pid"], self._ready_create_time(ready)
        ):
            return
        # F-15: stale discovery is cleared only under the spawn lock below,
        # after re-reading it — never here, unlocked, from a stale snapshot.
        lock = workspace_lock.FileLock(self.state_paths.spawn_lock)
        try:
            acquired = lock.acquire()
        except OSError:
            logger.warning("cannot take the sidecar spawn lock", exc_info=True)
            return
        if not acquired:
            return
        try:
            ready = paths.read_ready(self.settings)
            if ready is not None and self._pid_alive(
                ready["pid"], self._ready_create_time(ready)
            ):
                return
            if ready is not None:
                self._clear_stale_ready(ready, locked=True)
                ready = paths.read_ready(self.settings)
                if ready is not None and self._pid_alive(
                    ready["pid"], self._ready_create_time(ready)
                ):
                    return
            if self._spawn_in_flight():
                return
            self._last_spawn_at = now
            self._spawn_attempts += 1
            process = self._spawn_daemon()
            if process is not None:
                try:
                    paths.write_spawn_claim(self.settings, pid=process.pid)
                except OSError:
                    logger.warning(
                        "cannot record the sidecar spawn claim", exc_info=True
                    )
        finally:
            lock.release()

    def _spawn_in_flight(self) -> bool:
        """True while a daemon spawned by another reader may still be starting.

        The ready file is only published after the daemon has taken the writer
        lease and opened its listener, so a peer that merely checks for it can
        still spawn a duplicate during startup. The spawn claim closes that
        window: it is written under the spawn lock before it is released.
        """
        claim = paths.read_spawn_claim(self.settings)
        if claim is None:
            return False
        if time.time() - claim["at"] > _SPAWN_CLAIM_MAX_AGE_S:
            paths.clear_spawn_claim(self.settings)
            return False
        if self._pid_alive(claim["pid"]):
            return True
        paths.clear_spawn_claim(self.settings)
        return False

    def _spawn_daemon(self) -> subprocess.Popen[Any] | None:
        root = self.settings.workspace_root.resolve()
        command = _daemon_command(root, self.settings.index_db_path.resolve())
        options: dict[str, Any] = {
            "cwd": str(root),
            "env": dict(os.environ),
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        try:
            if sys.platform == "win32":
                # CREATE_NO_WINDOW (not DETACHED_PROCESS): the venv python.exe
                # redirector spawns the real interpreter without creation flags,
                # so a detached redirector would let that child allocate a
                # visible console window for the daemon's whole lifetime.
                flags = _CREATE_NO_WINDOW | _CREATE_NEW_PROCESS_GROUP
                try:
                    process = subprocess.Popen(
                        command,
                        creationflags=flags | _CREATE_BREAKAWAY_FROM_JOB,
                        **options,
                    )
                except OSError:
                    process = subprocess.Popen(command, creationflags=flags, **options)
            else:
                process = subprocess.Popen(
                    command, start_new_session=True, close_fds=True, **options
                )
        except OSError:
            logger.warning("cannot spawn the sidecar writer", exc_info=True)
            return None
        self._children.append(process)
        threading.Thread(
            target=process.wait, name="sidecar-child-reaper", daemon=True
        ).start()
        logger.info("spawned sidecar writer pid=%d for %s", process.pid, root)
        return process

    def _harness_metadata(self) -> tuple[int | None, str | None]:
        try:
            harness = parent_watch.harness_process()
        except Exception:
            logger.debug("cannot resolve the harness process", exc_info=True)
            return None, None
        if harness is None:
            return None, None
        try:
            return harness.pid, harness.name
        finally:
            harness.close()

    @staticmethod
    def _ready_create_time(ready: dict[str, Any]) -> float | None:
        value = ready.get("create_time")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)

    @staticmethod
    def _pid_alive(pid: int, create_time: float | None = None) -> bool:
        try:
            return parent_watch.pid_alive(pid, create_time)
        except Exception:
            logger.debug("cannot check sidecar pid %d", pid, exc_info=True)
            return False

    def _clear_stale_ready(
        self, stale: dict[str, Any], *, locked: bool = False
    ) -> bool:
        """Clear discovery files only if they still hold `stale` (F-15).

        Taken under the spawn lock (unless the caller already holds it) and
        re-read + snapshot-compared, so a daemon that respawned and
        republished in the meantime never has its files truncated.
        """

        def clear_if_same() -> bool:
            current = paths.read_ready(self.settings)
            if current is None:
                return False
            if (
                current.get("pid") != stale.get("pid")
                or current.get("endpoint") != stale.get("endpoint")
                or self._ready_create_time(current) != self._ready_create_time(stale)
            ):
                return False
            paths.clear_ready(self.settings)
            paths.clear_token(self.settings)
            return True

        if locked:
            return clear_if_same()
        lock = workspace_lock.FileLock(self.state_paths.spawn_lock)
        try:
            acquired = lock.acquire()
        except OSError:
            logger.warning("cannot take the sidecar spawn lock", exc_info=True)
            return False
        if not acquired:
            return False
        try:
            return clear_if_same()
        finally:
            lock.release()
