"""Uninstall: reverse a setup run from the record the wizard wrote.

`~/.simple-ci/config.yaml` keeps a `setup.harnesses` row (`name` + `scope`) for
every installed MCP. Removal is record-driven: a harness whose config was never
recorded stays untouched. The rows carry no paths (ADR-015), so the entry files
are re-derived from the plugin at removal time.

The workspace is never touched — `<project>/.simple-ci/` (index and vectors) is
per-workspace state the server manages, not part of the install.
"""

from __future__ import annotations

import logging
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from simple_code_indexer import configfile
from simple_code_indexer.errors import ConfigError
from simple_code_indexer.harnesses import HarnessSpec, Scope, load_harnesses
from simple_code_indexer.setup_wizard import entries, install, provision
from simple_code_indexer.setup_wizard.prompts import Prompter
from simple_code_indexer.setup_wizard.provision import Runner

logger = logging.getLogger(__name__)

DEFAULT_SERVER_NAME = "simple-code-indexer"


@dataclass(frozen=True, slots=True)
class HarnessRecord:
    name: str
    scopes: tuple[str, ...]
    """The scopes this harness was installed at (the stored union, `Scope`).

    The record keeps no paths: entry locations are derived from the plugin at
    removal time (ADR-015), and a project entry is only reachable from the
    workspace it lives in.
    """


@dataclass(frozen=True, slots=True)
class InstallRecord:
    harnesses: tuple[HarnessRecord, ...] = ()


def read_record(config_path: Path) -> InstallRecord:
    """Parse the wizard bookkeeping; malformed or missing keys are `()`."""
    if not config_path.is_file():
        return InstallRecord()
    try:
        raw = configfile.load_config(config_path)
        setup = configfile.get_mapping(raw, "setup")
    except ConfigError:
        return InstallRecord()
    harnesses: list[HarnessRecord] = []
    items = setup.get("harnesses")
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not (isinstance(name, str) and name):
                continue
            raw_scope = item.get("scope")
            scopes = Scope.parse(raw_scope if isinstance(raw_scope, str) else "")
            harnesses.append(HarnessRecord(name, scopes))
    return InstallRecord(tuple(harnesses))


