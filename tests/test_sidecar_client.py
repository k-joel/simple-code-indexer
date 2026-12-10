"""Reader-side spawn behaviour: one daemon at a time, and windowless on Windows."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from conftest import make_settings
from simple_code_indexer.config import Settings
from simple_code_indexer.sidecar import ReaderSession, client


def _settings(workspace: Path) -> Settings:
    return make_settings(
        workspace,
        embed_base_url="http://127.0.0.1:9",
        embed_timeout_s=1.0,
        sweep_seconds=0.0,
        debounce_ms=100,
        vector_store="faiss",
        mode="sidecar",
        idle_grace_s=1.0,
        heartbeat_s=0.5,
    )


class _Child:
    def __init__(self, alive: bool) -> None:
        self.pid = 4242
        self._alive = alive

    def poll(self) -> int | None:
        return None if self._alive else 0

    def wait(self) -> int:
        return 0


def test_spawn_if_needed_waits_for_the_running_daemon(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = ReaderSession(_settings(tmp_path))
    spawned: list[bool] = []
    monkeypatch.setattr(session, "_spawn_daemon", lambda: spawned.append(True))
    monkeypatch.setattr(client.paths, "read_ready", lambda _settings: None)

    session._children = cast(Any, [_Child(alive=True)])
    session._spawn_if_needed()
    assert spawned == []

    session._children = cast(Any, [_Child(alive=False)])
    session._spawn_if_needed()
    assert spawned == [True]


def test_pid_alive_distinguishes_a_reused_pid(tmp_path: Path) -> None:
    """F-15: same pid, wrong create_time reads as dead."""
    import os

    session = ReaderSession(_settings(tmp_path))
    own_create_time = client.parent_watch.process_create_time(os.getpid())
    assert own_create_time is not None
    assert session._pid_alive(os.getpid(), own_create_time) is True
    assert session._pid_alive(os.getpid(), own_create_time - 3600.0) is False


def test_clear_stale_ready_only_clears_the_matched_snapshot(tmp_path: Path) -> None:
    """F-15: a respawned daemon's fresh files survive a stale clear."""
    settings = _settings(tmp_path)
    session = ReaderSession(settings)
    client.paths.write_ready(settings, pid=111, endpoint="ep-new", create_time=200.0)
    client.paths.write_token(settings, "secret")

    stale = {"pid": 999, "endpoint": "ep-old", "create_time": 100.0}
    assert session._clear_stale_ready(stale) is False
    current = client.paths.read_ready(settings)
    assert current is not None and current["pid"] == 111
    assert client.paths.read_token(settings) == "secret"

    assert session._clear_stale_ready(current) is True
    assert client.paths.read_ready(settings) is None
    assert client.paths.read_token(settings) is None


def test_cached_status_expires(tmp_path: Path) -> None:
    """F-23: cached daemon status is not served forever after disconnect."""
    import time

    session = ReaderSession(_settings(tmp_path))
    session._cached = {"writer_ok": True}
    session._cached_at = time.monotonic()
    assert session.cached_status() == {"writer_ok": True}

    session._cached_at = time.monotonic() - 1000.0
    assert session.cached_status() is None


def test_spawn_daemon_uses_a_windowless_console(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = ReaderSession(_settings(tmp_path))
    calls: list[dict[str, Any]] = []
    child = _Child(alive=True)

    def _popen(_command: list[str], **kwargs: Any) -> _Child:
        calls.append(kwargs)
        return child

    monkeypatch.setattr(client.subprocess, "Popen", _popen)
    monkeypatch.setattr(client.sys, "platform", "win32")

    session._spawn_daemon()

    assert calls
    flags = calls[0]["creationflags"]
    assert flags & client._CREATE_NO_WINDOW
    assert flags & client._CREATE_NEW_PROCESS_GROUP


def test_daemon_command_skips_the_windows_venv_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site_packages = tmp_path / "site-packages"
    monkeypatch.setattr(client.sys, "platform", "win32")
    monkeypatch.setattr(
        client.sys, "executable", str(tmp_path / "venv" / "pythonw.exe")
    )
    monkeypatch.setattr(
        client.sys, "_base_executable", str(tmp_path / "base" / "pythonw.exe")
    )
    monkeypatch.setattr(client.sys, "path", [str(site_packages)])

    command = client._daemon_command(tmp_path)

    assert command[0] == str(tmp_path / "base" / "pythonw.exe")
    assert command[1] == "-c"
    assert repr(str(site_packages)) in command[2]
    assert command[3:] == ["--workspace", str(tmp_path)]


def test_daemon_command_falls_back_to_the_venv_interpreter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executable = str(tmp_path / "venv" / "pythonw.exe")
    monkeypatch.setattr(client.sys, "platform", "win32")
    monkeypatch.setattr(client.sys, "executable", executable)
    monkeypatch.setattr(client.sys, "_base_executable", executable)

    command = client._daemon_command(tmp_path)

    assert command == [
        executable,
        "-m",
        "simple_code_indexer.sidecar.daemon",
        "--workspace",
        str(tmp_path),
    ]
