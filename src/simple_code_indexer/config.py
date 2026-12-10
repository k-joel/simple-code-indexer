"""Settings resolution: config.yaml first, then env overrides (frozen, no I/O)."""

from __future__ import annotations

import hashlib
import logging
import math
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from string import Formatter
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from simple_code_indexer import configfile, env, model_prompts
from simple_code_indexer.errors import ConfigError

logger = logging.getLogger(__name__)

IGNORE_DIRS: frozenset[str] = frozenset(
    {".git", ".index", ".simple-ci", "__pycache__", ".venv", "node_modules"}
)


def is_temp_name(name: str) -> bool:
    """Editor temp files: .#*, *~, *.tmp, *.swp, *.swx, *.part."""
    return name.startswith(".#") or name.endswith(
        ("~", ".tmp", ".swp", ".swx", ".part")
    )


@dataclass(frozen=True, slots=True)
class ManagedService:
    """A Docker container the MCP server starts and waits for before serving."""

    container: str
    compose_file: Path | None = None
    compose_service: str | None = None
    startup_timeout_s: float = 45.0

    def __post_init__(self) -> None:
        # T-4: names reach docker argv lists; a leading dash would be parsed
        # as a flag (option injection from a hand-edited config). The config
        # is the user's own trusted file, so this is defence in depth.
        for label, value in (
            ("container", self.container),
            ("compose_service", self.compose_service),
        ):
            if value is not None and not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9_.\-]*", value
            ):
                raise ConfigError(
                    f"service {label} {value!r} is not a valid Docker name"
                )


@dataclass(frozen=True, slots=True)
class Settings:
    workspace_root: Path
    index_db_path: Path
    qdrant_url: str
    qdrant_collection: str
    embed_base_url: str
    embed_model: str
    embed_dim: int
    embed_timeout_s: float
    sweep_seconds: float
    debounce_ms: int
    allowed_exts: frozenset[str]
    ignore_dirs: frozenset[str]
    allowed_filenames: frozenset[str] = field(default_factory=frozenset)
    embed_api_key: str | None = field(default=None, repr=False)
    embedding_service: ManagedService | None = None
    qdrant_service: ManagedService | None = None
    config_source: Path | None = None
    vector_store: str = "sqlite-vec"
    faiss_path: Path | None = None
    sqlite_vec_chunk_size: int = 64
    sqlite_vec_mmap_size: int = 1_073_741_824
    sqlite_vec_cache_size: int = -262_144
    embed_query_prefix: str | None = None
    embed_document_prefix: str | None = None
    embed_fingerprint: str = ""
    config_sources: tuple[Path, ...] = ()
    log_level: str = "debug"
    log_max_bytes: int = 5_000_000
    log_backups: int = 3
    mode: str = "sidecar"
    idle_grace_s: float = 60.0
    heartbeat_s: float = 5.0
    workspace_source: str = "cwd"

    def __post_init__(self) -> None:
        """Range/finiteness validation so direct construction is safe (F-11)."""

        def _check_finite(
            name: str, value: Any, *, minimum: float, exclusive: bool
        ) -> None:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ConfigError(f"{name} must be a number, got {value!r}")
            if not math.isfinite(float(value)):
                raise ConfigError(f"{name} must be finite, got {value!r}")
            violated = float(value) <= minimum if exclusive else float(value) < minimum
            if violated:
                relation = "greater than" if exclusive else "at least"
                raise ConfigError(f"{name} must be {relation} {minimum}, got {value!r}")

        def _check_int(name: str, value: Any, *, minimum: int, exclusive: bool) -> None:
            if isinstance(value, bool) or not isinstance(value, int):
                raise ConfigError(f"{name} must be an integer, got {value!r}")
            violated = value <= minimum if exclusive else value < minimum
            if violated:
                relation = "greater than" if exclusive else "at least"
                raise ConfigError(f"{name} must be {relation} {minimum}, got {value!r}")

        _check_int("embed_dim", self.embed_dim, minimum=0, exclusive=True)
        _check_finite(
            "embed_timeout_s", self.embed_timeout_s, minimum=0, exclusive=True
        )
        _check_finite("sweep_seconds", self.sweep_seconds, minimum=0, exclusive=False)
        _check_int("debounce_ms", self.debounce_ms, minimum=0, exclusive=False)
        _check_finite("idle_grace_s", self.idle_grace_s, minimum=0, exclusive=False)
        _check_finite("heartbeat_s", self.heartbeat_s, minimum=0, exclusive=True)
        _check_int("log_max_bytes", self.log_max_bytes, minimum=0, exclusive=True)
        _check_int("log_backups", self.log_backups, minimum=0, exclusive=False)
        _check_int(
            "sqlite_vec_chunk_size",
            self.sqlite_vec_chunk_size,
            minimum=0,
            exclusive=True,
        )
        _check_int(
            "sqlite_vec_mmap_size",
            self.sqlite_vec_mmap_size,
            minimum=0,
            exclusive=False,
        )
        if self.sqlite_vec_cache_size == 0:
            raise ConfigError("sqlite_vec_cache_size must not be zero")
        for label, service in (
            ("embedding_service", self.embedding_service),
            ("qdrant_service", self.qdrant_service),
        ):
            if service is not None:
                _check_finite(
                    f"{label}.startup_timeout_s",
                    service.startup_timeout_s,
                    minimum=0,
                    exclusive=False,
                )

    @property
    def sweep_enabled(self) -> bool:
        """True when the periodic reconciliation sweep is configured."""
        return self.sweep_seconds > 0


