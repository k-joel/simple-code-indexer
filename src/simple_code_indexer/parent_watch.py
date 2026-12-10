"""Exit when the harness that owns this MCP session is gone (ISS-3, ISS-10).

Some MCP clients keep the child's stdin open after their UI closes, so
``stdio_server`` never sees EOF and the server keeps sweeping forever. The
watchdog snapshots the harness process — the one that owns the stdio session —
and stops the serve loop as soon as it disappears.

Only the harness is watched. The launch plumbing between the harness and the
interpreter (``uv``/``uvx`` and the venv ``python.exe`` trampoline they spawn)
is skipped, and nothing above the harness is watched. A shell that sits *below*
the harness (harness -> ``cmd.exe`` -> launcher -> us, the VS Code extension's
``shell: true`` spawn) is a spawn shim and is crossed; a shell reached *above*
the harness is still a boundary and stops the walk. That matters for OpenCode:
the desktop UI starts ``opencode-cli serve --service`` once and later sessions
*reuse* that service as a sibling, so the UI is not an ancestor of a reused
service. Watching the harness keeps the server alive exactly as long as the
service that owns it, which is the accepted trade-off (ISS-10).

Processes that merely happened to start the harness (shells, terminal hosts,
``explorer.exe``) are deliberately not watched: closing a terminal must not
stop a detached session. Set ``SIMPLE_CI_PARENT_WATCH=0`` to disable the
watchdog entirely (debugging, tests of the serving loop).

Process inspection is psutil on every platform. One implementation replaces the
former Win32 Toolhelp + ``ps``/``/proc`` pair, PID reuse is detected by
``(pid, create_time)`` everywhere (Windows previously had no guard), and
executable images resolve on macOS, where ``/proc`` does not exist.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import psutil

logger = logging.getLogger("simple_code_indexer")

CHECK_INTERVAL_S = 2.0
_MAX_DEPTH = 8
_ENV_DISABLE = "SIMPLE_CI_PARENT_WATCH"

# Our own launch plumbing. `uv run` puts uv.exe above a venv `python.exe`
# trampoline, so the harness is normally two processes further up.
_LAUNCHER_NAMES = frozenset({"uv", "uv.exe", "uvx", "uvx.exe", "uvw", "uvw.exe"})
_PYTHON_NAMES = frozenset({"python", "python3", "pythonw", "py"})

# Shells are spawn shims, not harnesses. They stay in `_BOUNDARY_NAMES`, but
# the launch-chain walk crosses one while everything below it is our own
# plumbing (the harness spawned us through `cmd /c`).
if sys.platform == "win32":
    _SHELL_NAMES = frozenset({"cmd.exe", "powershell.exe", "pwsh.exe"})
else:
    _SHELL_NAMES = frozenset(
        {"sh", "bash", "zsh", "fish", "dash", "ksh", "tcsh", "csh"}
    )

if sys.platform == "win32":
    _BOUNDARY_NAMES = frozenset(
        {
            "system",
            "registry",
            "memcompression",
            "smss.exe",
            "csrss.exe",
            "wininit.exe",
            "winlogon.exe",
            "services.exe",
            "lsass.exe",
            "svchost.exe",
            "explorer.exe",
            "conhost.exe",
            "openconsole.exe",
            "windowsterminal.exe",
            "wt.exe",
            "cmd.exe",
            "powershell.exe",
            "pwsh.exe",
            "bash.exe",
            "sh.exe",
            "zsh.exe",
            "fish.exe",
            "mintty.exe",
            "wsl.exe",
            "wslhost.exe",
            "ubuntu.exe",
            "debian.exe",
            "kali.exe",
        }
    )
else:
    _BOUNDARY_NAMES = frozenset(
        {
            "init",
            "systemd",
            "launchd",
            "launchd_sim",
            "login",
            "sshd",
            "sh",
            "bash",
            "zsh",
            "fish",
            "dash",
            "ksh",
            "tcsh",
            "csh",
            "mintty",
            "xterm",
            "konsole",
            "gnome-terminal-",
            "alacritty",
            "kitty",
            "wezterm",
            "tmux",
            "screen",
            "systemd-logind",
        }
    )


class ProcessRef(Protocol):
    """A process the watchdog can poll and release."""

    pid: int
    name: str

    def alive(self) -> bool: ...

    def close(self) -> None: ...

    def describe(self) -> str: ...


@dataclass(slots=True)
class WatchedProcess:
    """A process snapshot; liveness is immune to PID reuse where psutil can tell."""

    pid: int
    name: str
    _process: psutil.Process | None = None

    def alive(self) -> bool:
        return _alive(self)

    def close(self) -> None:
        # psutil holds no OS handle between calls, so there is nothing to free.
        self._process = None

    def describe(self) -> str:
        return f"{self.pid} ({self.name})" if self.name else str(self.pid)


def _process_table() -> dict[int, tuple[int, str]]:
    """pid -> (parent pid, executable name) from one process scan."""
    table: dict[int, tuple[int, str]] = {}
    for process in psutil.process_iter(["ppid", "name"]):
        info = process.info
        ppid = info.get("ppid")
        name = info.get("name")
        if ppid is None or not name:
            continue
        table[process.pid] = (int(ppid), str(name))
    return table


def _alive(process: WatchedProcess) -> bool:
    """Live and not a zombie; a process we cannot query counts as gone.

    ``is_running()`` compares ``(pid, create_time)``, so a recycled pid reads as
    gone. It reports a zombie as running, which is why the status check is here.
    """
    if process._process is None:
        return False
    try:
        if not process._process.is_running():
            return False
        return process._process.status() != psutil.STATUS_ZOMBIE
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


def _executable_path(pid: int) -> str | None:
    """Executable image of one process, for install-directory detection."""
    try:
        return psutil.Process(pid).exe()
    except (psutil.Error, OSError):
        return None


def _basename(name: str) -> str:
    return name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].strip().lower()


def _is_boundary(name: str) -> bool:
    return _basename(name) in _BOUNDARY_NAMES


def _is_shell(name: str) -> bool:
    """`cmd.exe`/`sh` and friends: a spawn shim when below our plumbing."""
    return _basename(name) in _SHELL_NAMES


def _is_launcher(name: str) -> bool:
    """`uv` and friends: our own launch plumbing, never the harness."""
    return _basename(name) in _LAUNCHER_NAMES


def _is_python(name: str) -> bool:
    base = _basename(name).removesuffix(".exe")
    return base in _PYTHON_NAMES or base.startswith("python3.")


def _is_plumbing(name: str) -> bool:
    """Anything below the harness that only exists to launch or host us."""
    return _is_launcher(name) or _is_python(name) or _is_shell(name)


def _is_trampoline(pid: int) -> bool:
    """True for a venv `python` redirector (uv spawns one on Windows)."""
    path = _executable_path(pid)
    if path is None:
        return False
    return "\\scripts\\python" in path.replace("/", "\\").lower()


def process_create_time(pid: int) -> float | None:
    """psutil create_time for `pid` right now, or None when unavailable."""
    try:
        return psutil.Process(pid).create_time()
    except (psutil.Error, OSError):
        return None


def pid_alive(pid: int, create_time: float | None = None) -> bool:
    """Liveness for a bare pid, optionally pinned to a stored create_time.

    With `create_time`, a recycled pid (same number, different process)
    reads as dead — the check F-15 needs for daemon.json/writer meta,
    where no snapshot object survives between calls. Without it, this is
    the fresh-snapshot check (reused pids read as alive).
    """
    if create_time is None:
        watched = watch_process(pid)
        if watched is None:
            return False
        watched.close()
        return True
    try:
        proc = psutil.Process(pid)
        if not proc.is_running() or proc.status() == psutil.STATUS_ZOMBIE:
            return False
        return abs(proc.create_time() - create_time) <= 1.0
    except (psutil.Error, OSError):
        return False


def watch_process(pid: int, name: str = "") -> WatchedProcess | None:
    """Snapshot one process for liveness polling; None when already gone."""
    try:
        snapshot: psutil.Process | None = psutil.Process(pid)
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        snapshot = None
    process = WatchedProcess(pid, name, _process=snapshot)
    return process if process.alive() else None


def _walk(
    table: dict[int, tuple[int, str]], limit: int = _MAX_DEPTH
) -> Iterator[tuple[int, str]]:
    """Live ancestors, nearest first, bounded and cycle-safe; no boundary policy."""
    pid = os.getpid()
    seen = {pid}
    for _ in range(limit):
        entry = table.get(pid)
        if entry is None:
            break
        parent_pid = entry[0]
        if parent_pid <= 0 or parent_pid in seen:
            break
        parent = table.get(parent_pid)
        if parent is None:
            break
        yield parent_pid, parent[1]
        seen.add(parent_pid)
        pid = parent_pid


def _launch_chain(table: dict[int, tuple[int, str]]) -> list[tuple[int, str]]:
    """Live ancestors, nearest first, up to a shell/system root.

    A shell is crossed while everything below it is our own launch plumbing:
    the harness spawned us through `cmd /c` / `sh -c`, so the shell is a shim,
    not a stop (ISS-015). Any other boundary ends the chain as before. A python
    ancestor counts as plumbing (it may be the venv trampoline or a python
    harness), so the walk can extend above a python harness; the selected
    harness is unaffected because `harness_process` returns the nearest
    non-plumbing ancestor.
    """
    chain: list[tuple[int, str]] = []
    plumbing = True
    for pid, name in _walk(table):
        if _is_boundary(name) and not (plumbing and _is_shell(name)):
            break
        chain.append((pid, name))
        plumbing = plumbing and _is_plumbing(name)
    return chain


def ancestor_chain(
    table: dict[int, tuple[int, str]] | None = None, limit: int = _MAX_DEPTH
) -> list[tuple[int, str]]:
    """Every live ancestor, nearest first, ignoring launch-chain boundaries.

    Workspace discovery needs the raw chain: an IDE extension host sits *above*
    the spawn shell, which `_launch_chain` treats as a stop (ISS-014). The
    process table is injectable so the walk is unit-testable.
    """
    table = _process_table() if table is None else table
    return list(_walk(table, limit))


def ancestor_install_dirs(
    table: dict[int, tuple[int, str]] | None = None,
    executable: Callable[[int], str | None] = _executable_path,
) -> tuple[tuple[Path, str], ...]:
    """Directory holding each live ancestor's executable, nearest first.

    A harness that spawns stdio children without a cwd hands them its own
    installation directory as the process cwd. Workspace resolution compares the
    cwd against these directories to tell an editor install from a project. The
    name is the ancestor's process name, for the diagnostic.
    """
    table = _process_table() if table is None else table
    found: list[tuple[Path, str]] = []
    seen: set[Path] = set()
    for pid, name in _walk(table):
        image = executable(pid)
        if image is None:
            continue
        directory = Path(image).parent
        if directory in seen:
            continue
        seen.add(directory)
        found.append((directory, name))
    return tuple(found)


def harness_process(
    table: dict[int, tuple[int, str]] | None = None,
    watcher: Callable[[int, str], ProcessRef | None] = watch_process,
    trampoline: Callable[[int], bool] = _is_trampoline,
) -> ProcessRef | None:
    """Snapshot the one process that owns this MCP session, or None.

    Walks up past our own launch plumbing: `uv`/`uvx`, any venv `python.exe`
    trampoline (recognized by image path on Windows, or by sitting directly
    below a launcher), and a shell shim below the harness. The first remaining
    ancestor is the harness; nothing above it is watched (ISS-10).
    """
    table = _process_table() if table is None else table
    chain = _launch_chain(table)
    logger.debug(
        "harness lookup: chain=%s",
        ", ".join(f"{pid} ({name})" for pid, name in chain) or "none",
    )
    for index, (pid, name) in enumerate(chain):
        if _is_launcher(name) or _is_shell(name):
            continue
        parent_name = chain[index + 1][1] if index + 1 < len(chain) else ""
        if _is_python(name) and (_is_launcher(parent_name) or trampoline(pid)):
            continue  # venv trampoline, whichever process spawned it
        return watcher(pid, name)
    return None


def enabled() -> bool:
    value = os.environ.get(_ENV_DISABLE)
    if value is None:
        return True
    return value.strip().lower() not in {"0", "false", "no", "off"}


class ParentWatchdog:
    """Poll the harness process; ``wait`` returns when it is gone."""

    def __init__(
        self,
        interval_s: float = CHECK_INTERVAL_S,
        processes: Sequence[ProcessRef] | None = None,
    ) -> None:
        self._interval_s = interval_s
        if processes is None:
            harness = harness_process()
            self._processes: list[ProcessRef] = [harness] if harness is not None else []
        else:
            self._processes = list(processes)

    @property
    def processes(self) -> tuple[ProcessRef, ...]:
        return tuple(self._processes)

    def dead(self) -> ProcessRef | None:
        for process in self._processes:
            if not process.alive():
                return process
        return None

    async def wait(self) -> ProcessRef:
        while True:
            dead = self.dead()
            if dead is not None:
                return dead
            await asyncio.sleep(self._interval_s)

    def close(self) -> None:
        for process in self._processes:
            process.close()
        self._processes.clear()

    def describe(self) -> str:
        return ", ".join(process.describe() for process in self._processes) or "none"
