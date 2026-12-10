"""Direct unit tests for tools/gen_language_catalog.py (F-21).

Offline: saved HTML/markdown fixtures and tags-query strings only. The
generator module is loaded the same way test_language_catalog.py loads it
(`sys.modules` populated before `exec_module` for its dataclasses).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "gen_language_catalog_unit_tests",
    Path(__file__).resolve().parents[1] / "tools" / "gen_language_catalog.py",
)
assert _spec is not None and _spec.loader is not None
gen = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name or "gen_language_catalog_unit_tests"] = gen
_spec.loader.exec_module(gen)


def test_derive_symbol_nodes_from_a_tags_query() -> None:
    query = """
    ; a comment line
    (function_definition name: (identifier) @name) @definition.function
    (class_declaration name: (type_identifier) @name) @definition.class
    """
    assert gen.derive_symbol_nodes(query) == {
        "function_definition": "function",
        "class_declaration": "class",
    }


def test_derive_symbol_nodes_nested_capture_and_predicates() -> None:
    query = """
    (module
      (expression_statement
        (assignment left: (identifier) @name)
        @definition.constant))
    (call_expression function: (identifier) @name (#eq? @name "main"))
    """
    assert gen.derive_symbol_nodes(query) == {"assignment": "constant"}


def test_derive_symbol_nodes_alternation() -> None:
    query = """
    [
      (function_definition) @definition.function
      (class_definition) @definition.class
    ]
    """
    assert gen.derive_symbol_nodes(query) == {
        "function_definition": "function",
        "class_definition": "class",
    }


def test_heuristic_map_keeps_declarations_and_skips_parts_and_noise() -> None:
    kinds = {
        "function_definition",
        "my_function_item",
        "class_declaration",
        "function_declarator",  # part suffix: skipped
        "function_argument_list",  # noise suffix: skipped
        "variable_declaration",  # no declaration head: skipped
    }
    assert gen._heuristic_map(kinds) == {
        "function_definition": "function",
        "my_function_item": "function",
        "class_declaration": "class",
    }


def test_declaration_heads_have_no_duplicates() -> None:
    heads = gen._DECLARATION_HEADS
    assert len(heads) == len(set(heads))


_MARKDOWN_TABLE = """\
| Language | Extensions | Repository | ABI |
| --- | --- | --- | --- |
| Python | `.py` | tree-sitter-python | 14 |
| Rust | `.rs` | tree-sitter-rust | 14 |
"""


def test_parse_table_markdown_fixture() -> None:
    rows = gen.parse_table(_MARKDOWN_TABLE)
    assert [(r.display, r.extensions) for r in rows] == [
        ("Python", (".py",)),
        ("Rust", (".rs",)),
    ]


_HTML_TABLE = """\
<table>
<tr class="header"><th>Language</th><th>Extensions</th></tr>
<tr data-x="1"><td><code>Go</code></td><td><code>.go</code></td></tr>
<tr><td>Zig</td><td><code>.zig</code> <code>.zon</code></td></tr>
</table>
"""


def test_parse_table_html_fixture_with_attributes() -> None:
    """Rows/cells carrying attributes must still parse (upstream drift)."""
    rows = gen.parse_table(_HTML_TABLE)
    assert [(r.display, r.extensions) for r in rows] == [
        ("Go", (".go",)),
        ("Zig", (".zig", ".zon")),
    ]


def test_render_derives_extractor_imports() -> None:
    entry = gen._Entry(name="python", extensions=(".py",), filenames=())
    rendered = gen.render([entry], {}, [])
    assert "extract_python" in rendered


def test_render_imports_a_newly_added_extractor(monkeypatch) -> None:
    """F-21: adding to EXTRACTORS must add the import (no NameError catalog)."""
    monkeypatch.setitem(gen.EXTRACTORS, "zzzlang", "extract_brand_new")
    entry = gen._Entry(name="zzzlang", extensions=(".zz",), filenames=())
    rendered = gen.render([entry], {}, ["zzzlang"])
    assert "extract_brand_new" in rendered
    assert "extract=extract_brand_new" in rendered


def test_validate_curated_keys_rejects_stale_prefetch(monkeypatch) -> None:
    monkeypatch.setattr(gen, "PREFETCH", ("python", "nosuchlang"))
    entries = [gen._Entry(name="python", extensions=(".py",), filenames=())]
    with pytest.raises(SystemExit, match="PREFETCH"):
        gen._validate_curated_keys(entries)
