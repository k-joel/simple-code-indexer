"""Shared test doubles (F-31): one scriptable runner, one probe runner.

`FakeRunner` replaces the six divergent copies that used to live in the
test modules. Its `run` defaults to **failure** (rc=1): a test that needs
a succeeding command says so explicitly (`default=CommandResult(0)` or a
`results` entry), so a missing-binary branch cannot be masked by a
success-by-default fake. Domain knobs (`tool_dir`, `docker`,
`creates_tool_env`, `writes`) cover the install/uninstall/entries fakes'
special cases without subclass copies.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from simple_code_indexer.setup_wizard.provision import CommandResult, Runner


class FakeRunner(Runner):
    def __init__(
        self,
        *,
        which_map: dict[str, str] | None = None,
        on_path: dict[str, str] | None = None,
        results: dict[tuple[str, ...], CommandResult] | None = None,
        responses: dict[tuple[str, ...], CommandResult] | None = None,
        default: CommandResult | None = None,
        console_rc: int = 0,
        creates_tool_env: bool | Path = False,
        tool_dir: str | Path | None = None,
        tool_bin: str | Path | None = None,
        docker: bool | None = None,
        uv: str | None = None,
        writes: dict[Path, dict[str, object]] | None = None,
    ) -> None:
        self.which_map: dict[str, str] = {**(on_path or {}), **(which_map or {})}
        self.on_path = self.which_map
        merged: dict[tuple[str, ...], CommandResult] = {}
        merged.update(responses or {})
        merged.update(results or {})
        self.results = merged
        self.responses = self.results
        self.default = default if default is not None else CommandResult(1)
        # Mutable post-construction (install tests assign `.result = ...`).
        self.result: CommandResult = self.default
        self.console_rc = console_rc
        self.creates_tool_env: bool | Path = creates_tool_env
        self.tool_dir: str | Path | None = tool_dir
        self.tool_bin: str | Path | None = tool_bin
        self.docker = docker
        self.uv = uv
        self.writes: dict[Path, dict[str, object]] = writes or {}
        self.calls: list[list[str]] = []
        self.call_cwds: list[Path | None] = []
        self.console_calls: list[list[str]] = []

    def which(self, name: str) -> str | None:
        if name in self.which_map:
            return self.which_map[name]
        if name == "uv":
            if self.uv is not None:
                return self.uv
            # Uninstall-shaped fake: uv appears once a tool dir is set.
            if self.docker is not None and self.tool_dir is not None:
                return "/usr/bin/uv"
            return None
        if name == "docker" and self.docker is not None:
            return "/usr/bin/docker" if self.docker else None
        return None

    def run(
        self, argv: list[str], *, timeout: float = 15.0, cwd: Path | None = None
    ) -> CommandResult:
        self.calls.append(list(argv))
        self.call_cwds.append(cwd)
        for target, document in self.writes.items():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(document), encoding="utf-8")
        for prefix, result in self.results.items():
            if tuple(argv[: len(prefix)]) == prefix:
                return result
        if self.docker is not None and len(argv) >= 2:
            binary = Path(argv[0]).name.removesuffix(".exe")
            if binary == "docker" and argv[1] == "info":
                return CommandResult(0 if self.docker else 1)
            if binary == "docker" and argv[1] == "compose":
                return CommandResult(0)
            if binary == "uv" and argv[1:3] == ["tool", "uninstall"]:
                return CommandResult(0)
        if (
            self.tool_dir is not None
            and len(argv) >= 3
            and argv[1:3] == ["tool", "dir"]
        ):
            if argv[1:4] == ["tool", "dir", "--bin"]:
                if self.tool_bin is not None:
                    return CommandResult(0, f"{self.tool_bin}\n")
                return self.result
            return CommandResult(0, f"{self.tool_dir}\n")
        if (
            self.creates_tool_env
            and len(argv) >= 3
            and argv[1:3] == ["tool", "install"]
        ):
            if isinstance(self.creates_tool_env, (str, Path)):
                target = Path(self.creates_tool_env)
            else:
                from simple_code_indexer.setup_wizard.install import TOOL_NAME

                target = Path(self.tool_dir or ".") / TOOL_NAME
            target.mkdir(parents=True, exist_ok=True)
        return self.result

    def run_console(self, argv: list[str], *, timeout: float = 900.0) -> int:
        self.console_calls.append(list(argv))
        return self.console_rc


class ProbeRunner:
    """A `_probe.Runnable` whose binaries answer only if `answers` names them."""

    def __init__(
        self,
        *,
        which_map: dict[str, str] | None = None,
        answers: set[str] | None = None,
        rc: int = 0,
    ) -> None:
        self.which_map = which_map or {}
        self.answers = answers or set()
        self.rc = rc
        self.calls: list[list[str]] = []

    def which(self, name: str) -> str | None:
        return self.which_map.get(name)

    def run(self, argv: list[str], *, timeout: float = 0.0, cwd=None):
        self.calls.append(list(argv))
        binary = Path(argv[0]).name.split(".")[0]
        return SimpleNamespace(returncode=self.rc if binary in self.answers else 1)


def wait_until(predicate: Any, timeout: float = 5.0) -> bool:
    """Poll `predicate` until true or `timeout` expires (no fixed sleeps)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return bool(predicate())


def kill_daemon(workspace: Path) -> None:
    """Kill the sidecar daemon recorded in <workspace>/.simple-ci/run/daemon.json."""
    import psutil

    ready = workspace / ".simple-ci" / "run" / "daemon.json"
    try:
        pid = int(json.loads(ready.read_text(encoding="utf-8"))["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return
    try:
        process = psutil.Process(pid)
    except (psutil.Error, OSError):
        return
    try:
        process.kill()
        process.wait(timeout=5)
    except (psutil.Error, OSError):
        pass