VECTOR_STORES: frozenset[str] = frozenset({"sqlite-vec", "faiss", "qdrant"})
MODES: frozenset[str] = frozenset({"embedded", "sidecar"})
LOG_LEVELS: frozenset[str] = frozenset(
    {"debug", "info", "warning", "error", "critical"}
)


def faiss_index_path(settings: Settings) -> Path:
    """The FAISS file: explicit `faiss.path`, else next to the lexical index."""
    return settings.faiss_path or settings.index_db_path.parent / "vectors.faiss"


def is_allowed(settings: Settings, path: Path) -> bool:
    """True when the path matches a plugin extension or exact filename."""
    return (
        path.name in settings.allowed_filenames
        or path.suffix.lower() in settings.allowed_exts
    )


def ipv4_loopback(url: str) -> str:
    """Point a loopback URL at 127.0.0.1.

    Docker publishes ``127.0.0.1:<port>`` (IPv4 only), while ``localhost`` on
    Windows resolves to ``::1`` first. Connecting to the dead IPv6 address
    stalls until the connect timeout, so every embedding request paid ~1 s
    before retrying IPv4.
    """
    parts = urlsplit(url)
    if parts.hostname in {"localhost", "::1"}:
        try:
            port = parts.port
        except ValueError:
            return url  # load_settings validates; embed wraps failures
        userinfo = ""
        if parts.username:
            userinfo = parts.username
            if parts.password:
                userinfo += f":{parts.password}"
            userinfo += "@"
        netloc = f"{userinfo}127.0.0.1:{port}" if port else f"{userinfo}127.0.0.1"
        return urlunsplit(parts._replace(netloc=netloc))
    return url


@lru_cache(maxsize=64)
def _case_insensitive_filesystem(path: str) -> bool:
    """True when `path`'s filesystem resolves names regardless of case (ISS-012).

    Windows is treated as case-insensitive: a case-sensitive NTFS directory is
    exotic and every Windows tool assumes otherwise. Elsewhere the answer is
    measured, not assumed — a case-flipped spelling of an existing path resolves
    only on a case-insensitive volume, so a case-sensitive APFS volume keeps
    `/srv/App` and `/srv/app` apart.
    """
    if sys.platform == "win32":
        return True
    flipped = Path(path).as_posix().swapcase()
    if flipped == Path(path).as_posix():
        return sys.platform == "darwin"  # nothing to measure: assume the default
    try:
        return Path(flipped).exists()
    except OSError:
        return sys.platform == "darwin"


def normalize_workspace_path(workspace_root: Path) -> str:
    """Canonical hash input for a workspace: resolved, forward slashes.

    Case-folded only where the filesystem itself ignores case: there,
    drive-letter and directory case must not split one project across two
    collections. On a case-sensitive filesystem `/srv/App` and `/srv/app` are
    different workspaces and keep distinct identities (F-10, ISS-012).
    """
    resolved = workspace_root.resolve()
    text = str(resolved).replace("\\", "/")
    if _case_insensitive_filesystem(str(resolved)):
        text = text.lower()
    return text


