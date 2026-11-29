"""Interactive setup wizard (invoked by the repo-root `setup.py`).

Everything external is injectable (`prompts`, `runner`, `http`) so the tests run
hermetically: no Docker, no network, no `input()`.

One global config (`~/.simple-ci/config.yaml`) drives every workspace; the
installed copy under the per-user app directory is what harnesses launch.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from simple_code_indexer import (
    configfile,
    logging_setup,
    model_prompts,
    sqlite_vec_store,
)
from simple_code_indexer.config import VECTOR_STORES
from simple_code_indexer.errors import ConfigError
from simple_code_indexer.harnesses import (
    HarnessSpec,
    Scope,
    load_harnesses,
)
from simple_code_indexer.harnesses._probe import Detection
from simple_code_indexer.setup_wizard import (
    catalog,
    entries,
    gitignore,
    gpu,
    install,
    probe,
    provision,
    uninstall,
    write,
)
from simple_code_indexer.setup_wizard.prereqs import gpu_runtime_hint, install_docker
from simple_code_indexer.setup_wizard.prompts import Prompter

SERVER_NAME = "simple-code-indexer"
LIST_HARNESSES = "__list_harnesses__"
"""`--harnesses` const: print the detection table and exit, writing nothing."""
DEFAULT_EMBED_URL = "http://localhost:8080"
DEFAULT_EMBED_MODEL = "embeddinggemma-2"
DEFAULT_EMBED_DIM = 768
DEFAULT_STARTUP_TIMEOUT_S = 120.0
DEFAULT_SWEEP_SECONDS = 300.0


class SetupAborted(Exception):
    """A user-visible abort; `run()` converts it to exit code 1."""


@dataclass(frozen=True, slots=True)
class ExistingSetup:
    embedding: dict[str, Any]
    backend: str
    qdrant: dict[str, Any] | None
    sweep_seconds: float


def _sweep_from_raw(raw: dict[str, Any]) -> float:
    """The sweep interval a config requests; 0 when absent or invalid."""
    value = raw.get("sweep_seconds")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return max(0.0, float(value))


def _default_repo_root() -> Path | None:
    """The source checkout, when the running package *is* that checkout.

    Detection is deliberately strict: the parent must contain this package's own
    module tree, and that tree must be the one this module executes from. A plain
    `pyproject.toml` search is not enough, because an installed package almost
    always lives inside *some* project (`.venv/Lib/site-packages/...`), and
    adopting that project would make the wizard build and install the wrong tree.
    Requiring the tree to contain this file also rejects a project that merely
    holds a `src/simple_code_indexer/` sibling. A wheel has no `src/` beside it,
    so this returns None there. Never fall back to `Path.cwd()`: the cwd is the
    user's project, which is what gets indexed, not what gets installed.
    """
    here = Path(__file__).resolve()
    for parent in here.parents:
        tree = (parent / "src" / "simple_code_indexer").resolve()
        if tree in here.parents:
            return parent
    return None


def _stored_prompt(
    section: dict[str, Any], key: str, default: str | None
) -> str | None:
    """Explicit config value (empty disables) else the model default."""
    if key in section:
        raw = section[key]
        if isinstance(raw, str):
            return raw.strip() or None
    return default


def _pinned(
    spec: HarnessSpec, command: list[str], scope: str, workspace: Path
) -> list[str]:
    """The argv an entry for `spec` carries; delegates to the one builder."""
    return entries.launch_argv(spec, command, scope, workspace)


def _detection_suffix(found: Detection | None) -> str:
    """The menu label's reason, so an ORed fallback is never silent.

    `cli` means the binary answered its probe; `dir` means only a config
    directory was found, which is all an extension-only harness can offer.
    """
    if found is None:
        return ""
    return f" — detected: {found.detail}"


def _detection_table(specs: list[HarnessSpec], home: Path, runner: object) -> list[str]:
    """The `setup --harnesses` report: every plugin, its proof and its scope."""
    rows = [f"{'harness':16} {'label':22} {'detected':32} config"]
    for spec in specs:
        found = spec.detection(home, runner)  # type: ignore[arg-type]
        state = f"{found.state}: {found.detail}" if found else "-"
        scope = "global" if not spec.local_configs else "global + project"
        rows.append(
            f"{spec.name:16} {spec.label[:22]:22} {state[:32]:32} "
            f"{spec.global_configs[0]} ({scope})"
        )
    return rows


def _record(spec: HarnessSpec, scopes: Iterable[str]) -> dict[str, str]:
    """One `setup.harnesses` row: name and the union of installed scopes.

    The row never carries a path — entry locations are re-derived from the
    plugin when needed, because the global config must hold no local state
    (ADR-015).
    """
    return {"name": spec.name, "scope": Scope.format(scopes)}


def _entry_message(spec: HarnessSpec, outcome: entries.EntryOutcome) -> str:
    """One user-facing line per harness, naming the scope and the writer."""
    where = "global" if outcome.scope == Scope.GLOBAL else "project"
    if not outcome.wrote:
        return f"{spec.label} ({where}): {outcome.detail}"
    line = f"{spec.label} ({where}): {outcome.detail}"
    if outcome.fell_back_to_global and not spec.supports(Scope.PROJECT):
        line += " — this client has no project-level MCP config"
    return line


class Wizard:
    def __init__(
        self,
        *,
        cwd: Path | None = None,
        home: Path | None = None,
        repo_root: Path | None = None,
        prompts: Prompter | None = None,
        runner: provision.Runner | None = None,
        http: probe.Http | None = None,
        dry_run: bool = False,
        assume_yes: bool = False,
        config_path: Path | None = None,
        model_url: str | None = None,
        model: str | None = None,
        gpu_backend: str | None = None,
        platform: str = sys.platform,
        config_mode: str | None = None,
        vector_store: str | None = None,
        container: str | None = None,
        embedding_url: str | None = None,
        embedding_model: str | None = None,
        harnesses: str | None = None,
        editable: bool = True,
        sweep_seconds: float | None = None,
        harness_scope: str | None = None,
        gitignore: bool | None = None,
    ) -> None:
        self.cwd = (cwd or Path.cwd()).resolve()
        self.home = (home or Path.home()).resolve()
        self.repo_root = repo_root.resolve() if repo_root is not None else None
        self.prompts = prompts or Prompter()
        self.runner = runner or provision.Runner()
        self.http = http or probe.Http()
        self.dry_run = dry_run
        self.assume_yes = assume_yes
        self.config_path = config_path
        self.model_url = model_url
        self.model = model
        self.gpu_backend = gpu_backend
        self.platform = platform
        self.config_mode = config_mode
        self.vector_store = vector_store
        self.container = container
        self.embedding_url = embedding_url
        self.embedding_model = embedding_model
        self.harnesses = harnesses
        self.editable = editable
        self.sweep_seconds = sweep_seconds
        self.harness_scope = harness_scope
        self.gitignore = gitignore
        self._docker_checked: bool | None = None
        self._written_harnesses: list[tuple[HarnessSpec, Path]] = []
        self._record_tool_env: Path | None = None
        self._record_install_kind: str | None = None
        self._record_harnesses: list[dict[str, str]] = []

    def run(self) -> int:
        try:
            self._banner()
            self._load_install_record()
            self._step_docker()
            reused = self._step_existing_config()
            if reused is None:
                embedding = self._step_embedding()
                backend = self._step_vector_store()
                qdrant = self._step_qdrant() if backend == "qdrant" else None
                sweep_seconds = self._step_sweep()
            else:
                embedding = reused.embedding
                backend = reused.backend
                qdrant = reused.qdrant
                # Reused settings are not asked again; --sweep-seconds still wins.
                sweep_seconds = (
                    reused.sweep_seconds
                    if self.sweep_seconds is None
                    else self.sweep_seconds
                )
            install_result = self._step_install()
            self._step_harnesses(install_result)
            config_paths = self._write_global_config(
                embedding, backend, qdrant, sweep_seconds
            )
            self._summary(
                embedding,
                backend,
                qdrant,
                config_paths,
                install_result,
                sweep_seconds,
            )
            return 0
        except SetupAborted as exc:
            self.prompts.say(f"\nSetup aborted: {exc}")
            return 1
        except (ConfigError, OSError, TypeError, ValueError) as exc:
            self.prompts.say(f"\nSetup failed: {exc}")
            return 1
        except KeyboardInterrupt:
            self.prompts.say("\nCancelled.")
            return 130

    # -- prompts ---------------------------------------------------------

    def _ask_yes_no(self, question: str, *, default: bool = True) -> bool:
        if self.assume_yes:
            return default
        return self.prompts.ask_yes_no(question, default=default)

    def _ask_choice(
        self,
        question: str,
        options: list[str],
        *,
        default: int = 0,
        search: bool = False,
    ) -> int:
        if self.assume_yes:
            return default
        return self.prompts.ask_choice(
            question, options, default=default, search=search
        )

    def _ask_text(
        self,
        question: str,
        *,
        default: str | None = None,
        allow_empty: bool = False,
        secret: bool = False,
    ) -> str:
        if self.assume_yes and default is not None:
            return default
        return self.prompts.ask_text(
            question,
            default=default,
            allow_empty=allow_empty,
            secret=secret,
        )

    def _ask_multi(
        self,
        question: str,
        options: list[str],
        *,
        default: list[int],
    ) -> list[int]:
        if self.assume_yes:
            return list(default)
        return self.prompts.ask_multi(question, options, default=default)

    def _ask_harness_multi(
        self,
        question: str,
        options: list[str],
        *,
        default: list[int],
        detected: list[int],
    ) -> list[int]:
        """Harness selection with the "select all detected" / "unselect all" rows."""
        if self.assume_yes:
            return list(default)
        return self.prompts.ask_harness_multi(
            question, options, default=default, detected=detected
        )

    # -- steps -----------------------------------------------------------

    def _banner(self) -> None:
        self.prompts.say("simple-code-indexer setup")
        self.prompts.say(f"  project: {self.cwd}")
        self.prompts.say(f"  home:    {self.home}")
        if self.dry_run:
            self.prompts.say("  dry run: no files, containers, or downloads")
        self.prompts.say()

    def _step_docker(self) -> bool:
        if self.dry_run:
            self.prompts.say("Would check Docker and offer to install it when missing.")
            return True
        if provision.docker_available(self.runner):
            self._docker_checked = True
            return True
        if self.runner.which("docker") is not None:
            self.prompts.say("Docker is installed, but its daemon is not running.")
            if self._ask_yes_no("Start Docker now?", default=True):
                provision.start_docker_daemon(self.runner, platform=self.platform)
                self.prompts.say("Waiting for Docker to become ready ...")
                provision.wait_until(
                    lambda: provision.docker_available(self.runner), timeout=120.0
                )
            if provision.docker_available(self.runner):
                self._docker_checked = True
                return True
            self.prompts.say(
                "Docker is still unavailable; continuing without it. Start Docker "
                "and re-run setup.py to use Docker-backed services."
            )
            self._docker_checked = False
            return False
        self.prompts.say("Docker is not installed.")
        if not self._ask_yes_no("Install Docker now?", default=True):
            self.prompts.say(
                "Continuing without Docker; only an existing embedding server URL "
                "can be used."
            )
            self._docker_checked = False
            return False
        if install_docker(self.runner, platform=self.platform, output=self.prompts.say):
            self.prompts.say("Waiting for Docker to become ready ...")
            provision.wait_until(
                lambda: provision.docker_available(self.runner), timeout=180.0
            )
        self._docker_checked = provision.docker_available(self.runner)
        if not self._docker_checked:
            self.prompts.say(
                "Docker is still unavailable. Install it later and re-run setup.py "
                "to use Docker-backed services."
            )
        return self._docker_checked

    def _docker_ready(self) -> bool:
        if self._docker_checked is None:
            self._docker_checked = provision.docker_available(self.runner)
        if not self._docker_checked:
            self.prompts.say("Docker is unavailable; skipping Docker-backed options.")
        return self._docker_checked

    def _step_existing_config(self) -> ExistingSetup | None:
        if self.config_path is not None and not self.config_path.is_file():
            return None
        if (
            self.model is not None
            or self.container is not None
            or self.embedding_url is not None
        ):
            return None
        path = self.config_path or self._global_config_path()
        if not path.is_file():
            return None
        try:
            raw = configfile.load_config(path)
            embedding = configfile.get_mapping(raw, "embedding")
            base_url = configfile.get_str(embedding, "base_url", where="embedding")
            model = configfile.get_str(embedding, "model", where="embedding")
            dim = configfile.get_int(embedding, "dim", where="embedding") or 0
            api_key = configfile.get_str(embedding, "api_key", where="embedding")
            service_raw = configfile.get_mapping(embedding, "service")
            setup = configfile.get_mapping(raw, "setup")
            backend = self._vector_store_from_raw(raw)
            qdrant_raw = configfile.get_mapping(raw, "qdrant")
        except ConfigError as exc:
            self.prompts.say(f"Could not read {path}: {exc}")
            if self._ask_yes_no("Reconfigure from scratch?", default=True):
                return None
            raise SetupAborted(str(exc)) from exc
        if base_url is None or model is None:
            self.prompts.say(f"{path} has no embedding.base_url/model; reconfiguring.")
            return None
        sweep_seconds = _sweep_from_raw(raw)
        self.prompts.say(f"Global config: {path}")
        self.prompts.say(f"  embedding:    {model} ({dim or '?'}-dim) at {base_url}")
        self.prompts.say(f"  vector store: {backend}")
        if service_raw.get("container"):
            self.prompts.say(f"  container:    {service_raw['container']}")
        if sweep_seconds > 0:
            self.prompts.say(f"  sweep:        every {sweep_seconds:.0f} s")
        choice = 0
        if self.config_mode is None:
            while True:
                choice = self._ask_choice(
                    "A global config already exists. What should I do?",
                    [
                        "Use the existing settings and continue",
                        "Reconfigure embedding and vector store",
                        "Show the config file",
                        "Cancel",
                    ],
                    default=0,
                )
                if choice == 2:
                    self.prompts.say(path.read_text(encoding="utf-8"))
                    continue
                break
        elif self.config_mode == "reconfigure":
            choice = 1
        if choice == 3:
            raise SetupAborted("user cancelled")
        if choice == 1:
            return None
        default_query, default_document = model_prompts.defaults_for_model(model)
        result: dict[str, Any] = {
            "base_url": base_url.rstrip("/"),
            "model": model,
            "dim": dim,
            "api_key": api_key or None,
            "query_prefix": _stored_prompt(embedding, "query_prefix", default_query),
            "document_prefix": _stored_prompt(
                embedding, "document_prefix", default_document
            ),
            "service": dict(service_raw) if service_raw else None,
            "model_key": configfile.get_str(setup, "model_key", where="setup"),
            "model_file": configfile.get_str(setup, "model_file", where="setup"),
            "gpu": configfile.get_str(setup, "gpu", where="setup"),
        }
        qdrant_value: dict[str, Any] | None = None
        if backend == "qdrant":
            qdrant_value = dict(qdrant_raw)
            qdrant_value.setdefault("url", "http://localhost:6333")
        if self.dry_run:
            self.prompts.say(f"Would reuse {base_url} ({model}).")
            return ExistingSetup(result, backend, qdrant_value, sweep_seconds)
        probed = probe.embedding_dim(self.http, base_url, model, result["api_key"])
        if probed is None and service_raw.get("container"):
            container = provision.container_name_for(
                self.runner,
                str(service_raw["container"]),
                compose_file=(
                    Path(str(service_raw["compose_file"]))
                    if service_raw.get("compose_file")
                    else provision.compose_path(self.home)
                ),
                service=provision.EMBED_SERVICE,
            )
            if container != str(service_raw["container"]):
                self.prompts.say(
                    f"Container {service_raw['container']} was renamed to "
                    f"{container}; updating the config."
                )
                result["service"] = {**service_raw, "container": container}
            self.prompts.say(f"{base_url} is not answering; starting {container}.")
            provision.start_container(self.runner, container)
            provision.wait_until(
                lambda: (
                    probe.embedding_dim(self.http, base_url, model, result["api_key"])
                    is not None
                ),
                timeout=DEFAULT_STARTUP_TIMEOUT_S,
                output=self.prompts.say,
            )
            probed = probe.embedding_dim(self.http, base_url, model, result["api_key"])
        if probed is None:
            if not self._ask_yes_no(
                f"{base_url} did not answer. Continue with these settings anyway?",
                default=True,
            ):
                return None
            self.prompts.say("Keeping the settings; the server retries when it starts.")
            if result["dim"] <= 0:
                result["dim"] = DEFAULT_EMBED_DIM
        else:
            result["dim"] = probed
            self.prompts.say(f"Reusing the global embedding setup at {base_url}.")
        return ExistingSetup(result, backend, qdrant_value, sweep_seconds)

    # -- embedding -------------------------------------------------------

    def _step_embedding(self) -> dict[str, Any]:
        if self.embedding_url is not None:
            return self._embedding_from_url(self.embedding_url)
        if self.container is not None:
            return self._embedding_from_named_container(self.container)
        if self.model is not None:
            return self._embedding_auto()
        while True:
            kind = self._embedding_menu()
            if kind == "cancel":
                raise SetupAborted("no embedding model selected")
            if kind == "container":
                result = self._embedding_from_container_menu()
                if result is not None:
                    return result
                continue
            if kind == "download":
                return self._embedding_auto()
            return self._embedding_from_url()

    def _embedding_menu(self) -> str:
        options: list[str] = []
        labels: list[str] = []
        if self._docker_ready():
            options.append("container")
            labels.append("Use an existing embedding docker container")
            options.append("download")
            labels.append("Download a model")
        options.append("url")
        labels.append("Use an existing embedding server URL")
        options.append("cancel")
        labels.append("Cancel")
        default = (
            options.index("download")
            if self.assume_yes and "download" in options
            else 0
        )
        index = self._ask_choice(
            "How should semantic search get its embeddings?",
            labels,
            default=default,
            search=True,
        )
        return options[index]

    def _embedding_from_container_menu(self) -> dict[str, Any] | None:
        if not self._docker_ready():
            return None
        containers = provision.list_containers(self.runner)
        if not containers:
            self.prompts.say("No Docker containers found.")
            return None
        labels = [
            f"{container.name} — {container.image}"
            + (" (running)" if container.running else "")
            for container in containers
        ]
        index = self._ask_choice(
            "Select an embedding container", labels, default=0, search=True
        )
        return self._embedding_from_named_container(containers[index].name)

    def _embedding_from_url(self, url: str | None = None) -> dict[str, Any]:
        target = url or DEFAULT_EMBED_URL
        while True:
            chosen = (
                target
                if url is not None
                else self._ask_text("Embedding base URL", default=target)
            )
            result = self._configure_embedding(
                chosen,
                ask_key=True,
                default_model=self.embedding_model or DEFAULT_EMBED_MODEL,
            )
            if result is not None:
                return result
            self.prompts.say(f"Could not read an embedding vector from {chosen}.")
            if url is not None:
                raise SetupAborted(f"{chosen} did not answer as an embedding server")
            if not self._ask_yes_no("Try a different URL?", default=True):
                raise SetupAborted("no working embedding endpoint")
            target = chosen

    def _embedding_from_named_container(self, name: str) -> dict[str, Any]:
        if not self._docker_ready():
            raise SetupAborted("Docker is required to use a container")
        containers = provision.list_containers(self.runner)
        container = next((item for item in containers if item.name == name), None)
        if container is None:
            container = next(
                (item for item in containers if item.name.startswith(name)), None
            )
        if container is None:
            raise SetupAborted(f"container {name!r} was not found")
        return self._embedding_from_container(
            provision.EmbeddingContainer(
                name=container.name,
                image=container.image,
                status=container.status,
                url=provision.container_url(
                    self.runner, container.name, provision.EMBED_PORTS
                ),
            )
        )

    def _embedding_from_container(
        self, container: provision.EmbeddingContainer
    ) -> dict[str, Any]:
        if (
            not container.running
            and not self.dry_run
            and not provision.start_container(self.runner, container.name)
        ):
            raise SetupAborted(f"could not start {container.name}")
        url = (
            provision.container_url(self.runner, container.name, provision.EMBED_PORTS)
            or container.url
        )
        if url is None:
            url = self._ask_text(
                "No published embedding port found; enter its URL",
                default=DEFAULT_EMBED_URL,
            )
        model = self.embedding_model
        if model is None and not self.dry_run:
            provision.wait_until(
                lambda: bool(probe.list_models(self.http, url)),
                timeout=120.0,
                output=self.prompts.say,
            )
            models = probe.list_models(self.http, url)
            model = models[0] if models else None
        model = model or DEFAULT_EMBED_MODEL
        if not self.dry_run:
            pooling = provision.container_env(self.runner, container.name).get(
                "LLAMA_ARG_POOLING"
            )
            if pooling and "qwen3" in model.lower() and pooling != "last":
                self.prompts.say(
                    f"Warning: {container.name} uses {pooling} pooling, but "
                    "Qwen3-Embedding is trained for last-token pooling; retrieval "
                    "quality may be poor. Recreate it with LLAMA_ARG_POOLING=last."
                )
        if self.dry_run:
            dim = DEFAULT_EMBED_DIM
        else:
            provision.wait_until(
                lambda: probe.embedding_dim(self.http, url, model) is not None,
                timeout=DEFAULT_STARTUP_TIMEOUT_S,
                output=self.prompts.say,
            )
            dim = probe.embedding_dim(self.http, url, model)
        if dim is None:
            raise SetupAborted(
                f"{container.name} did not answer as an embedding server at {url}"
            )
        compose_file = provision.compose_path(self.home)
        service = provision.existing_service(
            container.name,
            compose_file=compose_file,
            compose_service=provision.compose_service_for_container(
                compose_file, container.name
            ),
            startup_timeout_s=DEFAULT_STARTUP_TIMEOUT_S,
        )
        self.prompts.say(f"Using {container.name} at {url} (model={model}, dim={dim})")
        return self._embedding_result(url, model, dim, service=service)

    def _embedding_auto(self) -> dict[str, Any]:
        if self.model is not None:
            model = catalog.for_key(self.model)
            if model is None:
                raise SetupAborted(f"unknown embedding model {self.model!r}")
            if self.model_url:
                model = replace(model, url=self.model_url)
        else:
            downloaded = {path.name for path in provision.downloaded_models(self.home)}
            labels = [
                f"{item.label} — {item.approx_gb:.1f} GB"
                + (" (downloaded)" if item.filename in downloaded else "")
                for item in catalog.CATALOG
            ]
            labels.append("Cancel — I'll set up my own embedding server")
            choice = self._ask_choice(
                "Download an embedding model", labels, default=0, search=True
            )
            if choice >= len(catalog.CATALOG):
                raise SetupAborted("set up an embedding server, then re-run setup.py")
            model = catalog.CATALOG[choice]
            if self.model_url and choice == 0:
                model = replace(model, url=self.model_url)
        destination = provision.model_dir(self.home) / model.filename
        return self._provision_embedding(model, destination, download=True)

    def _provision_embedding(
        self, model: catalog.EmbeddingModel, destination: Path, *, download: bool
    ) -> dict[str, Any]:
        if not self._docker_ready():
            raise SetupAborted("Docker is required to run a downloaded embedding model")
        gpu_info = self._resolve_gpu()
        port = 8080 if self.dry_run else self._embed_port()
        compose_file = provision.compose_path(self.home)
        url = f"http://localhost:{port}"
        service = {
            "container": provision.EMBED_CONTAINER,
            "compose_file": str(compose_file),
            "compose_service": provision.EMBED_SERVICE,
            "startup_timeout_s": DEFAULT_STARTUP_TIMEOUT_S,
        }
        result = self._embedding_result(
            url,
            model.api_model,
            model.dim,
            service=service,
            model_key=model.key,
            model_file=str(destination),
            gpu_vendor=gpu_info.vendor,
            query_prefix=model.query_prefix,
            document_prefix=model.document_prefix,
        )
        if self.dry_run:
            if download:
                self.prompts.say(f"Would download {model.url}")
            self.prompts.say(f"Would add the 'embed' service to {compose_file}")
            return result
        if download:
            provision.download_model(model.url, destination, output=self.prompts.say)
        elif not destination.is_file():
            raise SetupAborted(f"{destination} does not exist")
        # Docker creates a missing bind source as root; create it here instead.
        provision.model_dir(self.home).mkdir(parents=True, exist_ok=True)
        provision.write_compose(
            compose_file,
            {
                provision.EMBED_SERVICE: provision.embed_service(
                    model,
                    port,
                    destination.name,
                    image=gpu_info.image,
                    gpu_vendor=gpu_info.vendor,
                )
            },
        )
        failure = self._compose_start(compose_file, provision.EMBED_SERVICE, port)
        if failure is not None:
            raise SetupAborted(
                "docker compose could not start the embedding container"
                + (f": {failure}" if failure else "")
                + f'\nRun `docker compose -f "{compose_file}" up -d '
                f"{provision.EMBED_SERVICE}` to see the full Docker output."
            )
        container = provision.compose_container_name(
            self.runner,
            compose_file,
            provision.EMBED_SERVICE,
            fallback=provision.EMBED_CONTAINER,
        )
        result["service"]["container"] = container
        # Trust the daemon over the port we asked for: compose may reuse the
        # existing container, whose published port is the one that answers.
        published = provision.container_url(
            self.runner, container, provision.EMBED_PORTS
        )
        if published is not None and published != url:
            self.prompts.say(f"{container} publishes {published}, not {url}.")
            url = published
            result["base_url"] = url
        self.prompts.say(f"Waiting for {container} to answer at {url} ...")
        if not provision.wait_until(
            lambda: probe.embedding_dim(self.http, url, model.api_model) is not None,
            timeout=DEFAULT_STARTUP_TIMEOUT_S,
            output=self.prompts.say,
        ):
            self.prompts.say("The model is still loading; the server will wait for it.")
        probed = probe.embedding_dim(self.http, url, model.api_model)
        result["dim"] = probed or model.dim
        return result

    def _compose_start(self, compose_file: Path, service: str, port: int) -> str | None:
        """`compose up`, clearing a port clash with a prompt instead of aborting.

        Returns None when the service started, else the daemon's error text.
        """
        detail: str | None = None
        for _attempt in range(3):
            started, detail = provision.compose_up(self.runner, compose_file, service)
            if started:
                return None
            holders = provision.port_holders(self.runner, port)
            if not holders:
                return detail or "docker compose failed"
            names = ", ".join(container.name for container in holders)
            self.prompts.say(
                f"Port {port} is used by the running container {names}, so the "
                f"embedding container cannot start."
            )
            if not self._ask_yes_no(f"Stop {names} and continue setup?", default=True):
                raise SetupAborted(
                    f"port {port} is in use by {names}; stop it and re-run setup.py"
                )
            if not all(
                provision.stop_container(self.runner, container.name)
                for container in holders
            ):
                raise SetupAborted(f"could not stop {names}")
            self.prompts.say(f"Stopped {names}.")
        return detail or "docker compose kept failing"

    def _embedding_result(
        self,
        base_url: str,
        model: str,
        dim: int,
        *,
        service: dict[str, Any] | None = None,
        model_key: str | None = None,
        model_file: str | None = None,
        gpu_vendor: str | None = None,
        query_prefix: str | None = None,
        document_prefix: str | None = None,
    ) -> dict[str, Any]:
        if query_prefix is None and document_prefix is None:
            query_prefix, document_prefix = model_prompts.defaults_for_model(model)
        result: dict[str, Any] = {
            "base_url": base_url.rstrip("/"),
            "model": model,
            "dim": dim,
            "api_key": None,
            "query_prefix": query_prefix,
            "document_prefix": document_prefix,
        }
        if service:
            result["service"] = service
        if model_key:
            result["model_key"] = model_key
        if model_file:
            result["model_file"] = model_file
        if gpu_vendor:
            result["gpu"] = gpu_vendor
        return result

    def _embed_port(self) -> int:
        """Keep the running container's published port so re-runs don't churn."""
        compose_file = provision.compose_path(self.home)
        container = provision.compose_container_name(
            self.runner,
            compose_file,
            provision.EMBED_SERVICE,
            fallback=provision.EMBED_CONTAINER,
        )
        url = provision.container_url(self.runner, container)
        if url is not None:
            _, _, published = url.rpartition(":")
            if published.isdigit():
                return int(published)
        return provision.available_port_for_docker(self.runner, "127.0.0.1", 8080)

    def _configure_embedding(
        self,
        url: str,
        *,
        ask_key: bool,
        default_model: str,
        service: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        key: str | None = None
        if ask_key:
            key = (
                self._ask_text(
                    "API key (optional, blank for none)",
                    default="",
                    allow_empty=True,
                    secret=True,
                )
                or None
            )
        models = [] if self.dry_run else probe.list_models(self.http, url, key)
        if models:
            self.prompts.say("Detected models: " + ", ".join(models))
        if self.embedding_model:
            model = self.embedding_model
        else:
            model = self._ask_text(
                "Embedding model name",
                default=models[0] if models else default_model,
            )
        if self.dry_run:
            dim = DEFAULT_EMBED_DIM
            self.prompts.say(f"Dry run: assuming dimension {dim}")
        else:
            dim = probe.embedding_dim(self.http, url, model, key)
            if dim is None:
                return None
            self.prompts.say(f"Embedding dimension: {dim}")
        result = self._embedding_result(url, model, dim, service=service)
        result["api_key"] = key
        return result

    # -- vector store ----------------------------------------------------

    def _vector_store_from_raw(self, raw: dict[str, Any]) -> str:
        configured = raw.get("vector_store")
        if isinstance(configured, str) and configured.strip().lower() in VECTOR_STORES:
            return configured.strip().lower()
        return "sqlite-vec"

    def _existing_vector_store(self) -> str:
        paths = (
            (self.config_path,)
            if self.config_path is not None
            else configfile.config_paths(self.cwd, self.home)
        )
        if not paths:
            return "sqlite-vec"
        try:
            raw = configfile.load_layered_config(paths)
        except ConfigError:
            return "sqlite-vec"
        return self._vector_store_from_raw(raw)

    def _step_vector_store(self) -> str:
        if self.vector_store is not None:
            return self.vector_store
        ok, detail = sqlite_vec_store.available()
        if not ok:
            self.prompts.say(f"sqlite-vec is unavailable here: {detail}")
        labels = [
            "sqlite-vec (recommended) — vectors inside index.db, no Docker"
            if ok
            else "sqlite-vec — unavailable on this Python",
            "FAISS — separate local index file, no Docker",
            "Qdrant — Docker container or existing server",
        ]
        order = ["sqlite-vec", "faiss", "qdrant"]
        existing = self._existing_vector_store()
        default = order.index(existing) if existing in order else 0
        if not ok and default == 0:
            default = 1
        choice = self._ask_choice(
            "Which vector store should back semantic search?",
            labels,
            default=default,
        )
        if choice == 0 and not ok:
            self.prompts.say("Falling back to FAISS because sqlite-vec cannot load.")
            return "faiss"
        return order[choice]

    def _step_qdrant(self) -> dict[str, Any]:
        if not self._docker_ready():
            url = self._ask_text("Qdrant URL", default="http://localhost:6333")
            return self._qdrant_result(url)
        options: list[tuple[str, Any]] = []
        labels: list[str] = []
        for container in provision.find_qdrant_containers(self.runner):
            options.append(("container", container))
            labels.append(
                f"Use the existing container {container.name} — "
                f"{container.image} ({container.status})"
            )
        options.append(("compose", None))
        labels.append("Set up Qdrant automatically with Docker")
        options.append(("url", None))
        labels.append("Use an existing Qdrant URL")
        index = self._ask_choice(
            "How should Qdrant run?", labels, default=0, search=True
        )
        kind, value = options[index]
        if kind == "container":
            return self._qdrant_from_container(value)
        if kind == "compose":
            return self._qdrant_auto()
        url = self._ask_text("Qdrant URL", default="http://localhost:6333")
        return self._qdrant_result(url)

    def _qdrant_from_container(self, container: provision.Container) -> dict[str, Any]:
        if (
            not container.running
            and not self.dry_run
            and not provision.start_container(self.runner, container.name)
        ):
            self.prompts.say(f"Could not start {container.name}.")
        url = provision.container_url(self.runner, container.name, ports=(6333,))
        if url is None:
            url = self._ask_text(
                "No published Qdrant port found; enter its URL",
                default="http://localhost:6333",
            )
        if not self.dry_run:
            provision.wait_until(
                lambda: probe.qdrant_ready(self.http, url),
                timeout=120.0,
                output=self.prompts.say,
            )
        compose_file = provision.compose_path(self.home)
        service = provision.existing_service(
            container.name,
            compose_file=compose_file,
            compose_service=provision.compose_service_for_container(
                compose_file, container.name
            ),
            startup_timeout_s=DEFAULT_STARTUP_TIMEOUT_S,
        )
        return self._qdrant_result(url, service)

    def _qdrant_auto(self) -> dict[str, Any]:
        if not self.dry_run and not self._docker_ready():
            raise SetupAborted("Docker is required for automatic Qdrant setup")
        compose_file = provision.compose_path(self.home)
        existing = provision.compose_container_name(
            self.runner,
            compose_file,
            provision.QDRANT_SERVICE,
            fallback=provision.QDRANT_CONTAINER,
        )
        published = provision.container_url(self.runner, existing, ports=(6333,))
        if published is not None:
            _, _, published_port = published.rpartition(":")
            port = int(published_port) if published_port.isdigit() else 6333
        elif self.dry_run:
            port = 6333
        else:
            port = provision.available_port_for_docker(self.runner, "127.0.0.1", 6333)
        url = f"http://localhost:{port}"
        service = {
            "container": provision.QDRANT_CONTAINER,
            "compose_file": str(compose_file),
            "compose_service": provision.QDRANT_SERVICE,
            "startup_timeout_s": DEFAULT_STARTUP_TIMEOUT_S,
        }
        if self.dry_run:
            self.prompts.say(f"Would add the 'qdrant' service to {compose_file}")
            return {"url": url, "service": service}
        provision.write_compose(
            compose_file, {provision.QDRANT_SERVICE: provision.qdrant_service(port)}
        )
        started, detail = provision.compose_up(
            self.runner, compose_file, provision.QDRANT_SERVICE
        )
        if not started:
            raise SetupAborted(
                "docker compose could not start Qdrant"
                + (f": {detail}" if detail else "")
            )
        service["container"] = provision.compose_container_name(
            self.runner,
            compose_file,
            provision.QDRANT_SERVICE,
            fallback=provision.QDRANT_CONTAINER,
        )
        self.prompts.say(f"Waiting for {service['container']} at {url} ...")
        if not provision.wait_until(
            lambda: probe.qdrant_ready(self.http, url),
            timeout=120.0,
            output=self.prompts.say,
        ):
            self.prompts.say("Qdrant is still starting; the server will wait for it.")
        return {"url": url, "service": service}

    def _qdrant_result(
        self, url: str, service: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if not self.dry_run and not probe.qdrant_ready(self.http, url):
            self.prompts.say(f"Warning: {url} did not answer; saving it anyway.")
        result: dict[str, Any] = {"url": url.rstrip("/")}
        if service is not None:
            result["service"] = service
        return result

    def _resolve_gpu(self) -> gpu.GpuInfo:
        info = gpu.detect_gpu(
            self.runner, platform=self.platform, override=self.gpu_backend
        )
        self.prompts.say(f"GPU: {info.name}")
        self.prompts.say(f"Container image: {info.image}")
        if info.vendor != "nvidia":
            return info
        if self.dry_run:
            self.prompts.say(
                "Would install gpu_init.sh and offer to run it when the NVIDIA "
                "runtime is missing."
            )
            return info
        script = provision.install_gpu_script(self.home)
        if gpu.nvidia_runtime_ready(self.runner):
            self.prompts.say("Docker already exposes the NVIDIA runtime.")
            return info
        if not provision.docker_available(self.runner):
            self.prompts.say("Docker is unavailable; GPU setup cannot run yet.")
            return info
        if not self._ask_yes_no(
            "NVIDIA GPU detected but Docker has no GPU runtime. "
            f"Run {script.name} now? (needs sudo)",
            default=True,
        ):
            self.prompts.say(
                "Run it later: " + gpu.manual_command(script, platform=self.platform)
            )
            return gpu.GpuInfo("cpu", info.name)
        argv = gpu.init_command(self.runner, script, platform=self.platform)
        if argv is None:
            self.prompts.say(
                "No WSL/bash runner found. Run it by hand: "
                + gpu.manual_command(script, platform=self.platform)
            )
            return gpu.GpuInfo("cpu", info.name)
        self.prompts.say("Running " + " ".join(argv))
        if self.runner.run_console(argv) != 0:
            self.prompts.say(
                "gpu_init.sh failed. Falling back to the CPU image; fix the GPU "
                "runtime and re-run setup.py to use the GPU."
            )
            self.prompts.say(gpu_runtime_hint())
            return gpu.GpuInfo("cpu", info.name)
        return info

    # -- config ----------------------------------------------------------

    def _existing_sweep_seconds(self) -> float:
        """The interval an existing config requests; 0 when absent/disabled."""
        paths = (
            (self.config_path,)
            if self.config_path is not None
            else configfile.config_paths(self.cwd, self.home)
        )
        if not paths:
            return 0.0
        try:
            raw = configfile.load_layered_config(paths)
        except ConfigError:
            return 0.0
        return _sweep_from_raw(raw)

    def _step_sweep(self) -> float:
        """Ask about the periodic reconciliation sweep; 0 means watcher only."""
        if self.sweep_seconds is not None:
            return self.sweep_seconds
        existing = self._existing_sweep_seconds()
        if not self._ask_yes_no(
            "Run a periodic background reconciliation sweep as a safety net "
            "for missed file events?",
            default=existing > 0,
        ):
            return 0.0
        default = existing if existing > 0 else DEFAULT_SWEEP_SECONDS
        while True:
            raw = self._ask_text("Sweep interval in seconds", default=f"{default:.0f}")
            try:
                value = float(raw)
            except ValueError:
                self.prompts.say("Enter a number of seconds.")
                continue
            if value <= 0:
                self.prompts.say("The interval must be greater than zero.")
                continue
            return value

    def _load_install_record(self) -> None:
        """Remember what an earlier run installed, so a re-run can undo it.

        Rows keep only `name` and `scope`: legacy `config`/`workspace` fields
        are ignored here and stripped when the config is written, so local
        state can never round-trip through the global config (ADR-015).
        """
        path = self.config_path or self._global_config_path()
        if not path.is_file():
            return
        try:
            raw = configfile.load_config(path)
            setup = configfile.get_mapping(raw, "setup")
        except ConfigError:
            return
        items = setup.get("harnesses")
        if not isinstance(items, list):
            return
        records: list[dict[str, str]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not (isinstance(name, str) and name):
                continue
            scope = item.get("scope")
            parsed = Scope.parse(scope if isinstance(scope, str) else "")
            records.append({"name": name, "scope": Scope.format(parsed)})
        self._record_harnesses = records

    def _write_global_config(
        self,
        embedding: dict[str, Any],
        backend: str,
        qdrant: dict[str, Any] | None,
        sweep_seconds: float,
    ) -> tuple[Path, ...]:
        embedding_section: dict[str, Any] = {
            "base_url": embedding["base_url"],
            "model": embedding["model"],
            "dim": embedding["dim"],
            "api_key": embedding.get("api_key"),
            "timeout_s": 15.0,
            "query_prefix": embedding.get("query_prefix"),
            "document_prefix": embedding.get("document_prefix"),
        }
        if embedding.get("service"):
            embedding_section["service"] = embedding["service"]
        document: dict[str, Any] = {
            "version": configfile.CONFIG_VERSION,
            "vector_store": backend,
            "sweep_seconds": (
                int(sweep_seconds) if sweep_seconds.is_integer() else sweep_seconds
            ),
            "debounce_ms": 400,
            "embedding": embedding_section,
        }
        setup: dict[str, Any] = {}
        for key in ("model_key", "model_file", "gpu"):
            if embedding.get(key):
                setup[key] = embedding[key]
        if self._record_tool_env is not None:
            if self._record_install_kind is not None:
                setup["install_kind"] = self._record_install_kind
            setup["tool_env"] = str(self._record_tool_env)
        if self._record_harnesses:
            setup["harnesses"] = [
                {"name": item["name"], "scope": item["scope"]}
                for item in self._record_harnesses
            ]
        if setup:
            document["setup"] = setup
        if backend == "qdrant":
            assert qdrant is not None
            document["qdrant"] = {"url": qdrant["url"]}
            if qdrant.get("service"):
                document["qdrant"]["service"] = qdrant["service"]
        target = self.config_path or self._global_config_path()
        return (self._write_one(target, document),)

    def _write_one(self, target: Path, data: dict[str, Any]) -> Path:
        if self.dry_run:
            self.prompts.say(f"Would write {target}")
        else:
            configfile.write_config(data, target)
            self.prompts.say(f"Wrote {target}")
        return target

    def _global_config_path(self) -> Path:
        return configfile.global_config_path(self.home)

    # -- install ---------------------------------------------------------

    def _step_install(self) -> install.InstallResult:
        version = logging_setup.package_version()
        editable = self.editable and self.repo_root is not None
        if self.editable and self.repo_root is None:
            self.prompts.say(
                "No source checkout found; installing the published wheel."
            )
        spec = install.install_spec(self.repo_root, version, editable=editable)
        kind = "editable" if editable else "wheel"
        if self.dry_run:
            self.prompts.say(f"Would install {spec} with uv tool ({kind})")
            root = install.tool_env_root(self.runner)
            if root is None:
                raise SetupAborted(f"{spec} is not installed yet and this is a dry run")
        else:
            root = install.ensure_tool(
                self.runner,
                spec=spec,
                editable=editable,
                output=self.prompts.say,
            )
        self.prompts.say(f"Installed ({kind}): {root}")
        self._record_tool_env = root
        self._record_install_kind = kind
        return install.InstallResult(root=root, platform=self.platform)

    # -- harnesses -------------------------------------------------------

    def _step_harnesses(self, install_result: install.InstallResult) -> None:
        specs = load_harnesses()
        if not specs:
            self.prompts.say("No harness plugins found.")
            return
        detections = {
            index: spec.detection(self.home, self.runner)
            for index, spec in enumerate(specs)
        }
        detected = [index for index, found in detections.items() if found is not None]
        self._prune_undetected({specs[index].name for index in detected})
        if self.harnesses is not None:
            selected = self._parse_harness_selection(self.harnesses, specs)
        else:
            recorded = {item["name"] for item in self._record_harnesses}
            # Preselect what is both recorded and detected: the list is a saved
            # selection, and a harness that is gone has been pruned above.
            default = [index for index in detected if specs[index].name in recorded]
            labels = [
                f"{spec.label} ({spec.name})" + _detection_suffix(detections[index])
                for index, spec in enumerate(specs)
            ]
            selected = self._ask_harness_multi(
                "Install the MCP server for which harnesses?",
                labels,
                default=default,
                detected=detected,
            )
        by_name = {spec.name: spec for spec in specs}
        records = {item["name"]: item for item in self._record_harnesses}
        selected_names = {specs[index].name for index in selected}
        for name, record in records.items():
            if name in selected_names:
                continue
            spec = by_name.get(name)
            if spec is not None:
                self._remove_recorded_entry(spec, record)

        scope = self._step_harness_scope([specs[index] for index in selected])
        command = install_result.server_command
        written: dict[Path, HarnessSpec] = {}
        kept: dict[str, dict[str, str]] = {}
        for index in selected:
            spec = specs[index]
            effective = entries.scope_for(spec, scope)
            target = write.choose_target(spec, effective, self.cwd, self.home)
            if target is None:
                self.prompts.say(f"{spec.label} has no {effective} config path.")
                continue
            resolved = target.resolve()
            previous = records.get(spec.name)
            prior = (
                Scope.parse(previous.get("scope", "")) if previous is not None else ()
            )
            if resolved in written:
                self.prompts.say(
                    f"{target} was already updated for {written[resolved].label}; "
                    f"skipping {spec.label}."
                )
                kept[spec.name] = _record(spec, {*prior, effective})
                continue
            outcome = entries.install_entry(
                spec,
                scope=scope,
                workspace=self.cwd,
                home=self.home,
                server_name=SERVER_NAME,
                command=command,
                env={},
                runner=self.runner,
                dry_run=self.dry_run,
                say=self.prompts.say,
                target=target,
            )
            self.prompts.say(_entry_message(spec, outcome))
            if not outcome.wrote and outcome.path is not None:
                self.prompts.say(
                    "Add this entry manually:\n"
                    + write.render(
                        spec,
                        SERVER_NAME,
                        _pinned(spec, command, outcome.scope, self.cwd),
                        {},
                    )
                )
            written[resolved] = spec
            self._written_harnesses.append((spec, target))
            kept[spec.name] = _record(spec, {*prior, outcome.scope})
        self._record_harnesses = [kept[name] for name in sorted(kept)]
        self._step_gitignore(scope, specs, selected)

    def _step_harness_scope(self, selected: list[HarnessSpec]) -> str:
        """Global entries serve every project; project entries live here.

        A project entry is written into the workspace and pins it, so it only
        makes sense outside the home directory — running setup in `~` (which is
        what a bare `uvx simple-code-indexer setup` in a terminal often means)
        is treated as a request for the global scope.
        """
        if not selected:
            return Scope.GLOBAL
        if self.cwd == self.home:
            self.prompts.say(
                "Running in the home directory; harness entries will be global."
            )
            return Scope.GLOBAL
        if self.harness_scope is not None:
            return self.harness_scope
        choice = self._ask_choice(
            "Install the MCP server entries where?",
            [
                "Global — every project on this machine (no workspace pin)",
                f"Project — this workspace only ({self.cwd}, pinned)",
            ],
            default=0,
        )
        return Scope.PROJECT if choice == 1 else Scope.GLOBAL

    def _step_gitignore(
        self, scope: str, specs: list[HarnessSpec], selected: list[int]
    ) -> None:
        """Offer to keep the project entry and the index out of version control."""
        if scope != Scope.PROJECT or not selected or self.dry_run:
            return
        configs = [path for _spec, path in self._written_harnesses]
        if not configs:
            return
        if not gitignore.is_git_workspace(self.cwd):
            self.prompts.say("Not a git repository; leaving .gitignore alone.")
            return
        patterns = gitignore.relative_targets(configs, self.cwd)
        add = gitignore.missing(self.cwd, patterns)
        if not add:
            return
        if self.gitignore is False:
            return
        if self.gitignore is None and not self._ask_yes_no(
            f"Add {', '.join(add)} to .gitignore?", default=True
        ):
            return
        added = gitignore.ensure(self.cwd, add)
        if added:
            self.prompts.say("Added to .gitignore: " + ", ".join(added))

    def _prune_undetected(self, detected_names: set[str]) -> None:
        """Validate the record against detection and prune what is gone.

        A recorded harness that no longer probes as installed has usually been
        uninstalled since the last setup. Its entries are removed first wherever
        they can still be reached — the derived global candidates (the client
        CLI's own file included) and this workspace's project configs — because
        a pruned row can never be cleaned again.
        """
        if not self._record_harnesses:
            return
        specs = {spec.name: spec for spec in load_harnesses()}
        kept: list[dict[str, str]] = []
        for record in self._record_harnesses:
            name = record["name"]
            if name in detected_names:
                kept.append(record)
                continue
            spec = specs.get(name)
            if spec is None:
                self.prompts.say(
                    f"{name}: the harness plugin is gone; dropping the record."
                )
                continue
            self.prompts.say(
                f"{name}: not detected any more; removing its entries "
                "and dropping the record."
            )
            for scope in Scope.parse(record.get("scope", "")):
                outcomes = entries.remove_everywhere(
                    spec,
                    scope=scope,
                    workspace=self.cwd,
                    home=self.home,
                    server_name=SERVER_NAME,
                    runner=self.runner,
                    dry_run=self.dry_run,
                    say=self.prompts.say,
                )
                for outcome in outcomes:
                    self.prompts.say(f"{spec.label}: {outcome.detail}")
        self._record_harnesses = kept

    def _remove_recorded_entry(self, spec: HarnessSpec, record: dict[str, str]) -> None:
        """Drop the entries a previous run recorded, at every recorded scope.

        The record stores no paths (ADR-015), so the targets are re-derived
        from the plugin: its config candidates plus the client CLI's own file.
        """
        for scope in Scope.parse(record.get("scope", "")):
            outcomes = entries.remove_everywhere(
                spec,
                scope=scope,
                workspace=self.cwd,
                home=self.home,
                server_name=SERVER_NAME,
                runner=self.runner,
                dry_run=self.dry_run,
                say=self.prompts.say,
            )
            if not outcomes:
                self.prompts.say(f"{spec.label}: no entry to remove ({scope}).")
            for outcome in outcomes:
                if not self.dry_run and outcome.wrote and outcome.path is not None:
                    install.prune_empty_dirs(outcome.path.parent, stop=self.home)
                self.prompts.say(f"{spec.label}: {outcome.detail}")

    def _parse_harness_selection(
        self, value: str, specs: list[HarnessSpec]
    ) -> list[int]:
        normalized = value.strip().lower()
        if normalized == "none":
            return []
        if normalized == "all":
            return list(range(len(specs)))
        names = [name.strip() for name in normalized.split(",") if name.strip()]
        by_name = {spec.name: index for index, spec in enumerate(specs)}
        unknown = [name for name in names if name not in by_name]
        if unknown:
            raise SetupAborted("unknown harness(es): " + ", ".join(unknown))
        return sorted({by_name[name] for name in names})

    # -- summary ---------------------------------------------------------

    def _summary(
        self,
        embedding: dict[str, Any],
        backend: str,
        qdrant: dict[str, Any] | None,
        config_paths: tuple[Path, ...],
        install_result: install.InstallResult,
        sweep_seconds: float,
    ) -> None:
        dim = int(embedding["dim"])
        self.prompts.say()
        self.prompts.say("Setup complete.")
        for path in config_paths:
            self.prompts.say(f"  config:       {path}")
        self.prompts.say(
            f"  embedding:    {embedding['base_url']} "
            f"(model={embedding['model']}, dim={dim})"
        )
        self.prompts.say(f"  vector store: {backend}")
        self.prompts.say(
            "  sweep:        "
            + (
                "disabled (watcher only)"
                if sweep_seconds <= 0
                else f"every {sweep_seconds:.0f} s"
            )
        )
        self.prompts.say(f"  install:      {install_result.root}")
        kind = self._record_install_kind or "unknown"
        self.prompts.say(f"  kind:         {kind}")
        self.prompts.say(f"  compose:      {provision.compose_path(self.home)}")
        self.prompts.say(f"  models:       {provision.model_dir(self.home)}")
        if embedding.get("gpu"):
            self.prompts.say(f"  gpu backend:  {embedding['gpu']}")
        if backend == "qdrant":
            assert qdrant is not None
            self.prompts.say(f"  qdrant:       {qdrant['url']}")
        for spec, target in self._written_harnesses:
            self.prompts.say(f"  harness:      {spec.label} -> {target}")
        self.prompts.say()
        self.prompts.say("Restart your harness to pick up the new server.")
        if backend == "qdrant":
            self.prompts.say(
                "Changing the embedding model later creates a new collection and "
                "re-indexes the workspace."
            )
        else:
            self.prompts.say(
                "Changing the embedding model later re-embeds the workspace."
            )


def _install_only(args: argparse.Namespace) -> int:
    """Install this checkout (or the published wheel) as a uv tool; no prompts."""
    prompts = Prompter()
    runner = provision.Runner()
    if install.ensure_uv(runner, output=prompts.say) is None:
        return 1
    repo_root = args.repo_root
    if repo_root is None:
        repo_root = _default_repo_root()
    editable = not args.wheel and repo_root is not None
    if not args.wheel and repo_root is None:
        prompts.say("No source checkout found; installing the published wheel.")
    spec = install.install_spec(
        repo_root, logging_setup.package_version(), editable=editable
    )
    kind = "editable" if editable else "wheel"
    if args.dry_run:
        prompts.say(f"Would install {spec} with uv tool ({kind})")
        return _repin_recorded_harnesses(prompts, dry_run=True)
    root = install.ensure_tool(
        runner,
        spec=spec,
        editable=editable,
        output=prompts.say,
    )
    prompts.say(f"Installed ({kind}): {root}")
    return _repin_recorded_harnesses(prompts, dry_run=False)


def _repin_recorded_harnesses(prompts: Prompter, *, dry_run: bool) -> int:
    """Rewrite the recorded entries to the tool environment; returns failures.

    The record is read through `configfile.find_config_file`, so it obeys
    ``SIMPLE_CI_CONFIG`` instead of going behind it to ``Path.home()``. An entry
    is only rewritten to an interpreter that exists: a harness entry is a launch
    command, so pointing it at a missing executable silently disables the
    server, and a wrong `uv tool dir` (a stale or fake one) must not reach a
    client config at all.
    """
    config_path = configfile.find_config_file(Path.cwd())
    if config_path is None:
        prompts.say("No config file to repoint; nothing to update.")
        return 0
    record = uninstall.read_record(config_path)
    if not record.harnesses:
        prompts.say(f"No harness entries recorded in {config_path}; nothing to update.")
        return 0
    runner = provision.Runner()
    root = install.tool_env_root(runner)
    if root is None:
        if dry_run:
            prompts.say(
                f"Would repoint the entries at the {install.TOOL_NAME} uv tool "
                "environment once it is installed."
            )
            return 0
        prompts.say(
            f"{install.TOOL_NAME} is not installed as a uv tool; run the full "
            "setup (or --install-only) first."
        )
        return 1
    result = install.InstallResult(root=root, platform=sys.platform)
    if not dry_run and not result.interpreter.is_file():
        prompts.say(
            f"{result.interpreter} is missing, so {root} cannot launch the server. "
            "Leaving the recorded entries untouched; reinstall the tool and re-run."
        )
        return 1
    specs = {spec.name: spec for spec in load_harnesses()}
    failures = 0
    for item in record.harnesses:
        spec = specs.get(item.name)
        if spec is None:
            prompts.say(
                f"{item.name}: the harness plugin is gone; "
                "its entries cannot be located."
            )
            failures += 1
            continue
        for scope in item.scopes:
            for target in entries.entry_targets(spec, scope, Path.cwd(), Path.home()):
                if not entries.holds_entry(spec, target, SERVER_NAME):
                    continue
                workspace = Path.cwd()
                if scope == Scope.PROJECT:
                    pin = entries.entry_pin(spec, target, SERVER_NAME)
                    if pin is not None:
                        workspace = Path(pin)
                    else:
                        prompts.say(
                            f"{spec.label}: the entry in {target} carries no "
                            "--workspace pin; pointing it at the current directory."
                        )
                # `home` must come from the real profile: a derived global entry
                # points at a real config path, and a repin has to reach the
                # same file.
                outcome = entries.install_entry(
                    spec,
                    scope=scope,
                    workspace=workspace,
                    home=Path.home(),
                    server_name=SERVER_NAME,
                    command=result.server_command,
                    env={},
                    runner=runner,
                    dry_run=dry_run,
                    say=prompts.say,
                    target=target,
                )
                prompts.say(f"{spec.label} ({scope}): {outcome.detail}")
                if not outcome.wrote:
                    failures += 1
    return 1 if failures else 0


def run(argv: list[str] | None = None) -> int:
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
    args = parser.parse_args(argv)
    if args.scope is not None:
        parser.error(
            "--scope was removed: configuration is always global "
            "(~/.simple-ci/config.yaml)"
        )
    if args.sweep_seconds is not None and args.sweep_seconds < 0:
        parser.error("--sweep-seconds must be 0 (disabled) or a positive number")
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
    if args.keep_models and not args.uninstall:
        parser.error("--keep-models requires --uninstall")
    if args.install_only and args.uninstall:
        parser.error("--install-only and --uninstall cannot be combined")
    if args.harnesses == LIST_HARNESSES:
        # A read-only report: no prompt, no config write, no tool install.
        if args.uninstall or args.install_only:
            parser.error("--harnesses without a value only lists; drop the flag")
        for row in _detection_table(load_harnesses(), Path.home(), provision.Runner()):
            print(row)
        return 0
    if args.uninstall:
        conflicts = [name for name, value in install_flags.items() if value is not None]
        if args.wheel:
            conflicts.append("--wheel")
        if conflicts:
            parser.error("--uninstall does not accept " + ", ".join(conflicts))
        return uninstall.Uninstaller(
            home=Path.home(),
            prompts=Prompter(),
            runner=provision.Runner(),
            platform=sys.platform,
            config_path=args.config.expanduser() if args.config else None,
            keep_models=args.keep_models,
            dry_run=args.dry_run,
            assume_yes=args.yes,
            server_name=SERVER_NAME,
        ).run()
    if args.install_only:
        conflicts = [name for name, value in install_flags.items() if value is not None]
        if args.config is not None:
            conflicts.append("--config")
        if conflicts:
            parser.error("--install-only does not accept " + ", ".join(conflicts))
        return _install_only(args)
    if args.repo_root is None:
        args.repo_root = _default_repo_root()
    wizard = Wizard(
        cwd=Path.cwd(),
        repo_root=args.repo_root,
        dry_run=args.dry_run,
        assume_yes=args.yes,
        config_path=args.config.expanduser() if args.config else None,
        model_url=args.model_url,
        model=args.model,
        gpu_backend=args.gpu,
        config_mode=args.config_mode,
        vector_store=args.vector_store,
        container=args.container,
        embedding_url=args.embedding_url,
        embedding_model=args.embedding_model,
        harnesses=args.harnesses,
        editable=not args.wheel,
        sweep_seconds=args.sweep_seconds,
        harness_scope=args.harness_scope,
        gitignore=args.gitignore,
    )
    return wizard.run()


if __name__ == "__main__":
    sys.exit(run())
