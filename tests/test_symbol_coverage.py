"""symbol_lookup coverage signal and the pack `process()` symbol fallback."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import make_settings
from simple_code_indexer import db, server
from simple_code_indexer.config import Settings
from simple_code_indexer.languages.spec import LanguageSpec
from simple_code_indexer.models import FileRecord, Symbol
from simple_code_indexer.parse import _parser, extract_from_tree, extract_symbols


def _settings(tmp_path: Path) -> Settings:
    return make_settings(
        tmp_path,
        qdrant_collection="c",
        embed_model="m",
        embed_timeout_s=1.0,
        sweep_seconds=0.0,
        debounce_ms=10,
        allowed_exts=frozenset({".py", ".zig"}),
        allowed_filenames=frozenset(),
    )


def _seed(settings: Settings, languages: list[str], with_symbols: bool) -> None:
    with db.connect(settings.index_db_path) as conn, conn:
        db.ensure_schema(conn)
        for index, language in enumerate(languages):
            path = f"src/f{index}.{language}"
            file_id = db.upsert_file(
                conn,
                FileRecord(
                    path=path,
                    language=language,
                    size=1,
                    sha256=f"h{index}",
                    mtime=1.0,
                ),
            )
            if with_symbols:
                db.replace_file_symbols(
                    conn,
                    file_id,
                    [Symbol(name=f"only_{language}", kind="function", line=1)],
                )


def test_coverage_is_none_when_no_language_produced_symbols(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _seed(settings, ["zig", "nim"], with_symbols=False)

    payload = server._symbol_lookup(settings, {"symbol": "absent"})

    assert payload["found"] is False
    assert payload["coverage"] == "none"
    assert payload["languages_indexed"] == ["nim", "zig"]
    assert payload["languages_with_symbols"] == []
    assert "search_code" in payload["hint"]


def test_coverage_is_partial_when_some_languages_have_symbols(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _seed(settings, ["python", "zig"], with_symbols=True)
    with db.connect(settings.index_db_path) as conn, conn:
        # Drop zig's symbols so only python is covered.
        conn.execute(
            "DELETE FROM symbols WHERE file_id IN "
            "(SELECT id FROM files WHERE language = 'zig')"
        )

    payload = server._symbol_lookup(settings, {"symbol": "absent"})

    assert payload["coverage"] == "partial"
    assert payload["languages_with_symbols"] == ["python"]
    assert "zig" in payload["hint"]


def test_coverage_is_full_when_every_language_has_symbols(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _seed(settings, ["python"], with_symbols=True)

    payload = server._symbol_lookup(settings, {"symbol": "absent"})

    assert payload["coverage"] == "full"
    assert "hint" not in payload


def test_a_found_symbol_is_unaffected_by_coverage(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _seed(settings, ["python"], with_symbols=True)

    payload = server._symbol_lookup(settings, {"symbol": "only_python"})

    assert payload["line"] == 1
    assert "coverage" not in payload


def test_symbol_lookup_shape_is_stable_across_hit_counts(tmp_path: Path) -> None:
    """F-24: found/matches exist on 0, 1, and many hits alike."""
    settings = _settings(tmp_path)
    _seed(settings, ["python"], with_symbols=True)
    with db.connect(settings.index_db_path) as conn, conn:
        other_id = db.upsert_file(
            conn,
            FileRecord(
                path="src/g.py", language="python", size=1, sha256="hx", mtime=1.0
            ),
        )
        db.replace_file_symbols(
            conn, other_id, [Symbol(name="only_python", kind="function", line=2)]
        )

    zero = server._symbol_lookup(settings, {"symbol": "absent"})
    one = server._symbol_lookup(
        settings, {"symbol": "only_pytho"}
    )  # prefix, 2 hits below
    many = server._symbol_lookup(settings, {"symbol": "only_python"})

    for payload in (zero, one, many):
        assert {"symbol", "found", "matches", "truncated"} <= payload.keys()
    assert zero["found"] is False and zero["matches"] == []
    assert many["found"] is True and len(many["matches"]) == 2
    assert server._result_summary("symbol_lookup", many) == "2 match(es)"


def test_a_single_prefix_hit_reports_the_resolved_name(tmp_path: Path) -> None:
    """ISS-006: `symbol` is what the lookup found, not what the caller typed."""
    settings = _settings(tmp_path)
    with db.connect(settings.index_db_path) as conn, conn:
        db.ensure_schema(conn)
        file_id = db.upsert_file(
            conn,
            FileRecord(
                path="src/one.py", language="python", size=1, sha256="h1", mtime=1.0
            ),
        )
        db.replace_file_symbols(
            conn, file_id, [Symbol(name="only_python", kind="function", line=7)]
        )

    payload = server._symbol_lookup(settings, {"symbol": "only_pytho"})

    assert payload["found"] is True
    assert payload["symbol"] == "only_python"
    assert payload["matches"][0]["symbol"] == "only_python"
    assert server._result_summary("symbol_lookup", payload) == "1 match(es)"


def test_symbol_lookup_prefix_fallback_is_capped(tmp_path: Path) -> None:
    """F-24: db caps at limit+1 rows so callers can detect truncation."""
    settings = _settings(tmp_path)
    with db.connect(settings.index_db_path) as conn, conn:
        db.ensure_schema(conn)
        file_id = db.upsert_file(
            conn,
            FileRecord(
                path="src/many.py", language="python", size=1, sha256="hm", mtime=1.0
            ),
        )
        db.replace_file_symbols(
            conn,
            file_id,
            [Symbol(name=f"pref{i}", kind="function", line=i + 1) for i in range(150)],
        )
        with conn:
            pass
    with db.connect(settings.index_db_path) as conn:
        rows = db.symbol_lookup(conn, "pref", limit=100)
    assert len(rows) == 101


def test_fallback_can_be_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """`SYMBOL_FALLBACK=0` disables the pack's `process()` step."""
    monkeypatch.setenv("SIMPLE_CI_SYMBOL_FALLBACK", "0")
    spec = LanguageSpec(
        name="demo",
        grammar="elixir",
        extensions=frozenset(),
        filenames=frozenset(),
        symbol_nodes={},
    )
    source = "defmodule Demo do\nend\n"
    tree = _parser("elixir").parse(source.encode())
    assert extract_from_tree(spec, tree.root_node, source) == []


def test_unmapped_language_falls_back_to_the_pack() -> None:
    """A language with no map relies on the pack's own analysis.

    The spec is built explicitly rather than taken from the catalog: nearly every
    catalog language now has a map, so a real unmapped grammar is not a stable
    fixture.
    """
    spec = LanguageSpec(
        name="demo",
        grammar="d",
        extensions=frozenset(),
        filenames=frozenset(),
        symbol_nodes={},
    )
    source = "int add(int a) { return a; }\n"
    tree = _parser("d").parse(source.encode())
    names = [s.name for s in extract_from_tree(spec, tree.root_node, source)]
    assert "add" in names


def test_curated_map_wins_over_the_fallback() -> None:
    # Python's extractor must still handle signatures the pack has no opinion on.
    symbols = extract_symbols(Path("a.py"), "def add(a, b):\n    return a\n")
    assert [(s.name, s.kind) for s in symbols] == [("add", "function")]
    assert symbols[0].signature == "def add(a, b)"
