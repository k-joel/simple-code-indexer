"""Builtin OpenCode harness plugin (`mcp.servers`, command array, environment).

`opencode mcp add` writes the project config by default and `--global` writes
`~/.config/opencode/opencode.json(c)`. OpenCode has no `enabled` key (it uses
`disabled`), so the entry must not emit one.

Entries pin `protocol: legacy`: OpenCode 2.4+'s default `protocol: auto` probes
`server/discover` with a 5 s timeout and falls back to `initialize` on the same
connection when the probe is missed, which a dual-era server (mcp SDK 2.x) has
already locked to 2026-07-28, so the handshake is rejected. `opencode mcp add`
cannot set `protocol`, so `cli_add` is deliberately not declared and the wizard
merges the config file instead. `cli_remove` still uses the CLI when present.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

NAME = "opencode"
LABEL = "OpenCode"
HOME_DIRS = [
    "~/.config/opencode",
    "~/.local/share/opencode",
    "%APPDATA%/opencode",
    "%LOCALAPPDATA%/opencode",
]
# `opencode-cli.exe` ships inside the desktop bundle and is not on PATH
# (NOTES.md), so it is only a CLI fallback for `cli_remove`, never a probe.
BINARIES = ["opencode"]
CLI_BINARIES = ["opencode", "opencode-cli"]
GLOBAL_CONFIGS = [
    "~/.config/opencode/opencode.json",
    "~/.config/opencode/opencode.jsonc",
    "%APPDATA%/opencode/opencode.json",
    "%APPDATA%/opencode/opencode.jsonc",
    "%LOCALAPPDATA%/opencode/opencode.json",
    "%LOCALAPPDATA%/opencode/opencode.jsonc",
]
# Root `opencode.json(c)` first (the client's default), then `.opencode/`, which
# OpenCode always lets win when both exist.
LOCAL_CONFIGS = [
    "opencode.json",
    "opencode.jsonc",
    ".opencode/opencode.json",
    ".opencode/opencode.jsonc",
]
ROOT_KEY = "mcp.servers"


def entry(command: list[str], env: dict[str, str]) -> dict[str, Any]:
    value: dict[str, Any] = {
        "type": "local",
        "command": command,
        # A three-tool server is clearer on the native tool list than in Code Mode.
        "codemode": False,
        # Avoid OpenCode 2.4+'s auto probe racing the server's dual-era router.
        "protocol": "legacy",
    }
    if env:
        value["environment"] = dict(env)
    return value


def cli_remove(scope: str, workspace: Path, name: str) -> list[str] | None:
    del workspace
    argv = ["opencode", "mcp", "remove"]
    if scope == "global":
        argv.append("--global")
    elif scope != "project":
        return None
    return [*argv, name]