def derive_collection_name(
    workspace_root: Path, embed_dim: int, fingerprint: str = ""
) -> str:
    """Per-workspace Qdrant collection: readable slug + path hash + vector dim.

    `fingerprint` pins the vector-shaping profile (model + document prompt +
    chunker); it is omitted only when the caller passes an empty fingerprint.
    The path digest is 16 hex chars (64-bit) so same-slug workspaces do not
    birthday-collide at realistic scale.
    """
    digest = hashlib.sha256(
        normalize_workspace_path(workspace_root).encode("utf-8")
    ).hexdigest()[:16]
    slug = re.sub(r"[^a-z0-9]+", "-", workspace_root.resolve().name.lower())
    suffix = f"_{fingerprint}" if fingerprint else ""
    return f"code_index_{slug.strip('-')[:32] or 'root'}_{digest}_{embed_dim}{suffix}"


def embedding_fingerprint(document_prefix: str | None, embed_model: str = "") -> str:
    """Short hash of the vector-shaping inputs: model + document prefix + chunker.

    All three change the stored vectors, so any change must invalidate the
    store identity and the derived Qdrant collection (F-10: two different
    models at equal dim produce incomparable vector spaces; excluding the
    model silently mixed them in one index). Query prompts are not included:
    they affect only the query side and never stored vectors.
    """
    from simple_code_indexer.parse import CHUNKER_VERSION

    material = f"{embed_model}\x00{document_prefix or ''}\x00{CHUNKER_VERSION}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:8]


def _prompt(
    section: dict[str, Any],
    key: str,
    env_name: str,
    default: str | None,
    placeholders: tuple[str, ...],
) -> str | None:
    """Env > explicit file value > model default; empty disables the prompt."""
    env_value = env.get(env_name)
    if env_value is not None:
        value: str | None = env_value
    elif key in section:
        raw = section[key]
        if raw is not None and not isinstance(raw, str):
            raise ConfigError(f"'embedding.{key}' must be a string")
        value = raw
    else:
        value = default
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    # F-12: trial formatting alone accepts templates that discard the input
    # ("Be brief.") or reach into attributes ({content.__class__}). Require
    # the mandatory bare placeholder and whitelist bare field names only.
    required = "content" if "content" in placeholders else placeholders[0]
    try:
        parsed = list(Formatter().parse(value))
    except ValueError as exc:
        raise ConfigError(f"'embedding.{key}' has invalid placeholders: {exc}") from exc
    seen: set[str] = set()
    for _literal, field_name, _spec, _conversion in parsed:
        if field_name is None:
            continue
        if field_name not in placeholders:
            raise ConfigError(
                f"'embedding.{key}' may only use bare placeholders "
                f"{sorted(placeholders)} (got {{{field_name}}}); "
                "attribute/index access and unknown fields are not allowed"
            )
        seen.add(field_name)
    if required not in seen:
        raise ConfigError(
            f"'embedding.{key}' must contain {{{required}}} so the "
            f"{'document' if required == 'content' else 'query'} text is embedded"
        )
    try:
        value.format(**{name: "" for name in placeholders})
    except (KeyError, IndexError, ValueError, AttributeError) as exc:
        raise ConfigError(f"'embedding.{key}' has invalid placeholders: {exc}") from exc
    return value


def resolve_workspace_root(
    mcp_workspace: Path | None = None,
    cli_workspace: Path | None = None,
    harness: str | None = None,
) -> tuple[Path, str]:
    """SIMPLE_CI_WORKSPACE_ROOT > --workspace > MCP roots > harness workspace > cwd.

    Returns the workspace and its source — ``env``, ``arg``, ``roots``,
    ``harness:<name>`` or ``cwd`` — so the choice is observable through
    ``get_status.workspace_source`` (ADR-018, ADR-022).

    Discovery is normally sealed by the entry's ``--harness <name>`` argument,
    with `SIMPLE_CI_HARNESS` still read as a debug fallback (ADR-024). An entry
    installed before either existed gets no marker at all, so when the cwd is
    implausible (the editor's own install directory, the home directory) every
    plugin with a resolver is asked instead. A plausible cwd is never
    overridden: a terminal launch keeps indexing where it was started.
    """
    env_root = env.get("WORKSPACE_ROOT")
    if env_root:
        return Path(env_root).resolve(), "env"
    if cli_workspace is not None:
        return cli_workspace.resolve(), "arg"
    if mcp_workspace is not None:
        return mcp_workspace.resolve(), "roots"
    cwd = Path.cwd().resolve()
    from simple_code_indexer import harnesses

    found = harnesses.discover_workspace(cwd, name=harness)
    if found is None and _implausible_reason(cwd) is not None:
        found = harnesses.discover_workspace(cwd, require_marker=False, name=harness)
    if found is not None:
        return found[0], f"harness:{found[1]}"
    return cwd, "cwd"