class Uninstaller:
    def __init__(
        self,
        *,
        home: Path | None = None,
        prompts: Prompter | None = None,
        runner: Runner | None = None,
        platform: str = sys.platform,
        config_path: Path | None = None,
        keep_models: bool = False,
        dry_run: bool = False,
        assume_yes: bool = False,
        server_name: str = DEFAULT_SERVER_NAME,
    ) -> None:
        self.home = (home or Path.home()).resolve()
        self.prompts = prompts or Prompter()
        self.runner = runner or Runner()
        self.platform = platform
        self.config_path = config_path
        self.keep_models = keep_models
        self.dry_run = dry_run
        self.assume_yes = assume_yes
        self.server_name = server_name
        self._failures = 0
        self._tool_env_pending = False

    def run(self) -> int:
        try:
            return self._run()
        except (ConfigError, OSError, TypeError, ValueError) as exc:
            self.prompts.say(f"\nUninstall failed: {exc}")
            return 1
        except KeyboardInterrupt:
            self.prompts.say("\nCancelled.")
            return 130

    # -- flow ------------------------------------------------------------

    def _run(self) -> int:
        config_path = self.config_path or configfile.global_config_path(self.home)
        self.prompts.say("simple-code-indexer uninstall")
        self.prompts.say(f"  home:   {self.home}")
        self.prompts.say(f"  config: {config_path}")
        if self.dry_run:
            self.prompts.say("  dry run: nothing will be deleted")
        self.prompts.say()

        record = read_record(config_path)
        compose_file = provision.compose_path(self.home)
        docker_dir = provision.global_dir(self.home) / provision.GLOBAL_DOCKER_DIRNAME
        model_dir = provision.model_dir(self.home)

        # T-3d: load plugins once for both the plan and the removal.
        specs_by_name = (
            {spec.name: spec for spec in load_harnesses()} if record.harnesses else {}
        )
        plan = self._plan(
            config_path=config_path,
            compose_file=compose_file,
            docker_dir=docker_dir,
            model_dir=model_dir,
            record=record,
            specs=specs_by_name,
        )
        if not plan:
            self.prompts.say("Nothing to remove.")
            return 0
        for line in plan:
            self.prompts.say(f"  - {line}")
        self.prompts.say()
        if self.dry_run:
            self.prompts.say("Dry run: nothing was deleted.")
            return 0
        if not self.assume_yes and not self.prompts.ask_yes_no(
            "Remove simple-code-indexer from this machine?", default=True
        ):
            self.prompts.say("Cancelled.")
            return 0

        harness_failures = self._remove_harnesses(record, specs_by_name)
        self._compose_down(compose_file)
        self._remove_tool_env()
        if harness_failures:
            self.prompts.say(
                f"Keeping {config_path} so a re-run can retry the harness edits."
            )
        else:
            self._delete_file(config_path, "config")
        self._delete_tree(docker_dir, "docker assets")
        if self.keep_models:
            if model_dir.is_dir():
                self.prompts.say(f"Kept the model cache: {model_dir}")
        else:
            self._delete_tree(model_dir, "model cache")
        self._prune_global()

        self.prompts.say()
        if self._failures:
            self.prompts.say(f"Uninstall finished with {self._failures} failure(s).")
            return 1
        if self._tool_env_pending:
            self.prompts.say(
                "Uninstalled everything except the tool environment. "
                f"Remove it after this exits: uv tool uninstall {install.TOOL_NAME}"
            )
            return 0
        self.prompts.say("Uninstalled. Restart your harnesses to drop the server.")
        return 0

    def _plan(
        self,
        *,
        config_path: Path,
        compose_file: Path,
        docker_dir: Path,
        model_dir: Path,
        record: InstallRecord,
        specs: dict[str, HarnessSpec] | None = None,
    ) -> list[str]:
        plan: list[str] = []
        specs = specs if specs is not None else {s.name: s for s in load_harnesses()}
        for item in record.harnesses:
            spec = specs.get(item.name)
            if spec is None:
                plan.append(
                    f"{item.name}: harness plugin not found; "
                    "its entries cannot be located"
                )
                continue
            for target in self._entry_files(spec, item):
                plan.append(f"remove the MCP entry from {target} ({item.name})")
        if compose_file.is_file():
            plan.append(f"stop the compose services from {compose_file}")
        tool_root = install.tool_env_root(self.runner)
        if tool_root is not None:
            if self._tool_env_is_self(tool_root):
                plan.append(
                    "remove the uv tool environment after this exits "
                    f"(uv tool uninstall {install.TOOL_NAME})"
                )
            else:
                plan.append(f"remove the uv tool environment ({install.TOOL_NAME})")
        if config_path.is_file():
            plan.append(f"delete {config_path}")
        if docker_dir.is_dir():
            plan.append(f"delete {docker_dir}")
        if model_dir.is_dir():
            if self.keep_models:
                plan.append(f"keep the model cache {model_dir}")
            else:
                plan.append(f"delete the model cache {model_dir}")
        return plan

    # -- steps -----------------------------------------------------------

    def _entry_files(self, spec: HarnessSpec, item: HarnessRecord) -> list[Path]:
        """The recorded entry's files, re-derived from the plugin (ADR-015)."""
        paths: list[Path] = []
        for scope in item.scopes:
            for target in entries.entry_targets(spec, scope, Path.cwd(), self.home):
                if entries.holds_entry(spec, target, self.server_name):
                    paths.append(target)
        return paths

    def _remove_harnesses(
        self, record: InstallRecord, specs_by_name: dict[str, HarnessSpec] | None = None
    ) -> int:
        """Remove the recorded entries; returns how many edits failed."""
        failures = 0
        specs = (
            specs_by_name
            if specs_by_name is not None
            else {s.name: s for s in load_harnesses()}
        )
        for item in record.harnesses:
            spec = specs.get(item.name)
            if spec is None:
                self.prompts.say(
                    f"{item.name}: harness plugin not found; "
                    "its entries cannot be located."
                )
                continue
            for scope in item.scopes:
                outcomes = entries.remove_everywhere(
                    spec,
                    scope=scope,
                    workspace=Path.cwd(),
                    home=self.home,
                    server_name=self.server_name,
                    runner=self.runner,
                    dry_run=self.dry_run,
                    say=self.prompts.say,
                )
                if not outcomes:
                    self.prompts.say(f"{item.name}: no entry to remove ({scope}).")
                for outcome in outcomes:
                    if not outcome.wrote:
                        self._failures += 1
                        failures += 1
                    elif outcome.path is not None:
                        install.prune_empty_dirs(outcome.path.parent, stop=self.home)
                    self.prompts.say(f"{item.name}: {outcome.detail}")
        return failures

    def _compose_down(self, compose_file: Path) -> None:
        if not compose_file.is_file():
            return
        if not provision.docker_available(self.runner):
            self.prompts.say(
                "Docker is not running; leaving the containers alone "
                "(delete them by hand if they still run)."
            )
            return
        ok, detail = provision.compose_down(self.runner, compose_file)
        if ok:
            self.prompts.say("Stopped the compose services.")
        else:
            self.prompts.say(
                "Docker could not stop the compose services"
                + (f": {detail}" if detail else "")
            )

    def _tool_env_is_self(self, root: Path) -> bool:
        """Whether this process is executing out of the tool environment.

        Windows locks the image of a running executable, so `uv tool uninstall`
        fails with `Access is denied` on the ``Scripts`` directory of the
        environment that is running it. POSIX unlinks a running executable
        happily, so only Windows has to defer the removal.
        """
        if self.platform != "win32":
            return False
        return install.running_from_env(root)

    def _remove_tool_env(self) -> None:
        root = install.tool_env_root(self.runner)
        if root is None:
            return
        if not self._tool_env_is_self(root):
            install.remove_tool(self.runner, self.prompts.say)
            return
        self._tool_env_pending = True
        self.prompts.say(
            "This command is running from the tool environment, so Windows "
            "cannot delete it while it runs."
        )
        self.prompts.say(f"After it exits, run: uv tool uninstall {install.TOOL_NAME}")

    def _delete_tree(self, path: Path | None, label: str) -> None:
        if path is None or not path.is_dir():
            return
        try:
            shutil.rmtree(path)
        except OSError as exc:
            self.prompts.say(f"Could not delete the {label} ({path}): {exc}")
            self._failures += 1
            return
        self.prompts.say(f"Deleted the {label}: {path}")

    def _delete_file(self, path: Path, label: str) -> None:
        if not path.is_file():
            return
        try:
            path.unlink()
        except OSError as exc:
            self.prompts.say(f"Could not delete the {label} ({path}): {exc}")
            self._failures += 1
            return
        self.prompts.say(f"Deleted the {label}: {path}")

    def _prune_global(self) -> None:
        global_dir = provision.global_dir(self.home)
        model_dir = global_dir / provision.GLOBAL_MODEL_DIRNAME
        if self.keep_models and model_dir.is_dir():
            return
        try:
            global_dir.rmdir()
        except OSError:
            return
        self.prompts.say(f"Deleted {global_dir}")
