"""Setup command-line parsing (T-2a): argv -> `SetupOptions`, nothing else.

Extracted from `setup_wizard.run()` so the flag surface is testable without
constructing a Wizard, and so later steps (selection-first harness
probing) can know the requested selection before any detection runs.
Validation that only needs the parsed values lives here and reports via
`parser.error` (exit 2), exactly as the inline version did.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from simple_code_indexer.harnesses import Scope
from simple_code_indexer.setup_wizard import catalog

LIST_HARNESSES = "__list_harnesses__"
"""`--harnesses` const: print the detection table and exit, writing nothing."""


@dataclass(frozen=True, slots=True)
class SetupOptions:
    """Every setup flag, parsed. `Wizard(options=...)` consumes the wizard
    fields; `install_only`/`uninstall`/`keep_models` are dispatch modes."""

    dry_run: bool = False
    assume_yes: bool = False
    config_path: Path | None = None
    repo_root: Path | None = None
    model_url: str | None = None
    model: str | None = None
    gpu_backend: str | None = None
    config_mode: str | None = None
    vector_store: str | None = None
    container: str | None = None
    embedding_url: str | None = None
    embedding_model: str | None = None
    harnesses: str | None = None
    wheel: bool = False
    sweep_seconds: float | None = None
    harness_scope: str | None = None
    gitignore: bool | None = None
    install_only: bool = False
    uninstall: bool = False
    keep_models: bool = False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="simple-code-indexer setup",
        description="Interactive setup for simple-code-indexer.",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="print actions without changing anything"
    )
    parser.add_argument(
        "--yes", action="store_true", help="accept every recommended default"
    )
    parser.add_argument("--scope", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--repo-root", type=Path, default=None)
    parser.add_argument(
        "--model-url", default=None, help="override the model download URL"
    )
    parser.add_argument(
        "--model",
        choices=[model.key for model in catalog.CATALOG],
        default=None,
        help="download this embedding model without asking",
    )
    parser.add_argument(
        "--gpu",
        choices=["auto", "nvidia", "amd", "intel", "cpu"],
        default=None,
        help="override GPU detection for the container image",
    )
    parser.add_argument(
        "--vector-store",
        choices=["sqlite-vec", "faiss", "qdrant"],
        default=None,
        help="force the semantic backend",
    )
    parser.add_argument(
        "--container",
        default=None,
        help="use this existing Docker container for embeddings",
    )
    parser.add_argument(
        "--embedding-url",
        default=None,
        help="use this existing embedding server URL",
    )
    parser.add_argument(
        "--embedding-model",
        default=None,
        help="override the served embedding model name",
    )
    parser.add_argument(
        "--config-mode",
        choices=["use", "reconfigure"],
        default=None,
        help="answer the existing-global-config prompt",
    )
    parser.add_argument(
        "--sweep-seconds",
        type=float,
        default=None,
        help=(
            "periodic reconciliation sweep interval; 0 disables it (default: ask, off)"
        ),
    )
    parser.add_argument(
        "--harnesses",
        nargs="?",
        const=LIST_HARNESSES,
        default=None,
        help=(
            "with no value: list every harness and whether it was detected; "
            "otherwise 'all', 'none', or a comma-separated list of names to install"
        ),
    )
    parser.add_argument(
        "--harness-scope",
        choices=[Scope.GLOBAL, Scope.PROJECT],
        default=None,
        help=(
            "global (default) serves every project with no pin; project writes "
            "into the current workspace and pins it (a project config only one "
            "workspace can use)"
        ),
    )
    parser.add_argument(
        "--gitignore",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="add project-scope config files and .simple-ci/ to .gitignore",
    )
    parser.add_argument(
        "--wheel",
        action="store_true",
        help=(
            "install a built wheel instead of an editable link (prod validation); "
            "the harness entry is unchanged"
        ),
    )
    parser.add_argument(
        "--install-only",
        action="store_true",
        help="install the uv tool environment and exit (no config or entries)",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="remove the uv tool environment, config, services, models and MCP entries",
    )
    parser.add_argument(
        "--keep-models",
        action="store_true",
        help="with --uninstall: keep the downloaded model cache",
    )
    return parser


def parse_setup_argv(argv: list[str] | None = None) -> SetupOptions:
    """Parse + validate setup argv into `SetupOptions` (parser.error on misuse)."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.scope is not None:
        parser.error(
            "--scope was removed: configuration is always global "
            "(~/.simple-ci/config.yaml)"
        )
    if args.sweep_seconds is not None and args.sweep_seconds < 0:
        parser.error("--sweep-seconds must be 0 (disabled) or a positive number")
    if args.keep_models and not args.uninstall:
        parser.error("--keep-models requires --uninstall")
    if args.install_only and args.uninstall:
        parser.error("--install-only and --uninstall cannot be combined")
    if args.harnesses == LIST_HARNESSES and (args.uninstall or args.install_only):
        parser.error("--harnesses without a value only lists; drop the flag")

    install_flags = {
        "--model": args.model,
        "--model-url": args.model_url,
        "--container": args.container,
        "--embedding-url": args.embedding_url,
        "--embedding-model": args.embedding_model,
        "--vector-store": args.vector_store,
        "--gpu": args.gpu,
        "--harnesses": args.harnesses,
        "--harness-scope": args.harness_scope,
        "--gitignore": args.gitignore,
        "--config-mode": args.config_mode,
        "--sweep-seconds": args.sweep_seconds,
    }
    if args.uninstall:
        conflicts = [name for name, value in install_flags.items() if value is not None]
        if args.wheel:
            conflicts.append("--wheel")
        if conflicts:
            parser.error("--uninstall does not accept " + ", ".join(conflicts))
    if args.install_only:
        conflicts = [name for name, value in install_flags.items() if value is not None]
        if args.config is not None:
            conflicts.append("--config")
        if conflicts:
            parser.error("--install-only does not accept " + ", ".join(conflicts))

    return SetupOptions(
        dry_run=args.dry_run,
        assume_yes=args.yes,
        config_path=args.config.expanduser() if args.config else None,
        repo_root=args.repo_root,
        model_url=args.model_url,
        model=args.model,
        gpu_backend=args.gpu,
        config_mode=args.config_mode,
        vector_store=args.vector_store,
        container=args.container,
        embedding_url=args.embedding_url,
        embedding_model=args.embedding_model,
        harnesses=args.harnesses,
        wheel=args.wheel,
        sweep_seconds=args.sweep_seconds,
        harness_scope=args.harness_scope,
        gitignore=args.gitignore,
        install_only=args.install_only,
        uninstall=args.uninstall,
        keep_models=args.keep_models,
    )