def workspace_root_from_env() -> Path:
    """The resolved workspace path (see `resolve_workspace_root`)."""
    return resolve_workspace_root()[0]


def _implausible_reason(workspace_root: Path) -> str | None:
    """Why an *inferred* workspace cannot be a project root, or None.

    Two directories are never projects: the user's home (the OpenCode desktop
    home screen starts the global entry there, and indexing all of home would
    write a huge `~/.simple-ci/index.db`) and the installation directory of a
    live ancestor process (a harness that spawns stdio children without a cwd
    makes the server inherit its own editor's install root).
    """
    try:
        home = Path.home().resolve()
    except (OSError, RuntimeError):
        home = None
    if home is not None and workspace_root == home:
        return "the user home directory"
    from simple_code_indexer import parent_watch

    for directory, name in parent_watch.ancestor_install_dirs():
        if workspace_root == directory:
            return f"the {name} installation directory"
    return None


def _reject_implausible_workspace(workspace_root: Path, source: str) -> None:
    """Refuse an *inferred* workspace that cannot be a project root.

    An explicit `SIMPLE_CI_WORKSPACE_ROOT`, a `--workspace` argument, and a
    client-published MCP root are opt-ins: in all three cases the user chose the
    directory. Everything else must look like a project, so a harness that
    spawns the server outside one fails loudly instead of silently building an
    empty index it cannot even log to.
    """
    if source in {"env", "arg", "roots"}:
        return
    reason = _implausible_reason(workspace_root)
    if reason is None:
        return
    raise ConfigError(
        f"the harness started the server in {reason} ({workspace_root}); "
        "refusing to index it. Start a session in a project folder or set "
        "SIMPLE_CI_WORKSPACE_ROOT to the directory to index. If the harness spawns the "
        "server outside the project, rewrite its entry with "
        "`python setup.py --harnesses <name>` so the harness can publish its "
        "workspace."
    )


def _file_value(file_value: Any) -> Any:
    """Resolve a lazy file-value thunk (F-11: env wins without touching file)."""
    return file_value() if callable(file_value) else file_value


def _pick_str(
    env_name: str, file_value: str | None | Callable[[], str | None], default: str
) -> str:
    env_value = env.get_nonempty(env_name)
    if env_value is not None:
        return env_value
    resolved = _file_value(file_value)
    return resolved if resolved is not None else default


def _pick_int(
    env_name: str, file_value: int | None | Callable[[], int | None], default: int
) -> int:
    env_value = env.get_nonempty(env_name)
    if env_value is None:
        resolved = _file_value(file_value)
        return resolved if resolved is not None else default
    try:
        return int(env_value)
    except ValueError as exc:
        raise ConfigError(
            f"{env.name(env_name)} must be an integer, got {env_value!r}"
        ) from exc


def _pick_float(
    env_name: str, file_value: float | None | Callable[[], float | None], default: float
) -> float:
    env_value = env.get_nonempty(env_name)
    if env_value is None:
        resolved = _file_value(file_value)
        return resolved if resolved is not None else default
    try:
        return float(env_value)
    except ValueError as exc:
        raise ConfigError(
            f"{env.name(env_name)} must be a number, got {env_value!r}"
        ) from exc


