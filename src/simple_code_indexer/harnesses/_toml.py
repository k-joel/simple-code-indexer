"""Marker-block TOML merge for Codex-style `config.toml`.

`tomllib` is read-only, so instead of rewriting the user's file we own a marked
block and replace it wholesale. Everything outside the markers is untouched.
"""

from __future__ import annotations

import json
import tomllib
from typing import Any

_BEGIN = "# >>> simple-code-indexer >>>"
_END = "# <<< simple-code-indexer <<<"
STARTUP_TIMEOUT_SEC = 120


def read(existing: str, *, name: str) -> dict[str, Any] | None:
    """The marker block's entry dict, or None when there is no block.

    Lets a repin read the entry's existing launch command (and its workspace
    pin) without a root key. The block is ours alone, so `name` only selects
    the table inside it.
    """
    if _BEGIN not in existing or _END not in existing:
        return None
    _, _, rest = existing.partition(_BEGIN)
    block, _, _ = rest.partition(_END)
    try:
        document = tomllib.loads(block)
    except ValueError:
        return None
    servers = document.get("mcp_servers")
    entry = servers.get(name) if isinstance(servers, dict) else None
    return entry if isinstance(entry, dict) else None


def upsert(
    existing: str,
    *,
    name: str,
    command: list[str],
    env: dict[str, str],
    enabled: bool = False,
) -> str:
    block = _render(name, command, env, enabled=enabled)
    if _BEGIN in existing and _END in existing:
        before, _, rest = existing.partition(_BEGIN)
        _, _, after = rest.partition(_END)
        return before + block + after.lstrip("\r\n")
    body = existing.rstrip("\n")
    separator = "\n\n" if body else ""
    return body + separator + block


def remove(existing: str, *, name: str) -> str | None:
    """Strip the marker block; None when absent, "" when nothing else remains.

    The block is ours alone, so `name` is only accepted for symmetry with
    `upsert` and the JSON helper.
    """
    del name
    if _BEGIN not in existing or _END not in existing:
        return None
    before, _, rest = existing.partition(_BEGIN)
    _, _, after = rest.partition(_END)
    head = before.rstrip("\r\n")
    tail = after.lstrip("\r\n")
    if head and tail:
        return f"{head}\n\n{tail}"
    if head:
        return f"{head}\n"
    return tail


def _render(
    name: str, command: list[str], env: dict[str, str], *, enabled: bool = False
) -> str:
    lines = [
        _BEGIN,
        f"[mcp_servers.{json.dumps(name)}]",
        f"command = {json.dumps(command[0])}",
        f"startup_timeout_sec = {STARTUP_TIMEOUT_SEC}",
    ]
    if enabled:
        lines.append("enabled = true")
    if len(command) > 1:
        lines.append(f"args = {json.dumps(command[1:])}")
    if env:
        pairs = ", ".join(
            f"{json.dumps(key)} = {json.dumps(value)}" for key, value in env.items()
        )
        lines.append(f"env = {{ {pairs} }}")
    lines.append(_END)
    return "\n".join(lines) + "\n"
