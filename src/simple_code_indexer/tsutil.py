"""Tree-sitter node helpers shared by `parse` and the language extractors.

Kept in a standalone module so `languages/extractors.py` can use them without
importing `parse` (which imports the registry, which imports the catalog).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol


class NodeLike(Protocol):
    """The tree-sitter node surface `tsutil` relies on (T-4, Trade-off 12).

    Zero runtime cost; extractors still speak `Any` at their own seam, but
    the shared helpers now state exactly which attributes they need, so a
    caller passing a non-node fails type-checking instead of at runtime.
    """

    children: Sequence[NodeLike]
    named_children: Sequence[NodeLike]
    named_child_count: int
    type: str
    start_byte: int
    end_byte: int
    start_point: tuple[int, int]
    end_point: tuple[int, int]
    is_named: bool
    parent: NodeLike | None

    def child_by_field_name(self, name: str) -> NodeLike | None: ...

    def field_name_for_child(self, index: int) -> str | None: ...


def walk(root: NodeLike) -> list[NodeLike]:
    """Iterative pre-order node list (no recursion: deep trees are common)."""
    nodes: list[Any] = []
    stack = [root]
    while stack:
        node = stack.pop()
        nodes.append(node)
        stack.extend(reversed(node.children))
    return nodes


def text(node: NodeLike, source: bytes) -> str:
    """Source text covered by a node. `source` is the file encoded once by
    the caller (F-03); node offsets are byte offsets, so slice then decode."""
    return source[node.start_byte : node.end_byte].decode("utf-8")


def signature(node: NodeLike, source: bytes) -> str:
    """Node text up to its body — e.g. `uint32_t f(const Widget&)`.

    Declaration nodes with no `body` field (`type_spec`, `namespace_definition`,
    Zig's `FnProto`) would otherwise return the entire node, body included. For
    those the signature stops at the first `{` or newline, which keeps it to the
    declaration line.
    """
    body = node.child_by_field_name("body")
    end = body.start_byte if body is not None else node.end_byte
    raw = source[node.start_byte : end].decode("utf-8").rstrip().rstrip(";")
    if body is not None:
        return raw
    for marker in ("{", "\n"):
        cut = raw.find(marker)
        if cut > 0:
            raw = raw[:cut]
    return raw.rstrip().rstrip(";")