def _validated_url(value: str, label: str) -> str:
    """Require an http(s) URL with a host and a readable port (F-26)."""
    parts = urlsplit(value.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ConfigError(f"{label} must be an http(s) URL, got {value!r}")
    try:
        _ = parts.port
    except ValueError as exc:
        raise ConfigError(f"{label} has an invalid port in {value!r}: {exc}") from exc
    return value.strip()


_KNOWN_TOP_KEYS = frozenset(
    {
        "version",
        "setup",
        "embedding",
        "qdrant",
        "faiss",
        "sqlite_vec",
        "log",
        "vector_store",
        "mode",
        "sweep_seconds",
        "debounce_ms",
        "idle_grace_s",
        "heartbeat_s",
    }
)
_KNOWN_SECTION_KEYS: dict[str, frozenset[str]] = {
    "embedding": frozenset(
        {
            "model",
            "dim",
            "base_url",
            "api_key",
            "timeout_s",
            "query_prefix",
            "document_prefix",
            "service",
        }
    ),
    "qdrant": frozenset({"url", "collection", "service"}),
    "faiss": frozenset({"path"}),
    "sqlite_vec": frozenset({"chunk_size", "mmap_size", "cache_size"}),
    "log": frozenset({"level", "max_bytes", "backups"}),
}


def _warn_unknown_keys(
    raw: dict[str, Any], sections: dict[str, dict[str, Any]]
) -> None:
    """Warn (never raise) on likely typos like `bease_url` (F-26)."""
    unknown_top = sorted(set(raw) - _KNOWN_TOP_KEYS)
    if unknown_top:
        logger.warning(
            "config: unknown top-level key(s) %s ignored (known: %s)",
            ", ".join(unknown_top),
            ", ".join(sorted(_KNOWN_TOP_KEYS)),
        )
    for name, section in sections.items():
        known = _KNOWN_SECTION_KEYS.get(name)
        if known is None:
            continue
        unknown = sorted(set(section) - known)
        if unknown:
            logger.warning(
                "config: unknown %s key(s) %s ignored (known: %s)",
                name,
                ", ".join(unknown),
                ", ".join(sorted(known)),
            )


def _managed_service(
    section: dict[str, Any], where: str, workspace_root: Path
) -> ManagedService | None:
    raw = section.get("service")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ConfigError(f"'{where}.service' must be a mapping")
    _unknown_service = sorted(
        set(raw) - {"container", "compose_file", "compose_service", "startup_timeout_s"}
    )
    if _unknown_service:
        logger.warning(
            "config: unknown %s.service key(s) %s ignored",
            where,
            ", ".join(_unknown_service),
        )
    container = raw.get("container")
    if not isinstance(container, str) or not container:
        raise ConfigError(f"'{where}.service.container' must be a non-empty string")
    compose_file: Path | None = None
    raw_compose = raw.get("compose_file")
    if raw_compose is not None:
        if not isinstance(raw_compose, str) or not raw_compose:
            raise ConfigError(f"'{where}.service.compose_file' must be a string")
        compose_file = Path(raw_compose).expanduser()
        if not compose_file.is_absolute():
            compose_file = workspace_root / compose_file
    compose_service = raw.get("compose_service")
    if compose_service is not None and (
        not isinstance(compose_service, str) or not compose_service
    ):
        raise ConfigError(f"'{where}.service.compose_service' must be a string")
    timeout = raw.get("startup_timeout_s", 45.0)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ConfigError(f"'{where}.service.startup_timeout_s' must be a number")
    return ManagedService(
        container=container,
        compose_file=compose_file,
        compose_service=compose_service,
        startup_timeout_s=float(timeout),
    )


def _vector_store(file_value: str | None, env_value: str | None) -> str:
    """SIMPLE_CI_VECTOR_STORE > `vector_store` > sqlite-vec."""
    for name, value in (("VECTOR_STORE", env_value), ("vector_store", file_value)):
        if value is None or not value.strip():
            continue
        normalized = value.strip().lower()
        if normalized not in VECTOR_STORES:
            label = env.name(name) if name == "VECTOR_STORE" else name
            raise ConfigError(
                f"{label} must be one of {sorted(VECTOR_STORES)}, got {value!r}"
            )
        return normalized
    return "sqlite-vec"


def _sqlite_vec_section(
    section: dict[str, Any],
) -> tuple[int, int, int]:
    """`sqlite_vec:` tuning: chunk_size, mmap_size, cache_size (KiB, negative)."""
    chunk_size = _pick_int(
        "SQLITE_VEC_CHUNK_SIZE",
        lambda: configfile.get_int(section, "chunk_size", where="sqlite_vec"),
        64,
    )
    if chunk_size <= 0:
        raise ConfigError("sqlite_vec.chunk_size must be a positive integer")
    mmap_size = _pick_int(
        "SQLITE_VEC_MMAP_SIZE",
        lambda: configfile.get_int(section, "mmap_size", where="sqlite_vec"),
        1_073_741_824,
    )
    if mmap_size < 0:
        raise ConfigError("sqlite_vec.mmap_size must be zero or a positive integer")
    cache_size = _pick_int(
        "SQLITE_VEC_CACHE_SIZE",
        lambda: configfile.get_int(section, "cache_size", where="sqlite_vec"),
        -262_144,
    )
    if cache_size == 0:
        raise ConfigError("sqlite_vec.cache_size must not be zero")
    return chunk_size, mmap_size, cache_size


def _faiss_path(raw_path: str | None, workspace_root: Path) -> Path | None:
    if raw_path is None:
        return None
    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute():
        candidate = workspace_root / candidate
    return candidate.resolve()


def _mode(file_value: str | None, env_value: str | None) -> str:
    """SIMPLE_CI_MODE > `mode` > sidecar; an unknown name is a config error."""
    for name, value in (("SIMPLE_CI_MODE", env_value), ("mode", file_value)):
        if value is None or not value.strip():
            continue
        normalized = value.strip().lower()
        if normalized not in MODES:
            label = env.name(name) if name == "SIMPLE_CI_MODE" else name
            raise ConfigError(f"{label} must be one of {sorted(MODES)}, got {value!r}")
        return normalized
    return "sidecar"


def _log_level(file_value: str | None, env_value: str | None) -> str:
    """SIMPLE_CI_LOG_LEVEL > `log.level` > debug; an unknown name is an error."""
    for name, value in (("LOG_LEVEL", env_value), ("log.level", file_value)):
        if value is None or not value.strip():
            continue
        normalized = value.strip().lower()
        if normalized not in LOG_LEVELS:
            label = env.name(name) if name == "LOG_LEVEL" else name
            raise ConfigError(
                f"{label} must be one of {sorted(LOG_LEVELS)}, got {value!r}"
            )
        return normalized
    return "debug"


def load_settings(
    *,
    mcp_workspace: Path | None = None,
    cli_workspace: Path | None = None,
    cli_harness: str | None = None,
    cli_index_db: Path | None = None,
) -> Settings:
    from simple_code_indexer.registry import get_registry

    registry = get_registry()
    workspace_root, workspace_source = resolve_workspace_root(
        mcp_workspace, cli_workspace, cli_harness
    )
    _reject_implausible_workspace(workspace_root, workspace_source)
    config_paths = configfile.config_paths(workspace_root)
    raw = configfile.load_config(config_paths[-1]) if config_paths else {}
    embedding = configfile.get_mapping(raw, "embedding")
    qdrant = configfile.get_mapping(raw, "qdrant")
    faiss = configfile.get_mapping(raw, "faiss")
    sqlite_vec = configfile.get_mapping(raw, "sqlite_vec")
    log = configfile.get_mapping(raw, "log")
    _warn_unknown_keys(
        raw,
        {
            "embedding": embedding,
            "qdrant": qdrant,
            "faiss": faiss,
            "sqlite_vec": sqlite_vec,
            "log": log,
        },
    )
    env_log_level = env.get_nonempty("LOG_LEVEL")
    file_log_level = (
        None
        if env_log_level is not None
        else configfile.get_str(log, "level", where="log")
    )
    log_level = _log_level(file_log_level, env_log_level)
    env_vector_store = env.get_nonempty("VECTOR_STORE")
    file_vector_store = (
        None
        if env_vector_store is not None
        else configfile.get_str(raw, "vector_store", where="config")
    )
    vector_store = _vector_store(file_vector_store, env_vector_store)
    vec_chunk_size, vec_mmap_size, vec_cache_size = _sqlite_vec_section(sqlite_vec)
    faiss_path = _faiss_path(
        env.get_nonempty("FAISS_PATH")
        or configfile.get_str(faiss, "path", where="faiss"),
        workspace_root,
    )

    embed_dim = _pick_int(
        "EMBED_DIM",
        lambda: configfile.get_int(embedding, "dim", where="embedding"),
        768,
    )
    embed_model = _pick_str(
        "EMBED_MODEL",
        lambda: configfile.get_str(embedding, "model", where="embedding"),
        "embeddinggemma-2",
    )
    default_query, default_document = model_prompts.defaults_for_model(embed_model)
    query_prefix = _prompt(
        embedding, "query_prefix", "EMBED_QUERY_PREFIX", default_query, ("query",)
    )
    document_prefix = _prompt(
        embedding,
        "document_prefix",
        "EMBED_DOCUMENT_PREFIX",
        default_document,
        ("title", "content"),
    )
    fingerprint = embedding_fingerprint(document_prefix, embed_model)
    raw_index_db = (
        str(cli_index_db) if cli_index_db is not None else env.get_nonempty("INDEX_DB")
    )
    if raw_index_db:
        index_candidate = Path(raw_index_db).expanduser()
        if not index_candidate.is_absolute():
            index_candidate = workspace_root / index_candidate
        index_db = index_candidate.resolve()
    else:
        index_db = workspace_root / configfile.LOCAL_DIRNAME / "index.db"
    api_key = env.get_nonempty("EMBED_API_KEY")
    if api_key is None:
        api_key = configfile.get_str(embedding, "api_key", where="embedding")
    sweep_seconds = _pick_float(
        "SWEEP_SECONDS",
        lambda: configfile.get_float(raw, "sweep_seconds", where="config"),
        0.0,
    )
    if sweep_seconds < 0:
        raise ConfigError(
            "sweep_seconds must be 0 to disable the periodic reconciliation "
            "sweep or a positive number of seconds"
        )
    env_mode = env.get_nonempty("SIMPLE_CI_MODE")
    file_mode = (
        None
        if env_mode is not None
        else configfile.get_str(raw, "mode", where="config")
    )
    mode = _mode(file_mode, env_mode)
    idle_grace_s = _pick_float(
        "IDLE_GRACE_S",
        lambda: configfile.get_float(raw, "idle_grace_s", where="config"),
        60.0,
    )
    if idle_grace_s < 0:
        raise ConfigError("idle_grace_s must be zero or a positive number of seconds")
    heartbeat_s = _pick_float(
        "HEARTBEAT_S",
        lambda: configfile.get_float(raw, "heartbeat_s", where="config"),
        5.0,
    )
    if heartbeat_s <= 0:
        raise ConfigError("heartbeat_s must be a positive number of seconds")
    qdrant_url = _validated_url(
        _pick_str(
            "QDRANT_URL",
            lambda: configfile.get_str(qdrant, "url", where="qdrant"),
            "http://localhost:6333",
        ),
        "qdrant.url",
    )
    embed_base_url = _validated_url(
        _pick_str(
            "EMBED_BASE_URL",
            lambda: configfile.get_str(embedding, "base_url", where="embedding"),
            "http://localhost:8080",
        ),
        "embedding.base_url",
    )
    return Settings(
        workspace_root=workspace_root,
        index_db_path=index_db,
        qdrant_url=qdrant_url,
        qdrant_collection=env.get_nonempty("QDRANT_COLLECTION")
        or configfile.get_str(qdrant, "collection", where="qdrant")
        or derive_collection_name(workspace_root, embed_dim, fingerprint),
        embed_base_url=embed_base_url,
        embed_model=embed_model,
        embed_dim=embed_dim,
        embed_timeout_s=_pick_float(
            "EMBED_TIMEOUT_S",
            lambda: configfile.get_float(embedding, "timeout_s", where="embedding"),
            15.0,
        ),
        sweep_seconds=sweep_seconds,
        debounce_ms=_pick_int(
            "DEBOUNCE_MS",
            lambda: configfile.get_int(raw, "debounce_ms", where="config"),
            400,
        ),
        allowed_exts=registry.extension_allowlist(),
        ignore_dirs=IGNORE_DIRS,
        allowed_filenames=registry.filename_allowlist(),
        embed_api_key=api_key or None,
        embedding_service=_managed_service(embedding, "embedding", workspace_root),
        qdrant_service=_managed_service(qdrant, "qdrant", workspace_root),
        config_source=config_paths[-1] if config_paths else None,
        vector_store=vector_store,
        faiss_path=faiss_path,
        sqlite_vec_chunk_size=vec_chunk_size,
        sqlite_vec_mmap_size=vec_mmap_size,
        sqlite_vec_cache_size=vec_cache_size,
        embed_query_prefix=query_prefix,
        embed_document_prefix=document_prefix,
        embed_fingerprint=fingerprint,
        config_sources=config_paths,
        log_level=log_level,
        log_max_bytes=_pick_int(
            "LOG_MAX_BYTES",
            lambda: configfile.get_int(log, "max_bytes", where="log"),
            5_000_000,
        ),
        log_backups=_pick_int(
            "LOG_BACKUPS",
            lambda: configfile.get_int(log, "backups", where="log"),
            3,
        ),
        mode=mode,
        idle_grace_s=idle_grace_s,
        heartbeat_s=heartbeat_s,
        workspace_source=workspace_source,
    )
