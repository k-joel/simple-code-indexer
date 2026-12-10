"""Setup argv parsing (T-2a): flags -> SetupOptions, validation -> exit 2."""

from __future__ import annotations

import pytest

from simple_code_indexer.setup_wizard import cli


def test_defaults_are_all_unset() -> None:
    options = cli.parse_setup_argv([])
    assert options.dry_run is False
    assert options.model is None
    assert options.sweep_seconds is None
    assert options.install_only is False
    assert options.uninstall is False


def test_flags_map_onto_options() -> None:
    options = cli.parse_setup_argv(
        [
            "--yes",
            "--dry-run",
            "--model",
            "embeddinggemma2",
            "--gpu",
            "cpu",
            "--vector-store",
            "faiss",
            "--sweep-seconds",
            "30",
            "--harnesses",
            "cursor,codex",
            "--harness-scope",
            "project",
            "--no-gitignore",
            "--wheel",
        ]
    )
    assert options.assume_yes is True
    assert options.dry_run is True
    assert options.model == "embeddinggemma2"
    assert options.gpu_backend == "cpu"
    assert options.vector_store == "faiss"
    assert options.sweep_seconds == 30.0
    assert options.harnesses == "cursor,codex"
    assert options.harness_scope == "project"
    assert options.gitignore is False
    assert options.wheel is True


def test_harnesses_without_value_is_the_listing_const() -> None:
    options = cli.parse_setup_argv(["--harnesses"])
    assert options.harnesses == cli.LIST_HARNESSES


@pytest.mark.parametrize(
    "argv",
    [
        ["--sweep-seconds", "-1"],
        ["--keep-models"],
        ["--install-only", "--uninstall"],
        ["--uninstall", "--model", "embeddinggemma2"],
        ["--install-only", "--container", "box"],
        ["--harnesses", "--uninstall"],
        ["--scope", "global"],
    ],
)
def test_invalid_combinations_exit_with_code_2(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.parse_setup_argv(argv)
    assert excinfo.value.code == 2
