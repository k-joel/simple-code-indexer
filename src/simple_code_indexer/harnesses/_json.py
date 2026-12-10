"""JSON/JSONC merge helper: update one server entry in the document.

The whole document is re-serialised: comments, formatting, and duplicate
keys are **not** preserved (the writer keeps a timestamped backup). A
warning is logged when the existing text contains comments or trailing
commas that the rewrite will drop. Span-based splicing is deferred (T-3).
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

_TRAILING_COMMA = re.compile(r",(\s*[}\]])")


class ParseError(ValueError):
    """The existing file is not JSON/JSONC we can safely rewrite."""


def parse(text: str) -> dict[str, Any]:
    if not text.strip():
        return {}
    try:
        document = json.loads(text)
    except json.JSONDecodeError:
        try:
            document = json.loads(_strip_jsonc(text))
        except json.JSONDecodeError as exc:
            raise ParseError(f"invalid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise ParseError("top-level JSON value must be an object")
    return document


def upsert(existing: str, *, root_key: str, name: str, entry: dict[str, Any]) -> str:
    """Set `root_key[name] = entry` and re-serialize the whole document.

    `root_key` may be a dotted path (OpenCode stores servers under
    `mcp.servers.<name>`).
    """
    _warn_if_lossy(existing)
    document = parse(existing)
    servers = _resolve_root(document, root_key)
    servers[name] = entry
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def remove(existing: str, *, root_key: str, name: str) -> str | None:
    """Delete `root_key[name]`, pruning emptied containers along the path.

    `None` means the entry was not there (nothing to write); an empty string
    means the document had nothing else in it (the writer deletes the file).
    """
    document = parse(existing)
    node: dict[str, Any] = document
    chain: list[tuple[dict[str, Any], str]] = []
    for part in root_key.split("."):
        child = node.get(part)
        if not isinstance(child, dict):
            return None
        chain.append((node, part))
        node = child
    if name not in node:
        return None
    _warn_if_lossy(existing)
    del node[name]
    for parent, key in reversed(chain):
        child = parent.get(key)
        if isinstance(child, dict) and not child:
            del parent[key]
    if not document:
        return ""
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def _warn_if_lossy(existing: str) -> None:
    """Warn when a rewrite will drop comments/trailing commas (F-27)."""
    if existing and _strip_jsonc(existing) != existing:
        logger.warning(
            "JSONC file contains comments or trailing commas that will be "
            "lost on rewrite (a backup is kept by the writer)"
        )


def _resolve_root(document: dict[str, Any], root_key: str) -> dict[str, Any]:
    node = document
    for part in root_key.split("."):
        value = node.setdefault(part, {})
        if not isinstance(value, dict):
            raise ParseError(f"'{root_key}' must be an object")
        node = value
    return node


def _strip_jsonc(text: str) -> str:
    """Best-effort comment/trailing-comma removal so OpenCode `.jsonc` parses."""
    output: list[str] = []
    index = 0
    in_string = False
    while index < len(text):
        char = text[index]
        if in_string:
            output.append(char)
            if char == "\\" and index + 1 < len(text):
                output.append(text[index + 1])
                index += 2
                continue
            if char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            output.append(char)
            index += 1
            continue
        if char == "/" and index + 1 < len(text):
            following = text[index + 1]
            if following == "/":
                index += 2
                while index < len(text) and text[index] not in "\r\n":
                    index += 1
                continue
            if following == "*":
                index += 2
                while index + 1 < len(text) and not (
                    text[index] == "*" and text[index + 1] == "/"
                ):
                    index += 1
                index += 2
                continue
        output.append(char)
        index += 1
    cleaned = "".join(output)
    while True:
        reduced = _TRAILING_COMMA.sub(r"\1", cleaned)
        if reduced == cleaned:
            return cleaned
        cleaned = reduced
