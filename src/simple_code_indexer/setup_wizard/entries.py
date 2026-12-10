"""Write one harness entry through the client's own CLI, else merge its config.

The ladder, per harness and per scope (ADR-022):

1. **Client CLI** — the plugin's ``cli_add`` builds an argv; the binary must be
   on ``PATH``. This is the standard way to add a server and stays correct when
   a client changes its file format.
2. **Manual merge** — CLI missing, unsupported for the scope, non-zero exit, or
   the entry does not verify afterwards: ``write.install`` merges the same entry
   into the config file (backup, validation, atomic write).
3. **Global fallback** — the client has no project config at all (Goose, Claude
   Desktop): its *global* entry is written, unpinned, and the caller warns.

All per-client knowledge lives in ``harnesses/<client>.py``; this module never
inspects a harness name.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from simple_code_indexer.harnesses import (
    HARNESS_FLAG,
    HarnessSpec,
    Scope,
    _json,
    _toml,
    _yaml,
    entry_argv,
    expand_config_path,
    harness_flag,
    pinned_command,
    spawnable,
)
from simple_code_indexer.setup_wizard import write
from simple_code_indexer.setup_wizard.provision import Runner

logger = logging.getLogger(__name__)

CLI_TIMEOUT_S = 60.0

VIA_CLI = "cli"
VIA_CONFIG = "config"
NOT_WRITTEN = "skipped"


@dataclass(frozen=True, slots=True)
class EntryOutcome:
    """How an entry was written, where, and enough detail for the wizard."""

    kind: str
    scope: str
    path: Path | None = None
    detail: str = ""

    @property
    def wrote(self) -> bool:
        return self.kind != NOT_WRITTEN

    @property
    def fell_back_to_global(self) -> bool:
        return self.scope == Scope.GLOBAL and self.kind != NOT_WRITTEN


def scope_for(spec: HarnessSpec, scope: str) -> str:
    """The scope an entry will actually be written at.

    A client with no project config (`goose`, `claude_desktop`) can only be
    installed globally; the caller warns when this differs from the request.
    """
    return scope if spec.supports(scope) else Scope.GLOBAL


def launch_argv(
    spec: HarnessSpec, command: list[str], scope: str, workspace: Path
) -> list[str]:
    """The argv an entry for `spec` carries at `scope` — the one place it is built.

    A project entry is pinned to its workspace (ADR-022), and a plugin with a
    ``resolve_workspace`` hook also names itself, because the server must know
    which plugin may publish a workspace (ADR-018, ADR-024). Everything else is
    the plain server command; no entry carries environment variables.
    """
    argv = (
        pinned_command(command, workspace) if scope == Scope.PROJECT else list(command)
    )
    if spec.workspace_resolver is not None:
        argv = harness_flag(argv, spec.name)
    return argv


def cli_target(
    spec: HarnessSpec, scope: str, workspace: Path, home: Path | None
) -> Path | None:
    """The file `spec.cli_add` writes at `scope`, or None when it has no CLI.

    Most clients write their own config path, so this returns that candidate.
    Cursor is the exception: `--add-mcp` edits the profile settings file, and
    the returned path is what the wizard must record instead of
    `~/.cursor/mcp.json`.
    """
    if spec.cli_add is None:
        return None
    pattern = spec.cli_target(scope) if spec.cli_target is not None else None
    if pattern is None:
        return write.choose_target(spec, scope, workspace, home)
    return expand_config_path(pattern, workspace, home)


def entry_targets(
    spec: HarnessSpec, scope: str, workspace: Path, home: Path | None
) -> list[Path]:
    """Every file an entry for `spec` at `scope` may live in, CLI target first.

    The install record stores no paths (local state never enters the global
    config, ADR-015), so cleanup and repin re-derive the targets here: the
    client CLI's own file (Cursor writes the profile settings file) plus the
    plugin's config candidates for the scope.
    """
    targets: list[Path] = []
    seen: set[Path] = set()
    cli = cli_target(spec, scope, workspace, home)
    candidates = ([cli] if cli is not None else []) + list(
        spec.candidates(scope, workspace, home)
    )
    for path in candidates:
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            targets.append(path)
    return targets


def _verify_cli_result(
    spec: HarnessSpec,
    path: Path,
    scope: str,
    server_name: str,
    workspace: Path,
) -> str | None:
    """Check that the CLI really wrote the entry it claimed to add.

    A CLI can report success and write a different file, or write under a
    different root key (Cursor's profile settings use `mcp.servers`), so the
    path is read back before it is recorded. A miss is a warning, not a
    failure: the caller still gets the path to record.
    """
    if not path.is_file():
        return f"{path} does not exist"
    root_key = spec.cli_root_key or spec.root_key
    if root_key is None:
        return None
    stored = read_entry_at(path, spec.format, root_key, server_name)
    if stored is None:
        return f"no {server_name!r} entry in {path}"
    pinned = pinned_workspace(entry_argv(stored))
    if scope == Scope.PROJECT:
        if pinned is None or not _same_workspace(pinned, workspace):
            return f"the entry in {path} is not pinned to {workspace}"
    elif pinned is not None:
        return f"the global entry in {path} carries a workspace pin"
    return None


def _same_workspace(pinned: str, workspace: Path) -> bool:
    """True when the entry's pin names exactly the requested workspace (F-28)."""
    try:
        return Path(pinned).resolve() == workspace.resolve()
    except OSError:
        return pinned == str(workspace)


def read_entry_at(
    path: Path, fmt: str, root_key: str, server_name: str
) -> dict[str, Any] | None:
    """One entry from `path`, read at an explicit format and root key."""
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
        if fmt == "toml":
            import tomllib

            document: Any = tomllib.loads(text)
        elif fmt == "yaml":
            document = _yaml.parse(text)
        else:
            document = _json.parse(text)
    except (OSError, ValueError):
        return None
    node: Any = document
    for part in root_key.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    entry = node.get(server_name) if isinstance(node, dict) else None
    return entry if isinstance(entry, dict) else None


def install_entry(
    spec: HarnessSpec,
    *,
    scope: str,
    workspace: Path,
    home: Path | None,
    server_name: str,
    command: list[str],
    env: dict[str, str],
    runner: Runner,
    dry_run: bool,
    say: Callable[[str], None],
    target: Path | None = None,
) -> EntryOutcome:
    """Install `spec`'s server entry in `scope`, using the client CLI when it can.

    `target` pins the exact file (a recorded config); otherwise the first
    existing candidate for the effective scope is used, else the first one for
    the platform. When the client CLI writes somewhere else, the outcome names
    *that* file, so the caller records a path it can clean up later.
    """
    effective = scope_for(spec, scope)
    pinned = launch_argv(spec, command, effective, workspace)
    entry = spec.entry(pinned, env)
    explicit = target is not None
    if target is None:
        target = write.choose_target(spec, effective, workspace, home)
    if target is None:
        return EntryOutcome(
            NOT_WRITTEN, effective, detail=f"{spec.label} has no config path"
        )

    argv = _resolve_cli_argv(
        spec,
        _cli_argv(spec, effective, workspace, server_name, pinned, entry),
        runner,
    )
    cli_ready = argv is not None
    written = target
    if cli_ready:
        candidate = cli_target(spec, effective, workspace, home) or target
        if explicit and candidate.resolve() != target.resolve():
            # An explicit target (a recorded entry being repinned) must be edited
            # in place: letting the client CLI run would rewrite its own profile
            # and leave the recorded file stale.
            cli_ready = False
        else:
            written = candidate

    if dry_run:
        if cli_ready:
            assert argv is not None
            return EntryOutcome(
                VIA_CLI, effective, written, "Would run: " + " ".join(argv)
            )
        snippet = spec.render("", name=server_name, command=pinned, env=env)
        return EntryOutcome(
            VIA_CONFIG, effective, target, f"Would update {target}:\n{snippet}"
        )

    if argv is not None and cli_ready:
        detail = _run_cli(argv, workspace, runner, say)
        if detail is not None:
            problem = _verify_cli_result(
                spec, written, effective, server_name, workspace
            )
            suffix = f" (warning: {problem})" if problem else ""
            return EntryOutcome(VIA_CLI, effective, written, detail + suffix)

    try:
        write.install(spec, target, server_name, pinned, env)
    except (TypeError, ValueError, OSError) as exc:
        return EntryOutcome(
            NOT_WRITTEN, effective, target, f"Could not update {target}: {exc}"
        )
    problem = verify(spec, target, effective, server_name, workspace)
    if problem is not None:
        return EntryOutcome(
            VIA_CONFIG, effective, target, f"updated {target} ({problem})"
        )
    return EntryOutcome(VIA_CONFIG, effective, target, f"updated {target}")


def remove_entry(
    spec: HarnessSpec,
    *,
    scope: str,
    workspace: Path,
    home: Path | None,
    server_name: str,
    runner: Runner,
    dry_run: bool,
    say: Callable[[str], None],
    target: Path | None = None,
) -> EntryOutcome:
    """Remove the entry at `scope`; a no-op when the file or entry is absent.

    The client's remove command is tried first (it knows about its own
    bookkeeping, such as OAuth tokens) and a failure falls through to the file
    merge, so a stale CLI never blocks cleanup. `target` names the recorded
    file when there is one.
    """
    effective = scope_for(spec, scope)
    argv = _resolve_cli_argv(
        spec, _remove_argv(spec, effective, workspace, server_name), runner
    )

    if argv is not None:
        if dry_run:
            return EntryOutcome(
                VIA_CLI, effective, detail="Would run: " + " ".join(argv)
            )
        result = runner.run(
            _spawnable([runner.which(argv[0]) or argv[0], *argv[1:]]),
            timeout=CLI_TIMEOUT_S,
            cwd=workspace,
        )
        if result.returncode == 0:
            return EntryOutcome(VIA_CLI, effective, detail=f"removed with {argv[0]}")

    if target is None:
        target = write.choose_target(spec, effective, workspace, home)
    if target is None:
        return EntryOutcome(
            NOT_WRITTEN, effective, detail=f"{spec.label} has no config path"
        )
    if dry_run:
        return EntryOutcome(
            VIA_CONFIG, effective, target, f"Would remove the entry from {target}"
        )
    try:
        removed = write.remove(spec, target, server_name)
    except (TypeError, ValueError, OSError) as exc:
        say(f"Could not update {target}: {exc}")
        return EntryOutcome(NOT_WRITTEN, effective, target, str(exc))
    if not removed:
        return EntryOutcome(NOT_WRITTEN, effective, target, f"no entry in {target}")
    write.remove_backups(target)
    return EntryOutcome(
        VIA_CONFIG, effective, target, f"removed the entry from {target}"
    )


def remove_everywhere(
    spec: HarnessSpec,
    *,
    scope: str,
    workspace: Path,
    home: Path | None,
    server_name: str,
    runner: Runner,
    dry_run: bool,
    say: Callable[[str], None],
) -> list[EntryOutcome]:
    """Remove the entry from every file at `scope` that holds it.

    The install record stores no paths (ADR-015), so cleanup re-derives the
    candidate files from the plugin and strips the entry from each one that has
    it. The client's remove command runs once first (it knows its own
    bookkeeping), then every file is merged clean regardless — an entry can
    live in both the CLI's file and a merged one. Outcomes cover what changed
    or failed; a file without the entry is skipped silently.
    """
    effective = scope_for(spec, scope)
    outcomes: list[EntryOutcome] = []
    argv = _resolve_cli_argv(
        spec, _remove_argv(spec, effective, workspace, server_name), runner
    )
    if argv is not None:
        if dry_run:
            outcomes.append(
                EntryOutcome(VIA_CLI, effective, detail="Would run: " + " ".join(argv))
            )
        else:
            executable = runner.which(argv[0]) or argv[0]
            result = runner.run(
                _spawnable([executable, *argv[1:]]),
                timeout=CLI_TIMEOUT_S,
                cwd=workspace,
            )
            if result.returncode == 0:
                outcomes.append(
                    EntryOutcome(VIA_CLI, effective, detail=f"removed with {argv[0]}")
                )
    for target in entry_targets(spec, effective, workspace, home):
        if not target.is_file():
            continue
        if dry_run:
            if holds_entry(spec, target, server_name):
                outcomes.append(
                    EntryOutcome(
                        VIA_CONFIG,
                        effective,
                        target,
                        f"Would remove the entry from {target}",
                    )
                )
            continue
        try:
            removed = write.remove(spec, target, server_name)
        except (TypeError, ValueError, OSError) as exc:
            say(f"Could not update {target}: {exc}")
            outcomes.append(EntryOutcome(NOT_WRITTEN, effective, target, str(exc)))
            continue
        if not removed:
            continue
        write.remove_backups(target)
        outcomes.append(
            EntryOutcome(
                VIA_CONFIG, effective, target, f"removed the entry from {target}"
            )
        )
    return outcomes


def holds_entry(spec: HarnessSpec, path: Path, server_name: str) -> bool:
    """Whether `path` stores this server's entry.

    `spec.remove` is the oracle: it returns None when the entry is not there,
    and it knows every root the plugin writes under — a CLI-written entry lives
    under `cli_root_key` (Cursor's settings file uses `mcp.servers`), a merged
    one under `root_key`, and a TOML plugin owns a marker block.
    """
    if not path.is_file():
        return False
    try:
        existing = path.read_text(encoding="utf-8")
        return spec.remove(existing, name=server_name) is not None
    except (OSError, TypeError, ValueError):
        return False


def entry_pin(spec: HarnessSpec, path: Path, server_name: str) -> str | None:
    """The `--workspace` pin the entry at `path` carries, or None.

    A repin preserves the pin from the entry itself: the record stores no
    workspace (ADR-015) and the entry is where the pin belongs (ADR-022).
    """
    entry = read_entry(spec, path, server_name)
    return pinned_workspace(entry_argv(entry)) if entry is not None else None


def verify(
    spec: HarnessSpec,
    path: Path,
    scope: str,
    server_name: str,
    workspace: Path,
) -> str | None:
    """None when `path` holds a usable entry, else why not.

    A project entry must carry the pin; a global entry must not (ADR-015).
    A resolver-owning plugin must name itself with ``--harness`` and no entry
    may carry environment variables (ADR-024). This is a warning, not a
    rejection: a client that rewrote the entry its own way still gets reported
    accurately rather than silently accepted.
    """
    entry = read_entry(spec, path, server_name)
    if entry is None:
        return f"no {server_name!r} entry"
    argv = entry_argv(entry)
    if not argv:
        return "the entry has no launch command"
    pinned = pinned_workspace(argv)
    if scope == Scope.PROJECT and (
        pinned is None or not _same_workspace(pinned, workspace)
    ):
        return f"the entry is not pinned to {workspace}"
    if scope != Scope.PROJECT and pinned is not None:
        return f"the global entry is pinned to {pinned}"
    if spec.workspace_resolver is not None and spec.name not in _harness_names(argv):
        return f"the entry does not name its harness ({HARNESS_FLAG} {spec.name})"
    if _entry_env(entry):
        return "the entry carries environment variables; pass a flag instead"
    return None


def _harness_names(argv: list[str]) -> set[str]:
    """Every value passed as `--harness`, in both spellings."""
    names: set[str] = set()
    for index, item in enumerate(argv):
        if item == HARNESS_FLAG and index + 1 < len(argv):
            names.add(argv[index + 1])
        elif item.startswith(HARNESS_FLAG + "="):
            names.add(item.partition("=")[2])
    return names


def _entry_env(entry: dict[str, Any]) -> dict[str, Any]:
    """The entry's environment block, whichever key this client spells it with."""
    for key in ("env", "environment", "envs"):
        value = entry.get(key)
        if isinstance(value, dict) and value:
            return value
    return {}


def read_entry(
    spec: HarnessSpec, path: Path, server_name: str
) -> dict[str, Any] | None:
    """This server's entry as stored in `path`, or None.

    A TOML plugin owns a marker block instead of a root-keyed node (Codex), so
    its entry is read from that block.
    """
    if not path.is_file():
        return None
    if spec.format == "toml":
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return None
        return _toml.read(text, name=server_name)
    for key in dict.fromkeys(k for k in (spec.root_key, spec.cli_root_key) if k):
        entry = read_entry_at(path, spec.format, key, server_name)
        if entry is not None:
            return entry
    return None


def pinned_workspace(argv: list[str]) -> str | None:
    """The `--workspace` value in `argv`, or None when it carries no pin."""
    for index, item in enumerate(argv):
        if item == "--workspace" and index + 1 < len(argv):
            return argv[index + 1]
        if item.startswith("--workspace="):
            return item.partition("=")[2]
    return None


def _run_cli(
    argv: list[str],
    workspace: Path,
    runner: Runner,
    say: Callable[[str], None],
) -> str | None:
    """Run the client's add command; None when it failed (caller merges instead)."""
    executable = runner.which(argv[0]) or argv[0]
    result = runner.run(
        _spawnable([executable, *argv[1:]]), timeout=CLI_TIMEOUT_S, cwd=workspace
    )
    if result.returncode == 0:
        return "added with " + " ".join(argv[:3])
    lines = (result.stderr or result.stdout).strip().splitlines()
    reason = f": {lines[0]}" if lines else ""
    say(f"{argv[0]} could not add the server{reason}; writing the config file instead.")
    return None


def _spawnable(argv: list[str]) -> list[str]:
    """Route a Windows `.cmd`/`.bat` shim through `cmd /c` (see `spawnable`).

    Kept as a module-local name because tests patch and assert on it here.
    """
    return spawnable(argv)


def _resolve_cli_argv(
    spec: HarnessSpec, argv: list[str] | None, runner: Runner
) -> list[str] | None:
    """Walk argv0 then `spec.cli_binaries` for a binary on PATH (F-28).

    The plugin's hardcoded argv0 wins when present; otherwise the declared
    CLI_BINARIES order is tried (e.g. `opencode` -> `opencode-cli`,
    `cmdc` -> `command-code`), and the chosen name becomes the new argv0.
    """
    if argv is None:
        return None
    seen: set[str] = set()
    for candidate in (argv[0], *spec.cli_binaries):
        if candidate in seen:
            continue
        seen.add(candidate)
        if runner.which(candidate) is not None:
            return [candidate, *argv[1:]]
    return None


def _cli_argv(
    spec: HarnessSpec,
    scope: str,
    workspace: Path,
    server_name: str,
    command: list[str],
    entry: dict[str, Any],
) -> list[str] | None:
    if spec.cli_add is None:
        return None
    try:
        return spec.cli_add(scope, workspace, server_name, command, entry)
    except Exception:
        logger.warning("%s cli_add failed", spec.name, exc_info=True)
        return None


def _remove_argv(
    spec: HarnessSpec, scope: str, workspace: Path, server_name: str
) -> list[str] | None:
    if spec.cli_remove is None:
        return None
    try:
        return spec.cli_remove(scope, workspace, server_name)
    except Exception:
        logger.warning("%s cli_remove failed", spec.name, exc_info=True)
        return None
