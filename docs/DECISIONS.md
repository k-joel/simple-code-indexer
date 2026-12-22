# Architecture Decision Records

Concise record of current, architecturally significant choices in this project—capturing the context, decision, and trade-offs behind non-obvious structure and dependencies. Read the relevant entry before modifying or reverting established behavior.

<!--
DECISIONS.md MAINTENANCE GUIDE (FOR AGENTS & CONTRIBUTORS)

PURPOSE & SCOPE
- Canonical, single-file reference of current, accepted architectural decisions
  for future engineers and autonomous agents.
- Explains *why* active structural, dependency, and cross-cutting design choices
  exist.
- NOT a historical archive, changelog, task/issue tracker, release note, API doc,
  or how-to guide.

UPDATE TRIGGERS
Update `docs/DECISIONS.md` before ending a session or finalizing a change whenever you:
- Introduce, swap, or retire a technology, framework, protocol, or design pattern.
- Make a structural choice that constrains multiple modules or is costly to reverse.
- Supersede an existing ADR (overwrite it in place with the new decision and
  update its `## Entries` row).
- Deprecate an existing ADR (delete the entry and its `## Entries` row).
Record decisions alongside implementation—never leave active choices
undocumented or invalid entries behind.

INCLUSION / EXCLUSION CRITERIA
INCLUDE:
- Active framework, library, or runtime choices.
- Current data storage, schema paradigm, caching, or state-management architecture.
- Public API, IPC, or integration contracts and concurrency/deployment models.
- Security, authentication, or boundary rules and non-obvious constraints.

EXCLUDE:
- Proposed, rejected, deprecated, or historical superseded decisions (history
  belongs in git; note rejected alternatives briefly in `### Context` only when
  needed to justify the active choice).
- Routine bug fixes, patch/minor version bumps, or dependency hygiene.
- Local implementation details, variable naming, or behavior-preserving refactors.
- Trivial config/lint tweaks, temporary workarounds, or unmade hypotheticals.

STRUCTURE & FORMATTING
- Single H1: Keep `# Architecture Decision Records` as the only H1 in the file
  (per MADR / markdownlint MD025).
- Summary Index Table: Maintain `| ADR | Decision |` under `## Entries`
  in ascending numeric order. Every row must link to its section anchor
  (`[NNN](#adr-nnn-yyyy-mm-dd-kebab-case-title)`).
- Numbering: Use 3-digit zero-padded IDs (`ADR-001`, `ADR-002`, ...; expand to
  4 digits only past `999`). Deleted IDs may be reused or remaining entries
  renumbered (update `## Entries` and any cross-links if renumbering).
- Entry Heading: `## ADR-NNN (YYYY-MM-DD): <Short Descriptive Title>` (H2 so
  file keeps one H1). Use the decision's current effective date and update
  it—along with the `## Entries` anchor—whenever an entry is superseded.
- Do NOT include a `**Status**` line—every entry in this file is current and
  accepted.
- Required Subsections (exact names and H3 level, in order):
    ### Context
    ### Decision
    ### Consequences
- Required Consequences Fields:
    **Good**: <Positive outcomes.>
    **Bad**: <Real trade-offs, costs, or limitations.>
    **Mitigations**: <Guardrails or follow-up actions; omit ONLY if none apply.>
- Never omit `### Context`, `### Decision`, `### Consequences`, `**Good**:`, or
  `**Bad**:`. Keep only valid, current entries in ascending numeric order
  (`ADR-001` .. `ADR-NNN`).

QUALITY & STYLE RULES
- Tense & Tone: Neutral, factual, concise (~15-25 lines per entry). Use past
  tense for `Context` ("Faced..."), present/imperative for `Decision` ("Use...").
- Honesty: Document genuine downsides in `**Bad**:`; no choice is cost-free.
- Verifiability: Ground claims in concrete constraints, observed measurements,
  or repo-relative paths and ADR IDs (`ADR-NNN`). Avoid vague adjectives
  ("faster", "cleaner", "better") without specifics.
- Cross-Links: Reference related decisions inline as `ADR-NNN` (e.g., `see ADR-002`).

LIFECYCLE & WORKFLOW
- Add: Append the new accepted entry at the end of the file with the next
  `ADR-NNN` (or reuse a freed ID) and add its matching row to `## Entries`.
- Clarify: Edit wording or details in place to keep an active entry accurate.
- Supersede: Update/overwrite the superseded `ADR-NNN` entry in place—updating
  its `(YYYY-MM-DD)` date, title, `### Context`, `### Decision`, and
  `### Consequences`, plus its matching row and anchor in `## Entries`—so only
  the current decision remains.
- Deprecate: Delete retired entries whose decision no longer applies, remove
  their rows from `## Entries`, and clean up any stale cross-links (reusing
  freed IDs or renumbering remaining entries as needed).

ANTI-PATTERNS
- Retaining `Deprecated`, `Rejected`, `Proposed`, or old `Superseded` entries.
- Appending a new ADR that contradicts an existing one instead of overwriting
  the superseded entry in place.
- Adding extra H1 (`#`) headings, skipping required subsections, or forgetting to
  update the `## Entries` index table / anchor links (or cross-links after
  renumbering).
- Writing `**Bad**: None.` or omitting trade-offs.
- Recording implementation steps, file diffs, or routine bug fixes as ADRs.

EXAMPLE LAYOUT (4-SPACE INDENTED)

    ## Entries

    | ADR | Decision |
    |---|---|
    | [001](#adr-001-yyyy-mm-dd-short-descriptive-title) | Short descriptive title |

    ---

    ## ADR-001 (YYYY-MM-DD): Short Descriptive Title

    ### Context

    <2-4 sentences describing the problem, technical constraints, and forces
    requiring a decision. Cite affected components or prior ADRs if relevant.>

    ### Decision

    <1-3 sentences stating the exact choice made and any firm boundaries.>

    ### Consequences

    **Good**: <Concrete benefits and enabled capabilities.>

    **Bad**: <Accepted costs, complexity, or limitations.>

    **Mitigations**: <Steps or controls reducing the bad consequences.>

-->

---

## Entries

| ADR | Decision |
|---|---|
| [001](#adr-001-2026-11-13-index-the-working-tree-on-save-one-recursive-gitignore-aware-watch) | Index the working tree on save; one recursive, gitignore-aware watch |
| [002](#adr-002-2026-11-13-embed-code-chunks-directly-with-no-llm-summaries) | Embed code chunks directly, with no LLM summaries |
| [003](#adr-003-2026-11-13-one-sqlite-file-one-writer-no-staged-generations) | One SQLite file, one writer, no staged generations |
| [004](#adr-004-2026-11-13-python-312-and-the-official-mcp-sdk-over-stdio) | Python 3.12 and the official MCP SDK over stdio |
| [005](#adr-005-2026-11-13-a-harness-safe-minimal-mcp-tool-surface) | A harness-safe minimal MCP tool surface |
| [006](#adr-006-2026-11-13-single-workspace-no-multi-repo-registry) | Single workspace, no multi-repo registry |
| [007](#adr-007-2026-11-13-host-spawned-mcp-server-per-workspace-index) | Host-spawned MCP server, per-workspace index |
| [008](#adr-008-2026-11-13-one-setup-wizard-fail-soft-managed-services) | One setup wizard, fail-soft managed services |
| [010](#adr-010-2026-11-13-gpu-aware-compose-and-model-prompt-templates) | GPU-aware compose and model prompt templates |
| [011](#adr-011-2026-11-13-global-only-config-one-machine-wide-settings-file) | Global-only config, one machine-wide settings file |
| [012](#adr-012-2026-11-13-role-specific-per-workspace-log-files) | Role-specific per-workspace log files |
| [014](#adr-014-2026-11-13-per-workspace-sidecar-writer-and-read-only-mcp-sessions) | Per-workspace sidecar writer and read-only MCP sessions |
| [015](#adr-015-2026-11-13-global-harness-entries-and-the-global-config-carry-no-project-data) | Global harness entries and the global config carry no project data |
| [016](#adr-016-2026-11-18-language-support-is-a-generated-catalog-data-formats-are-never-indexed) | Language support is a generated catalog; data formats are never indexed |
| [017](#adr-017-2026-11-18-sqlite-vec-is-the-default-vector-store-faiss-and-qdrant-are-selectable) | sqlite-vec is the default vector store; FAISS and Qdrant are selectable |
| [018](#adr-018-2026-11-20-workspace-resolution-order-and-deferred-startup) | Workspace resolution order and deferred startup |
| [019](#adr-019-2026-11-21-distribution-is-a-pypi-wheel-installed-as-a-uv-tool) | Distribution is a PyPI wheel installed as a uv tool |
| [020](#adr-020-2026-11-22-symbol-maps-come-from-each-grammars-tags-query-at-catalog-generation-time) | Symbol maps come from each grammar's tags query at catalog-generation time |
| [021](#adr-021-2026-11-22-embedded-regions-are-indexed-through-the-grammars-injections-query-opt-in-per-host) | Embedded regions are indexed through the grammar's injections query, opt-in per host |
| [022](#adr-022-2026-11-23-harness-entries-can-be-project-scoped-pinned-by-serve---workspace) | Harness entries can be project-scoped, pinned by `serve --workspace` |
| [024](#adr-024-2026-11-27-flags-are-for-production-environment-variables-are-for-debugging) | Flags are for production, environment variables are for debugging |
| [025](#adr-025-2026-11-27-harness-detection-probes-the-client-cli-with-a-directory-fallback) | Harness detection probes the client CLI, with a directory fallback |
| [027](#adr-027-2026-11-27-absence-in-a-discovery-file-is-empty-content-never-a-missing-file) | Absence in a discovery file is empty content, never a missing file |
| [028](#adr-028-2026-11-27-the-daemon-wakes-its-accept-loop-with-a-self-connection) | The daemon wakes its accept loop with a self-connection |
| [029](#adr-029-2026-11-28-the-install-record-is-name--scope-validated-against-detection) | The install record is `name` + `scope`, validated against detection |
| [030](#adr-030-2026-11-29-process-inspection-and-the-writer-lease-use-psutil-and-filelock) | Process inspection and the writer lease use `psutil` and `filelock` |
| [032](#adr-032-2026-11-29-writer-liveness-is-a-process-probe) | Writer liveness is a process probe |
| [033](#adr-033-2026-12-10-the-vector-identity-includes-the-embedding-model) | The vector identity includes the embedding model |
| [034](#adr-034-2026-12-10-one-workspace-per-process) | One workspace per process |
| [035](#adr-035-2026-12-10-remote-bootstrap-scripts-are-version-pinned-or-accepted-risk) | Remote bootstrap scripts are version-pinned or accepted risk |
| [036](#adr-036-2026-12-22-opencode-entries-pin-protocol-legacy-and-skip-its-mcp-add-cli) | OpenCode entries pin `protocol: legacy` and skip its `mcp add` CLI |

---

## ADR-001 (2026-11-13): Index the working tree on save; one recursive, gitignore-aware watch

### Context

Retrieval must reflect edits and new files immediately; gating on git commits makes untracked files
invisible and adds readiness and provenance failure modes. A watch per directory costs one OS emitter
thread and handle each — a Visual Studio tree reached 3,227 threads and 2.5 GB private memory — and
ignored build or artifact trees pollute retrieval and feed the watcher.

### Decision

A save event reindexes the working-tree bytes immediately; there is no git readiness, commit gate, or
provenance. Schedule one recursive watch on `settings.workspace_root`, filter in the event handler, and
prune during `indexer.iter_workspace_files`. Honor nested workspace-local `.gitignore` files (the deeper
file wins) with `pathspec` gitwildmatch semantics; `IGNORE_DIRS` is the fixed fallback. Expose
`get_status.ignored_dirs` / `ignored_files`.

### Consequences

**Good**: A new file is retrievable without committing, and one emitter thread plus one OS handle serve a
workspace of any size. `IgnoreRules` caches one `GitIgnoreSpec` per directory keyed by `st_mtime_ns`, so
`.gitignore` edits apply without a restart; a create/modify/move/delete outside `IGNORE_DIRS` enqueues a
sweep whose stale-path diff removes now-ignored rows and vectors.

**Bad**: Watch events can be dropped. `pathspec` is a runtime dependency. Ignore scope is the workspace
root and below (a workspace nested in a git repo does not inherit `.gitignore` files above it), matching
is case-insensitive only on Windows, and the ignore list is an indexing policy, not an access-control
boundary.

**Mitigations**: The hash reconciliation sweep heals dropped events. Do not reintroduce a git-state gate,
per-directory watches, or a hybrid of the two.

## ADR-002 (2026-11-13): Embed code chunks directly, with no LLM summaries

### Context

A summarization stage would make every rebuild depend on a slow, unreliable chat endpoint, and a missing
summarizer would leave semantic search unavailable. Chunk text already carries the signal code search
needs.

### Decision

Embed raw chunk text. There is no summarization pipeline, no `summarization:` config block, and no
`OPENAI_API_KEY` in the config.

### Consequences

**Good**: Semantic results are raw-code similarity, which suits code search, and the write path depends
only on the embedding endpoint.

**Bad**: Vectors can lag lexical writes by a few seconds.

**Mitigations**: Omit `OPENAI_API_KEY` entirely — a dummy key enables real `api.openai.com` retries.

## ADR-003 (2026-11-13): One SQLite file, one writer, no staged generations

### Context

Staged-generation rebuilds with optimistic publish race under concurrent sessions
(`expected_generation` mismatch), and a workspace has exactly one writer. A single-writer file removes
the publish dance entirely.

### Decision

One SQLite file with WAL and `busy_timeout`, exactly one index writer (the sidecar daemon, ADR-014). The
MCP query path opens read-only connections. There are no generation columns, staging area, or quarantine
tree.

### Consequences

**Good**: The schema is plain tables — `files`, `symbols`, `chunks`, `chunks_fts` — and a rebuild is just
`index_one_file` or the startup reconcile.

**Bad**: Correctness depends on every mutation staying behind the writer lease; a reader can never repair
or migrate state.

**Mitigations**: Do not add multi-writer locking or staged generations, and never run a schema migration
from a reader.

## ADR-004 (2026-11-13): Python 3.12 and the official MCP SDK over stdio

### Context

The workload is I/O-bound glue — watcher, HTTP, SQLite — and Python covers every integration with a
small, mature dependency set that is exercised end to end in this environment.

### Decision

Python 3.12; the official `mcp` SDK over stdio; `watchdog`; stdlib `sqlite3` + FTS5; `httpx` for
embeddings; `tree-sitter` + `tree-sitter-language-pack`; `uv` for packaging. Vectors go through
`vector_store.py` (ADR-017).

### Consequences

**Good**: The write path stays local-first, with short explicit timeouts and 0–2 retries.

**Bad**: A client's default retry policy can target the public internet.

**Mitigations**: Never let a client default-retry toward the public internet.

## ADR-005 (2026-11-13): A harness-safe minimal MCP tool surface

### Context

Some harnesses reject `tools/list` when the response is one oversized line from large `outputSchema`s,
when `initialize` advertises `capabilities.tasks`, or when a tool declares `execution.taskSupport`.

### Decision

Emit none of those, keep descriptions short, and ship exactly `search_code`, `symbol_lookup`, and
`get_status` (optional `reindex`).

### Consequences

**Good**: Entries use a 60 s timeout with a <3 s startup target (lazy parsers, watcher registered on a
background thread).

**Bad**: Output shapes are documented and probe-tested, not enforced by `outputSchema`.

**Mitigations**: Grow the surface slowly and re-verify `mimo mcp list` after any `tools/list` change.

## ADR-006 (2026-11-13): Single workspace, no multi-repo registry

### Context

A multi-repo registry, repository resolver, path sandbox, and worktree identity rules are a large
complexity tax for a tool whose job is one project at a time.

### Decision

Exactly one workspace per process, indexed as a whole. There is no `repository=` argument on tools, no
path sandbox, and no worktree identity.

### Consequences

**Good**: One workspace, one index, and one set of tool arguments; no request can address a tree the
process was not started in.

**Bad**: Serving several roots from one process is out of scope, so a user with two projects runs two
processes and two indexes.

**Mitigations**: Multi-root support would need an `MCP_ALLOWED_ROOTS`-style sandbox before it could be
exposed on the tool surface.

## ADR-007 (2026-11-13): Host-spawned MCP server, per-workspace index

### Context

A container mount fixes the indexed tree at container start, so "open project X and index X" cannot be
expressed without a compose edit, and bind mounts make watcher registration over large trees slow. The
harness already starts a stdio server inside the project.

### Decision

The server runs on the host, spawned by the harness, and no server image ships in this repo. The
workspace is resolved at runtime (ADR-018), and the index lives at `<workspace>/.simple-ci/index.db`. A
workspace's semantic vectors live in that same file (`vec_chunks`, ADR-017), in its own `vectors.faiss`
on the FAISS backend, or in the derived Qdrant collection
`code_index_{slug}_{sha256(path)[:8]}_{dim}`.

### Consequences

**Good**: One static harness entry works for every project, and `get_status.workspace` /
`workspace_source` make the resolution observable.

**Bad**: An inferred workspace that is the user's home or an editor install directory is refused rather
than indexed.

**Mitigations**: `SIMPLE_CI_WORKSPACE_ROOT` and `--workspace` are the explicit opt-ins and always win.
Do not return to a mounted container or a fixed `cwd` entry.

## ADR-008 (2026-11-13): One setup wizard, fail-soft managed services

### Context

A fresh install otherwise needs hand-edited, machine-specific harness config and prior knowledge of
which services must run; nothing records which container backs an endpoint, so the server cannot start
them itself.

### Decision

`simple-code-indexer setup` is the only install path: it installs `uv` when missing, installs the tool
environment, and runs a wizard that configures the embedding endpoint, provisions Docker containers when
asked, probes the embedding dimension, writes `~/.simple-ci/config.yaml`, and registers detected
harnesses. A `service` block names a container the writer starts and waits for at boot. Harness support
is a plugin folder (`src/simple_code_indexer/harnesses/`, user drop-ins in this checkout's tracked
`<repo>/harnesses/` only — a workspace's own `harnesses/` is never loaded, because the tree being
indexed must not be treated as code); a bad plugin is skipped, never fatal, and a user drop-in
overrides a builtin by `NAME`. Harnesses are the only plugin axis.

### Consequences

**Good**: The wizard and service manager take injectable runners and probers, so tests need neither
Docker nor network. Services are fail-soft: startup can block up to `startup_timeout_s`, but Docker being
unavailable never refuses to serve — lexical search still works and `get_status` reports the state.

**Bad**: `pyyaml` is a runtime dependency, and a service that fails to start leaves semantic search
degraded until it recovers.

**Mitigations**: Service availability is never a prerequisite for serving, and the wizard records what it
configured so a rerun probes the same endpoint.

## ADR-010 (2026-11-13): GPU-aware compose and model prompt templates

### Context

Catalog models publish GGUF files in different repositories and document task-specific query/document
instructions that materially change retrieval quality; the host GPU decides which llama.cpp image can run.

### Decision

Compose is rendered from the packaged template `setup_wizard/templates/docker-compose.yml` (env-var style
`LLAMA_ARG_*`, model mount `../models:/models:ro`), choosing the image for the host GPU: NVIDIA →
`server-cuda`, AMD → `server-rocm`, Intel → `server-intel`, otherwise `server`. `LLAMA_ARG_ALIAS` pins
the OpenAI `model` id to the catalog's `api_model`. Per-model prompts come from
`model_prompts.defaults_for_model` and are written to `embedding.query_prefix` / `document_prefix`.

### Consequences

**Good**: GPU detection is best-effort and injectable (`nvidia-smi -L`, Windows `Win32_VideoController`,
Linux DRM vendor ids), `--gpu` overrides it, and a failed NVIDIA runtime init falls back to the CPU image.
An explicit config prompt wins and an empty string disables that side; `embed_texts` stays raw for probes.
`embed_fingerprint` hashes the **document** prefix only, so changing chunk formatting re-embeds while
changing just the query instruction does not.

**Bad**: AMD/Intel passthrough on WSL2 is best-effort.

**Mitigations**: The template must stay inside the package — `uv_build` ships the module directory, not a
repo-root directory. Models live in `~/.simple-ci/models/`; `--gpu cpu` is the escape hatch.

## ADR-011 (2026-11-13): Global-only config, one machine-wide settings file

### Context

A project-local config silently overrides the machine-wide embedding endpoint while the only per-project
setting is `vector_store`, and a config per clone splits the deployment model. Menus also need a
cross-platform TUI: `simple-term-menu` imports `termios` at module load and cannot run on Windows.

### Decision

One config file, `~/.simple-ci/config.yaml` (`SIMPLE_CI_CONFIG` replaces discovery). Project-local
configs are never read; the wizard merges one into the global file and removes it. `vector_store` and
`faiss.path` are global, while the SQLite DB and FAISS file stay per-workspace. Menus use `questionary`,
with numbered `input()` prompts as the non-interactive fallback (`SIMPLE_CI_NO_TUI=1`).

### Consequences

**Good**: `get_status.config_files` has 0 or 1 entries, and workspace isolation is unchanged because the
index files remain per-workspace. The numbered fallback keeps piped and `--yes` runs from blocking on a
TUI.

**Bad**: Settings are machine-wide; there is no per-project settings layer.

**Mitigations**: The wizard must configure the caller's cwd (the project being indexed) rather than its
own location, so it resolves the workspace from cwd and reads the checkout separately.

## ADR-012 (2026-11-13): Role-specific per-workspace log files

### Context

A host-spawned server's stderr is piped into the harness, so nothing persists; the failures that matter
for diagnosis — discarded `IndexOutcome`/`SweepStats`, daemon-thread deaths, the file that blocked a
stop — are otherwise lost, and `get_status` flags carry no exception text or history.

### Decision

Write rotating DEBUG logs under `<workspace>/.simple-ci/log/`, split by role: `embed.log` for
`mode: embedded`, `writer.log` for the sidecar daemon, `reader.log` for readers. The path derives from
`settings.index_db_path.parent`, so it follows `INDEX_DB` and always sits inside the gitignored,
index-ignored `.simple-ci/`. Rotation is `log.max_bytes` / `log.backups`; `log.level` /
`SIMPLE_CI_LOG_LEVEL` controls the file only — stderr never goes below INFO and stdout stays the
untouched MCP JSON-RPC channel.

### Consequences

**Good**: Logging is fail-soft (an unwritable `.simple-ci/` warns and `get_status.log_file` is `null`),
and `sys.excepthook` / `threading.excepthook` are chained, not replaced.

**Bad**: `reader.log` is shared by readers, so its rotation is best-effort.

**Mitigations**: `logging_setup.py` owns the handlers; the stderr handler carries its own INFO level so
package DEBUG records cannot leak into the harness console, and the file handler filters
`simple_code_indexer.*` at the configured level plus WARNING+ from any logger. Logs hold paths, sizes,
ranges, counts, scores, and truncated query text — never file contents or chunk text. Do not move logs to
a global file: rotation would race between workspaces and lines could not be correlated with their index.

## ADR-014 (2026-11-13): Per-workspace sidecar writer and read-only MCP sessions

### Context

Every harness spawns its own MCP server and most do not respawn it mid-session, so one all-in-one process
per session makes a shared workspace all-or-nothing: the second harness is refused the writer lease and
exits, and a persistent service can hold the lease after its UI closes. The query path is already
read-only (WAL + `mode=ro`); only startup insists on being the writer.

### Decision

Every harness spawns a **reader** (`mode: sidecar`). The first reader that cannot reach a daemon spawns
one detached under `daemon.spawn.lock` and publishes `daemon.spawn.json` with the child pid before
releasing the lock, so concurrent readers wait for that daemon instead of racing a duplicate. The daemon
acquires the writer lease *before* publishing `daemon.json` and owns the watcher, writer thread, sweep
timer, managed services, SQLite (including `vec_chunks`), the FAISS file, the Qdrant collection, and the
heartbeat. One process hosts at most one runtime. The control channel is stdlib
`multiprocessing.connection` (Windows named pipe / POSIX AF_UNIX) with the token as `authkey` and JSON
bodies, never pickle; discovery is `<workspace>/.simple-ci/run/daemon.json` + `daemon.token` (0600),
written only after the lease, runtime, and listener are ready. Readers use `db.try_connect_readonly`,
`sqlite_vec_store.search_readonly`, `faiss_store.search_readonly`, and `qdrant_store.search_readonly`,
and never create, migrate, or delete. Lifetime: a live control connection is the primary lease, backed by
`heartbeat_s` (5 s, reaped after three intervals) and `server_pid` liveness; after the last session plus
`idle_grace_s` (60 s) the daemon stops accepting, clears discovery while it still holds the lease, flushes
vectors, releases the lease, and exits. `mode: embedded` remains the all-in-one fallback.

### Consequences

**Good**: Multiple harnesses in one workspace each get `search_code`, `symbol_lookup`, and `get_status`,
while exactly one process writes; closing one harness does not affect another, and freshness is decoupled
from any single harness. `get_status` is role-aware (`role`, `index_ready`, `writer_pid`, `writer_ok`,
`writer_age_s`, `writer_log_file`, `daemon_endpoint`, `sessions`, `harnesses`, `vector_index_age_s`).

**Bad**: A daemon crash degrades readers to stale read-only, and an embedded writer holding the lease
makes the daemon exit until it is gone.

**Mitigations**: The supervisor respawns the daemon, dirty flags survive, and the next reconcile
re-embeds. The default is `sidecar`, **not** `auto`: a daemon that cannot start leaves the workspace
read-only rather than silently falling back to an embedded writer. Writer finalize order is load-bearing
— stop the watcher and threads, flush vectors and clear dirty flags **while the lease is held**, clear
discovery, then release the lease last, because `clear_vector_dirty` is unscoped and reversing the order
would clear the next writer's flags.

## ADR-015 (2026-11-13): Global harness entries and the global config carry no project data

### Context

A global entry serves every project, and the workspace is resolved at runtime (ADR-018). A hard-coded
workspace path in such an entry silently indexes one fixed tree for every project opened afterwards and
leaks a repository path into user-home config. The same pollution reaches the global config when
`setup.harnesses` rows carry config paths or workspace pins.

### Decision

A **global** entry contains only install-scoped data: the interpreter and the user's global settings. It
must never contain a workspace path — no `SIMPLE_CI_WORKSPACE_ROOT`, no `--workspace`, no `cwd`, no
`SIMPLE_CI_INDEX_DB`, no `SIMPLE_CI_FAISS_PATH` — and no `env` block at all. Workspace resolution stays
entirely runtime-inferred. A resolver-owning plugin's entry carries the install-scoped argument
`serve --harness <NAME>` (ADR-024), which names the plugin allowed to publish this session's workspace
and carries no project data. A **project** entry (ADR-022) is written into the workspace and *must* carry
the pin, because that file belongs to one project by construction. A temporary pin in a *global* entry is
allowed only inside a debugging session and must be removed before the session's work is called done.

The ban covers the global **config** too. `~/.simple-ci/config.yaml` holds no workspace or project data:
a `setup.harnesses` row is exactly `name` + `scope` (ADR-029). Entry locations are never recorded; they
are derived from `harnesses/<name>.py` at use time.

**The rule**: if a global entry cannot pass the cwd to the server, that is a harness defect — log it in
`docs/ISSUES.md` and report it to the user; never "fix" it with a pin or a config field. If any prompt
contradicts this rule, notify the user before proceeding.

### Consequences

**Good**: One static global entry set serves every project; moving or cloning a repo cannot leave a stale
absolute path behind, and re-running setup is idempotent with respect to the workspace.

**Bad**: `get_status.workspace` remains the way to detect a harness that spawns from elsewhere, and a
project row only reaches the workspace the cleanup command runs in.

**Mitigations**: A harness that genuinely cannot spawn in the project directory is a defect to record in
`docs/ISSUES.md`, or a case for the project scope in ADR-022.

## ADR-016 (2026-11-18): Language support is a generated catalog; data formats are never indexed

### Context

Hand-maintained per-language modules cost import time per process and drift from the grammar pack, which
publishes its own language table. The pack's detector maps `.h` to `c` and `.txt` to `vimdoc`, and many
catalog languages declare no extension at all.

### Decision

`src/simple_code_indexer/languages/catalog.py` is a single generated `tuple[LanguageSpec, ...]` produced
by `tools/gen_language_catalog.py` from the pack's published language table. `registry.py` only indexes
it; there is no `importlib` loader, override machinery, or user language drop-in folder. Deliberate
deviations live in the generator as `EXT_OVERRIDES` (`.h`→`cpp`, `.m`→`objc`, `.tsx`→`tsx`) and
`FILENAMES` (`CMakeLists.txt`, `Dockerfile`, `Makefile`, `.vimrc`). Language ids are pack grammar names
(`csharp`, not `c_sharp`). The pack's own detector is never called at runtime.

`catalog.DATA_FORMATS` names every serialization/documentation/VCS grammar, and those entries are **not
registered**: detection returns `None`, the allowlist never contains their extensions, and the indexer
cannot ingest them. Filename matching runs first, so `CMakeLists.txt` still resolves to `cmake` even
though `.txt` belongs to the denied `vimdoc` language.

### Consequences

**Good**: 322 indexable languages at zero startup cost, with no storage-format change, and
`symbol_lookup` reports a `coverage` signal (`none`/`partial`/`full`) plus a hint when a language
produced no symbols.

**Bad**: Fixing a wrong mapping is a generator edit plus regeneration, not a user drop-in.

**Mitigations**: `catalog.VERSION` is stored in `meta` and drives a targeted reconcile (drop rows that are
no longer allowed or whose stored language changed) rather than a full re-embed. Prefetch stays a bounded
set (`catalog.PREFETCH`) so startup cannot trigger a whole-pack download.

## ADR-017 (2026-11-18): sqlite-vec is the default vector store; FAISS and Qdrant are selectable

### Context

A separate vector file forces dirty flags, an atomic file replace, a reader reload cache, and a
reconcile pass. `sqlite-vec` 0.1.9 is a 0.29 MB wheel whose exact scan, tuned with `chunk_size=64` and
`PRAGMA mmap_size`, measured 0.95 ms at this repo's 1.5k×768 scale (FAISS: 0.70 ms) and 22–65 ms at
10k–30k×2560 (FAISS: 5–16 ms), with identical recall, and read-only `mode=ro` KNN works while a writer
holds an uncommitted WAL.

### Decision

`sqlite-vec` (`vector_store: sqlite-vec`) is the default backend. Vectors live in a `vec_chunks` virtual
table inside `index.db`, `rowid` = the existing `vector_labels.label`, cosine distance converted to
`1 - distance`. FAISS remains fully supported (`vectors.faiss`, `IndexIDMap2(IndexFlatIP)`, L2-normalised
so inner product equals cosine, dirty-flag semantics unchanged); Qdrant is available with
`vector_store: qdrant`. `vector_store.py` is a registry of backend modules implementing one
`STORE_CONTRACT`, with lazy imports, so adding a backend is one module plus one registry entry.
`sqlite_vec.chunk_size` / `mmap_size` / `cache_size` are configurable (`SQLITE_VEC_*`), and the wizard
probes that the interpreter can load the extension before offering it.

### Consequences

**Good**: One transaction covers labels and vectors, so the default backend has no dirty-flag, flush-file,
reload-cache, or reconcile machinery; one file to back up; a smaller native dependency.

**Bad**: sqlite-vec is pre-v1 and pinned to `>=0.1.9,<0.2`; the stable release is an exact O(n·d) scan,
roughly 4× FAISS at 30k×2560 (~65 ms); changing `chunk_size` or `SIMPLE_CI_EMBED_DIM` rebuilds the table
and re-embeds; interpreters without SQLite extension loading cannot use it at all.

**Mitigations**: FAISS remains selectable for large workspaces or blocked interpreters (the wizard
defaults to it when the probe fails); `mmap_size`/`cache_size` are tunable; a backend change invalidates
the binding and re-indexes rather than migrating vectors, and a leftover `vec_chunks` table is dropped
when another backend becomes active.

## ADR-018 (2026-11-20): Workspace resolution order and deferred startup

### Context

Clients spawn stdio MCP children in different ways: some pass no usable cwd, and one inherits the
editor's install directory and indexes nothing. A global entry may not pin a path (ADR-015), and the MCP
protocol's `roots/list` is the standard answer but requires a session: the installed SDK handles
`initialize` inline with the read loop parked, so a server-initiated request cannot be awaited before the
handshake, and some clients advertise `roots` but never answer the request.

### Decision

Workspace sources are resolved in this order: `SIMPLE_CI_WORKSPACE_ROOT` > `--workspace` > the client's
first plausible `roots/list` `file:` directory > the launching harness's published workspace > process
cwd. Because roots requires a session, `server.ServerState` defers `load_settings()`, the file log, and
the writer/reader start until `notifications/initialized` (or the first `tools/*` call), with a bounded
probe (`SIMPLE_CI_ROOTS_TIMEOUT_S`, default 1 s, `0` disables; skipped when the env pin is set, the
client did not declare `roots`, or the connection has no back-channel).

Harness-published workspaces are a **plugin hook**: an optional `resolve_workspace(cwd)` on a harness
plugin, dispatched to the plugin named by the entry's `serve --harness <NAME>` argument (ADR-024); the
plugin owns all client-specific discovery. Only `harnesses/commandcode.py` implements it, reading
`~/.commandcode/ide/*.json` and matching its `pid` against live ancestors (`parent_watch.ancestor_chain`)
plus the IDE image name — never by file recency, because the files are not self-cleaning. An entry
installed without the marker asks **every** resolver instead, but only when the cwd is implausible (the
user home or a live ancestor's executable directory); a plausible cwd is never overridden, so a terminal
launch keeps indexing where it was started. `get_status.workspace_source` and the startup banner report
which source won.

### Consequences

**Good**: A client that implements roots controls the workspace without any discovery code in this repo.
A server that never receives a handshake never opens an index, and one that lands in an editor install or
the home directory fails loudly instead of building an empty index. Discovery stays isolated: core code
knows only the generic hook, the marker argument, and the ancestor walk.

**Bad**: A client that advertises roots but drops the request costs one bounded timeout per session and
falls through to the harness source. Deferred startup moves the workspace refusal and the log-file setup
from process start to session start.

**Mitigations**: The marker is a fast path, not a prerequisite: an already-installed entry still resolves
without being rewritten. An explicit pin (`SIMPLE_CI_WORKSPACE_ROOT` or a project entry's `--workspace`)
opts in and skips the inference entirely.

## ADR-019 (2026-11-21): Distribution is a PyPI wheel installed as a uv tool

### Context

A wheel contains only `src/simple_code_indexer/**`, so a git checkout cannot be the distribution unit,
and resolving a branch at launch serves unpinned, untraceable code every session. Harness entries need a
stable launcher that survives upgrades and shows no console window on Windows, and the wizard must never
copy the user's project into an install directory when it runs from an installed wheel.

### Decision

The **wheel is the distribution unit** and `uv tool install` is the install mechanism.
`uvx simple-code-indexer setup` installs a pinned `simple-code-indexer==<version>` into the uv tool
environment and writes harness entries that launch that environment directly:
`<tool-env>/Scripts/pythonw.exe -m simple_code_indexer serve` on Windows (windowless, so a GUI harness
gets no console window), `<tool-env>/bin/python -m simple_code_indexer serve` on POSIX. The console script
is `simple-code-indexer` with subcommands `setup`, `install`, `serve`, `uninstall`, `status`, `version`;
`serve` is the default so a bare invocation still starts the MCP server. There are two install flavours
into that one environment: **editable** (`uv tool install --editable <checkout>`, the default whenever a
source checkout is detectable) links the working tree, and **wheel** (`--wheel`, or any run without a
checkout) installs a real wheel. Both leave the environment root and therefore the harness entry
byte-identical; only the uv receipt records which is live.

### Consequences

**Good**: Releases are tag-driven: `tools/release.py --bump` updates `pyproject.toml` + `uv.lock`, moves
the CHANGELOG section, commits and pushes the tag; `.github/workflows/release.yml` builds once and
publishes through PyPI Trusted Publishing (OIDC, no stored token). Harness entries carry no workspace
data (ADR-015).

**Bad**: Because `uvx` environments live in the uv cache, `uv cache clean` can strand a `uvx`-launched
process, and a damaged tool environment strands every harness entry that launches it.

**Mitigations**: `pyproject.toml` is the source of truth for the version because `uv_build` needs static
metadata — the tag must match it, and `release.py --verify-tag` enforces that as the first CI step.
`simple-code-indexer install` rebuilds the tool environment, and `_default_repo_root` requires this
package's own `src/` tree because it decides which tree gets linked.

## ADR-020 (2026-11-22): Symbol maps come from each grammar's tags query at catalog-generation time

### Context

Hand-writing `SYMBOL_NODES` maps does not scale and does not stay correct: a node type the installed
grammar does not have fails silently, so the symbols are simply absent. The pack ships two authoritative
sources per grammar: a **tags query** (`get_tags_query`) listing the `@definition.*` / `@name` captures
and therefore the real declaration node types, and a `symbols=True` mode on `process()`.

### Decision

`tools/gen_language_catalog.py` builds each language's map in three tiers, highest first: a hand-verified
`SYMBOL_NODES` entry; the grammar's tags query, parsed as S-expressions and validated against the
grammar's own node-kind table; and a shape heuristic over node-kind names (`*_definition`,
`*_declaration`, `*_def`, …) for grammars that ship neither. A node type the grammar does not have is a
hard error in the generator, not a silent skip. Name resolution lives in `parse._symbol_name`, which
tries the name-bearing field conventions and then a bounded search that skips body/type/value fields.
Languages that hold a declaration in a label list, block label, head symbol, or an enclosing assignment
get an extractor instead of a map. `get_status` reports the residual `SYMBOL_GAPS`, and `catalog.PREFETCH`
is a hand-picked bounded set.

### Consequences

**Good**: Symbol coverage is 167 languages at zero runtime cost, and a pack upgrade stays a reviewable
diff.

**Bad**: A map cannot fix a grammar whose declarations are found by neither a field nor a node-kind shape,
so `SYMBOL_GAPS` (155 languages) is expected to stay non-empty. Template hosts index no symbols from
their embedded `<script>` blocks under this decision (ADR-021 covers them).

**Mitigations**: A map change must bump `SYMBOL_MAP_VERSION`, never `CATALOG_VERSION`, because the former
triggers a symbols-only re-parse whereas the latter drops rows and forces a re-embed.

## ADR-021 (2026-11-22): Embedded regions are indexed through the grammar's injections query, opt-in per host

### Context

A whole class of languages declares nothing useful in the host grammar: Vue/Svelte/Astro component code
lives in a `<script>` block, Heex in `<%= %>` directives, Blade in `@php`, Templ in a `script` block.
Those regions are parsed by a *different* grammar and are reachable only through tree-sitter injections.
The pack's injections query is authored for syntax highlighting: it also targets CSS, comments, regexes,
HTML, bash and doc comments, and one region can match several patterns.

### Decision

`parse.extract_from_tree` runs an injection pass for a language whose generated `LanguageSpec.injections`
flag is set (`astro`, `blade`, `heex`, `svelte`, `templ`, `vue`). The target language comes from the
pattern's `#set! injection.language` property or, for Svelte, from the capture name (`@javascript`,
`@typescript`). Only code targets are indexed — `elixir`, `javascript`, `php_only`, `typescript` — and a
region matching several patterns is deduplicated by span, keeping the more specific language (TypeScript
over JavaScript). Symbols are shifted by the region's start line, so they point at the host file.
`php_only` is not a pack grammar and is parsed through `php` behind a `<?php ` prefix; a
`<script lang="ts">` upgrades the hard-coded `javascript` target to `typescript`, because the JavaScript
grammar turns `interface`/`enum`/generics into ERROR nodes. The pass recurses only through
`_extract_local`. Twig and Jinja get extractors instead of injections, because their declarations are
template tags rather than embedded code.

### Consequences

**Good**: Symbol-mapped languages are 174 and `SYMBOL_GAPS` 148, with no schema or storage change.

**Bad**: The cost is one extra query match and a re-parse per embedded file. Heex `<script>`/`<style>`
tags stay unindexed because their query captures the whole tag and its `#offset!` directives are not
exposed by the binding.

**Mitigations**: `SYMBOL_MAP_VERSION` is bumped so existing indexes re-parse once. The injection pass is
deliberately not applied to every grammar that ships a query: a highlighting query targets CSS, comments,
and regexes too, so enabling it wholesale would index selectors and comments as symbols.

## ADR-022 (2026-11-23): Harness entries can be project-scoped, pinned by `serve --workspace`

### Context

Global entries rely on the client spawning the server in the project directory. That holds for most
terminal clients, but not for an IDE extension whose stdio children inherit the editor's install
directory, and several clients read a project-level config anyway — OpenCode, Claude Code, Cursor,
VS Code, Codex, Pi, MiMo and Windsurf all do. Users also want an index that belongs to one repository,
listed in that repository's own config, without touching every other project on the machine.

### Decision

`setup` asks for a **harness scope** after the harness selection: `global` (default) or `project` (the
current workspace). Running from the home directory always means global, because a home-scope entry would
index all of `$HOME`. A project entry is written to the client's project config file
(`harnesses/<client>.py: LOCAL_CONFIGS`) and carries the pin `serve --workspace <abs workspace>`; a
global entry never does. `SIMPLE_CI_WORKSPACE_ROOT` still wins over the argument, which wins over MCP
roots, the harness-published workspace, and cwd, and `get_status.workspace_source` reports `env` / `arg` /
`roots` / `harness:<name>` / `cwd`. `--workspace` is a serve-only flag: it is parsed in `cli._serve`,
deliberately absent from the argparse help of the other subcommands, and treated like
`SIMPLE_CI_WORKSPACE_ROOT` as an explicit opt-in for the implausible-directory refusal.

Entries are written by the client's own `mcp add` CLI when the plugin declares one (`CLI_BINARIES` /
`cli_add` / `cli_remove`), falling back to the wizard's config merge, and finally — for a client with no
project config at all (Goose, Claude Desktop) — to its **global** entry plus a warning. A CLI that writes
somewhere other than the plugin's config paths declares `cli_target` / `cli_root_key` (Cursor's
`--add-mcp` edits the profile settings under `mcp.servers`); such a file must **not** also appear in
`GLOBAL_CONFIGS`. On Windows the ladder runs the path `shutil.which` resolved and routes `.cmd`/`.bat`
shims through `cmd /c`, because `subprocess` cannot execute a batch file. `enabled: true` is emitted only
for clients that document the key (Codex, Pi, Goose, MiMo, Command Code); OpenCode uses `disabled`.

### Consequences

**Good**: A global entry stays workspace-free, so ADR-015 holds where it matters. `setup.harnesses`
records `name` + `scope` (ADR-029), so `--install-only` re-derives the entry's file and preserves the pin
read from the entry itself, and a deselect removes at every recorded scope. Adding a client means adding
its project path and — only if it ships a non-interactive `mcp add` — a `cli_add` in its own plugin
module; the wizard has no per-client branches.

**Bad**: A project entry is per-machine by design: it must be gitignored, and a teammate cloning the repo
runs `setup` themselves. A client that requires interactive approval for project servers (Claude Code) or
project trust (Codex, Pi) still connects only after the user grants it, which no config writer can
shortcut.

**Mitigations**: After a project write the wizard offers to add the config file and `.simple-ci/` to
`.gitignore`, because a pinned entry is machine-specific.

## ADR-024 (2026-11-27): Flags are for production, environment variables are for debugging

### Context

Settings come from the global config file (ADR-011) and from environment variables. A generated harness
entry that injects environment variables hides its effect from the client's own config (a user reading
`.mcp.json` cannot tell why the server picked a workspace), is easy to forget when hand-writing an entry,
and is unreadable in a process listing. Bare variable names (`WORKSPACE_ROOT`, `INDEX_DB`, `EMBED_*`,
`LOG_LEVEL`, `SQLITE_VEC_*`, `PREFETCH_GRAMMARS`, `SYMBOL_FALLBACK`) cannot be attributed to this project
at all.

### Decision

1. **Every setting has a parallel CLI argument.** A generated entry carries arguments, never environment
   variables: `serve` reads `--workspace`, `--harness` and `--index-db`, and the wizard builds an entry's
   argv in exactly one place (`entries.launch_argv`). A builtin plugin's `entry()` receives an empty
   `env`, so a written entry has no `env` block; `entries.verify` reports one that does, whichever key the
   client uses (`env`, `environment`, `envs`).
2. **`--harness <NAME>` is the entry key.** It names the plugin allowed to publish a session's workspace
   (ADR-018). `SIMPLE_CI_HARNESS` is a **permanent** debug surface: `--harness` always wins, and the
   variable only keeps a hand-written entry resolving; no wizard path writes it.
3. **Every variable of ours is prefixed `SIMPLE_CI_`, and only that spelling is read.**
   `simple_code_indexer/env.py` is the only seam (`env.get("LOG_LEVEL")` reads `SIMPLE_CI_LOG_LEVEL`),
   imports nothing from the package, and is shared by `config`, `mcp_roots`, `registry`, `parse` and the
   sidecar. There is no bare-name fallback: honouring a second spelling would keep two vocabularies alive
   and make "what do we read?" unanswerable from the code. Third-party names (`COMSPEC`, `ProgramFiles`,
   `HF_TOKEN`, `XDG_RUNTIME_DIR`, `APPDATA`, `LOCALAPPDATA`, `HOME`, Cline's own `CLINE_*`) are never
   renamed.
4. **A child process is production.** The sidecar daemon is spawned with `--workspace` and `--index-db`
   arguments, not with `WORKSPACE_ROOT`/`INDEX_DB` in its environment.

### Consequences

**Good**: An entry is self-describing: what it does is what it says, and it survives being copied between
clients. Environment variables remain the fast path for a one-off debug session and for tests, and stay
documented as such.

**Bad**: The flag parser stays hand-rolled and tolerant (`cli._flag_arg`, last occurrence wins), because
`serve` must still ignore unknown arguments — stdout is the MCP transport. `status` deliberately has no
`--harness`/`--index-db` flags.

**Mitigations**: A new knob must ship a flag (or be `config.yaml`-only); a knob that exists only as an
environment variable is a review failure.

## ADR-025 (2026-11-27): Harness detection probes the client CLI, with a directory fallback

### Context

Directory existence survives uninstall — `~/.cursor`, `~/.config/kilo` and friends are commonly left
behind — so it over-offers harnesses that are gone. `PATH` lookup alone is not proof either, and it is
actively wrong for names that belong to another tool: `zed` on `PATH` is usually authzed's SpiceDB CLI,
and `cmd` on Windows is the shell.

### Decision

`HarnessSpec.detection()` resolves the plugin's binary, runs it with `PROBE_ARGS` (default `--version`)
under a 10 s cap, and treats a zero exit as the strong signal (`cli`). A binary that is merely on `PATH`
is the weaker `binary`, and a present directory under `HOME_DIRS` is `dir`. The three are **ORed**, never
exclusive. The harness menu shows only a green `— detected`; the winning reason (`cli: cursor
--version`, `binary: cursor on PATH`, `dir: config dir .cursor`) is reported by `setup --harnesses`.
Plugins may override `PROBE_ARGS`; declaring a binary is
opt-in, so a client whose executable is a GUI that would open a window on `--version` declares none
(Claude Desktop, Zed) and is detected by directory. The probe lives in `harnesses/_probe.py` behind a
`Runnable` protocol (`which`/`run`), so the wizard's `provision.Runner` and its test fake drop in with no
`harnesses → setup_wizard` import. Windows `.cmd`/`.bat` shims are routed through `cmd /c` by the shared
`spawnable()`.

### Consequences

**Good**: Extension-only harnesses (Kilo and Cline inside an editor, with no CLI on `PATH`) remain
preselectable.

**Bad**: A stale directory can still produce a false positive, which is accepted deliberately: a false
*negative* hides a real harness and cannot be corrected from the menu, while a false positive costs one
unchecked box. A wizard run probes up to 17 harnesses, so a silent binary costs the cap once and then
falls through to `binary`/`dir`.

**Mitigations**: The cap is 10 s because an npm-installed CLI behind a Windows shim needs 2–4 s to answer
(measured: `openclaw` 4.2 s, `command-code` 2.1 s).

## ADR-027 (2026-11-27): Absence in a discovery file is empty content, never a missing file

### Context

`daemon.json` and `daemon.token` are how a reader finds its writer, and readers poll the ready file
continuously. On Windows an open read handle denies `unlink` (`FILE_SHARE_DELETE` is not granted by
`Path.read_text`), so a shutdown-side delete can fail often enough that a stale file outlives the process
it describes. Treating a delete failure as fatal is not an option: the file is best-effort state and no
reader can be asked to stop polling first.

### Decision

Every discovery write is a temp file plus `os.replace`, and every clear goes through
`paths._clear`: delete, else truncate to empty. Empty content is the documented absence signal —
`read_ready` and `read_spawn_claim` reject it, `read_token` returns `None` — so "the daemon is gone" is
represented by content, not by `Path.exists()`. `read_ready` remains the only liveness check callers use.

### Consequences

**Good**: A clear succeeds regardless of concurrent readers, so a dead daemon can never keep looking
alive; the same rule covers the token and the spawn claim, and a kill -9 still leaves a file the next
reader corrects by pid-liveness.

**Bad**: An empty leftover file stays on disk until the next daemon overwrites it, so a manual `ls` can
show a "present" file that means nothing, and `Path.exists()` is no longer a valid liveness probe
anywhere in this module.

**Mitigations**: ARCH §2.1 states the contract and NOTES carries the do-not-simplify warning;
`tests/test_sidecar_protocol.py` pins the truncating clear against a simulated sharing violation.

## ADR-028 (2026-11-27): The daemon wakes its accept loop with a self-connection

### Context

`SidecarDaemon` accepts control connections on a dedicated thread and stops it with `join`.
`Listener.close()` does not interrupt a thread already parked in `accept()`: the Windows `PipeListener`
keeps its pending pipe handle open, and a POSIX socket close is not a reliable wake either. Every shutdown
therefore waited out the full 2 s join timeout, which also kept the discovery file pollable for longer
than the idle grace period.

### Decision

`_stop_accepting` connects to its own endpoint with the current token, then closes the listener.
`_accept_loop` checks the stop event after `accept()` returns, closes the connection and exits, so the
wake-up is never registered as a session. The listener is passed to the thread instead of read from a
mutable attribute, and the connect runs on a bounded daemon thread (`_WAKE_TIMEOUT_S`) because
`multiprocessing.connection.Client` has no connect timeout of its own.

### Consequences

**Good**: Shutdown is deterministic and ends within the grace period plus process teardown, with no
timeout tuning and no platform branch; a partly written connection is harmless because the daemon is
already draining.

**Bad**: The daemon must be able to authenticate to itself, so the token has to exist until
`_stop_accepting` has run, and if the accept loop already died the wake costs its one-second cap before
the close-and-join path finishes the job.

**Mitigations**: Discovery is cleared before the runtime stops,
`test_daemon_shutdown_is_not_delayed_by_its_own_accept_loop` fails if the join ever stalls again, and
`test_stop_accepting_is_bounded_when_nobody_accepts` pins the cap.

## ADR-029 (2026-11-28): The install record is `name` + `scope`, validated against detection

### Context

`setup.harnesses` is the only durable memory of which harnesses setup installed. Storing config paths or
workspace pins puts project state in the global config, which ADR-015 forbids. Preselecting the record
outright offers harnesses the user has uninstalled since the last run; preselecting detection alone
discards a deliberate choice on every re-run.

### Decision

A `setup.harnesses` row is `name` + `scope` only, where `scope` is the stored union of installed scopes
(`"global"`, `"project"`, `"global,project"`). The list has two jobs: save the user's selection for setup
preselection, and name what uninstall removes. Entry locations are never recorded; they are derived from
`harnesses/<name>.py` at use time (ADR-015). On every setup run the list is **validated against
detection**: a recorded harness that no longer probes as installed is pruned — its entries are removed
first from every derived location still in reach (the client CLI's own file included: Cursor's
`%APPDATA%/Cursor/User/settings.json` and `~/.claude.json` both outlive their detection dirs), because a
pruned row can never be cleaned again.

The menu preselects only what is both recorded **and** detected; a first run preselects nothing (the
"Select all detected" shortcut row covers it). The menu leads with "Select all detected" and "Unselect
all", with *unselect* taking precedence so clearing is never silently ignored, and the numbered fallback
accepts the matching `all-detected` and `none` tokens. Re-installing at a different scope accumulates:
the run writes only its own scope and the row's union grows until a deselect removes the entries at every
recorded scope. `--install-only` rewrites only files that already hold the entry, preserving a project
entry's `--workspace` pin read from the entry itself. A row carrying any key other than `name` and
`scope` is ignored on load and rewritten in that form.

### Consequences

**Good**: The global config can never accumulate workspace state, a stale row cannot survive its harness,
a scope switch does not orphan the other scope's entry, and a re-run reflects intent rather than the
machine's current state.

**Bad**: Cleanup is derived, so an entry that outlives every derived location (a hand-moved config file)
is unreachable, and a project row only reaches the workspace the cleanup command runs in — both accepted
costs of ADR-015. The two meanings of `--harnesses` — bare lists, valued selects — are distinguished by
an argparse `nargs="?"` sentinel.

**Mitigations**: Pruning removes before it forgets (the plugin's `remove` strips both root keys, so a
CLI-written entry is found too); `test_the_record_carries_no_paths_or_workspace` and
`test_legacy_record_fields_are_dropped_on_load_and_write` fail if a path ever re-enters a row; combining
the bare form with `--uninstall`/`--install-only` is a parser error.

## ADR-030 (2026-11-29): Process inspection and the writer lease use `psutil` and `filelock`

### Context

Process inspection and an inter-process lease are inherently platform-specific. Hand-rolling both — the
Win32 process APIs against `ps` + `/proc`, and `msvcrt.locking` against `fcntl.flock` — duplicates logic
and lets platforms diverge: executable lookup is not portable, PID reuse needs its own guard, and a lock
implementation that unlinks its file on release lets two writers hold different inodes of the same
pathname. Both required properties already exist as library behaviour: the OS releases the lease when the
holder dies, and `filelock` ≥ 3.30 preserves the lock pathname on release (`preserve_lock_file=True`).

### Decision

Process inspection is `psutil` on every platform: `process_iter(["ppid","name"])` for the table,
`Process.is_running()` plus an explicit `STATUS_ZOMBIE` check for liveness, and `Process.exe()` for the
image path. `psutil` is used **only** here — not for `provision.port_*` (Docker's published-port mapping
is the source of truth), Docker Desktop detection, or GPU detection, none of which it exposes. The public
API (`watch_process`, `ancestor_chain`, `ancestor_install_dirs`, `harness_process`, `ParentWatchdog`) and
the injectable `table=` parameters are unchanged.

The writer lease is `workspace_lock.FileLock`, wrapping
`filelock.FileLock(path, is_singleton=False, preserve_lock_file=True)` and pinned `>=3.30`, with the same
API (`acquire() -> bool`, `release()`, idempotent per instance, never raising on contention — the
`Timeout` becomes `False`). `is_singleton=False` is explicit because the process-global singleton would
hand a second caller the first caller's lock. A genuine `OSError` still propagates.

### Consequences

**Good**: One implementation per concern covers Windows, Linux and macOS, so PID reuse is detected
everywhere (`is_running()` compares `(pid, create_time)`) and `Process.exe()` works on macOS, where
`ancestor_install_dirs` and `_is_trampoline` would otherwise be no-ops. No process handle is held between
calls. The lock file survives release by library guarantee, and a killed holder still releases the lease.

**Bad**: Two runtime dependencies, and the psutil table build is ~3.2× a raw Toolhelp snapshot (16.8 ms
vs 5.3 ms, ~320 processes). Nothing caches the table: the three startup callers (`server.py`,
`config.py`, `harnesses/commandcode.py`) are independent call chains, so a cache would need a TTL and
hidden global state to save ~50 ms once per process start. A process the reader cannot open
(`AccessDenied`) counts as gone.

**Mitigations**: `test_the_lock_file_survives_release` exists solely so a future bump that drops or
renames `preserve_lock_file` fails loudly instead of silently reintroducing the unlink race. CI runs on a
uv-managed interpreter (`UV_PYTHON_PREFERENCE=only-managed`) because `sqlite-vec` needs
`enable_load_extension`, which some system builds lack — the same environment `uv tool install` gives
users.

## ADR-032 (2026-11-29): Writer liveness is a process probe

### Context

Readers and `get_status` need to know whether a writer is alive. Liveness must not depend on the writer
doing work on a timer: every beat that opens a fresh connection logs a `db open` line at DEBUG (1,158 of
1,270 lines in a 9,199-line `writer.log`, cycling the 5 MB file roughly daily), and a timestamp
comparison reports "alive" for a writer that crashed with its last row still in place.

### Decision

The runtime publishes `meta.writer_pid` and `meta.writer_started_at` once at startup and blanks the pid at
shutdown. `runtime.writer_state` reports `writer_ok` from a `parent_watch.watch_process(pid)` probe (only
when a pid row exists) and `writer_age_s` as uptime from `writer_started_at`. `get_status` exposes
`writer_age_s`; `heartbeat_s` stays and governs only the sidecar session lease (`client.py`, `daemon.py`),
so the option is unchanged.

### Consequences

**Good**: No periodic DB access, so the log flood and the daily rotation both stop. Liveness is a real
process check rather than a timestamp comparison, so a crashed writer that left its row behind reads as
not-ok. `writer_age_s` measures uptime, which is what the number actually is.

**Bad**: A `get_status` fallback now costs one process probe per call (a few ms).

## ADR-033 (2026-12-10): The vector identity includes the embedding model

### Context

Store identity was `dim:fingerprint` where the fingerprint covered only the document prompt and
chunker version. Two different embedding models at the same dimension therefore shared one identity:
switching models kept old vectors for untouched files, wrote new-model vectors for edited files, and
compared queries against both spaces in a single index — silent retrieval corruption with no error.

### Decision

`embedding_fingerprint` includes `embed_model`. The derived Qdrant collection path digest widens from
8 to 16 hex chars, and workspace-path normalization case-folds only on case-insensitive platforms
(Windows/macOS), so `/srv/App` and `/srv/app` no longer collide on case-sensitive filesystems.

### Consequences

**Good**: A model switch is an identity change, so stores invalidate and re-embed cleanly instead of
mixing spaces. Collection names resist birthday collisions at realistic workspace counts.

**Bad**: Upgrading re-embeds once (fingerprints and derived collection names change), and an
alias-only model rename can force a needless re-embed. This is the safe direction: a needless
re-embed costs time, a mixed-space index costs correctness.

## ADR-034 (2026-12-10): One workspace per process

### Context

Status and liveness state (`embed.LAST_OK`, one `LAST_OK` per vector backend, FAISS `_index`/`_dirty`,
`indexer.LAST_SWEEP*`, `services.LAST_STATE`, `watcher._OBSERVER`, `parse._parsers`) lives in
process-global singletons. That is safe under the production topology — one writer process per
workspace, readers read-only — but it leaks anywhere else: tests reset privates in `try/finally`,
`last_ok(settings)` ignores its `settings` argument, and embedding the indexer twice in one process
would silently share state across workspaces.

### Decision

One workspace per process is a supported-topology invariant, recorded here rather than redesigned
away. Per-store state objects and per-workspace keying (FAISS state by `(path, dim)`, schema-ready
by file identity) are deferred until library-style embedding is an actual requirement. The cheap
correctness pins are kept: `(pid, create_time)` liveness, identity-checked lease removal, and
per-backend success timestamps for `vector_index_age_s`.

### Consequences

**Good**: No rip-out of every backend's globals for a topology nobody runs; the invariant is now
explicit, so a future multi-workspace embedding feature knows exactly what to rework first.

**Bad**: `last_ok(settings)` still describes the last operation by *any* settings in the process,
and tests may still reset privates. Both are acceptable while one writer owns one workspace per
process (ADR-014); they become bugs the moment that changes.

**Update (ISS-005, 2026-12-10)**: schema-ready tracking is no longer deferred — `db.ensure_schema_once`
keys by file identity (`st_dev`/`st_ino`), so a deleted-and-recreated `index.db` under the same path
in a long-lived writer is re-ensured instead of failing with "no such table". The remaining deferred
items (per-store state objects, FAISS state by `(path, dim)`) are unchanged.

## ADR-035 (2026-12-10): Remote bootstrap scripts are version-pinned or accepted risk

### Context

Setup can bootstrap prerequisites by executing a vendor script (`irm … | iex` / `curl … | sh`):
uv in `setup_wizard/install.py`, Docker Engine in `setup_wizard/prereqs.py`. A floating "latest"
URL means a compromised endpoint executes whatever it serves at setup time; with no `shell=True`
anywhere and argv lists everywhere else, these two pipes are the exception.

### Decision

The uv bootstrap is pinned to `UV_INSTALL_VERSION` (`https://astral.sh/uv/<version>/install.sh`,
redirecting to that release's immutable asset) and the exact URL is printed before it runs. The
Docker Engine script (`https://get.docker.com`) has no versioned equivalent and stays accepted
risk: it is prompt-gated, TLS-served by Docker, and the alternative (a hand-rolled Engine install)
is strictly worse. Checksum verification before execution is deferred — the pipe-to-shell shape
makes it a restructuring, not a flag.

### Consequences

**Good**: The uv path — the one reachable from an explicit `--install-only` — cannot silently drift
to a new script; bumping the pin is a one-line diff next to the lockfile's version.

**Bad**: A pinned bootstrap ages (0.12.23 until someone bumps it), and the Docker script remains
unpinned accepted risk. Both are recorded here so the exposure is a decision, not an oversight.

## ADR-036 (2026-12-22): OpenCode entries pin `protocol: legacy` and skip its `mcp add` CLI

### Context

OpenCode 2.4+ defaults an unset `protocol` to `auto`: it probes `server/discover` with a hard-coded
5 s timeout, then falls back to `initialize` on the same stdio connection when the probe is missed.
The mcp SDK 2.x server is dual-era and locks a connection to 2026-07-28 as soon as it reads the
probe envelope, so the fallback `initialize` is rejected with "connection is serving the 2026-07-28
protocol; the initialize handshake is not accepted". Startup over 5 s (cold imports, several
servers starting together) makes the failure intermittent (anomalyco/opencode#66577, still open in
2.6.6). `opencode mcp add` exposes no `protocol` flag.

### Decision

`harnesses/opencode.py:entry` emits `"protocol": "legacy"`, so OpenCode sends `initialize` directly
and never runs the probe race; our dual-era server accepts that handshake first. Because the CLI
cannot write the key, the plugin declares `cli_remove` only (not `cli_add`) and the wizard always
merges `opencode.json(c)`.

### Consequences

**Good**: OpenCode connects deterministically regardless of server startup time, and legacy mode
keeps the server-initiated `roots/list` workspace probe available. The config merge carries the pin
even when `opencode` is on `PATH`.

**Bad**: OpenCode entries diverge from the CLI-first rule (ADR-022) and pin the legacy era, so they
do not exercise the modern 2026-07-28 path; they would also fail against a modern-only server.

**Mitigations**: `tests/test_harnesses.py` pins the entry shape, and
`tests/test_entries.py::test_opencode_merges_the_protocol_pin_even_when_its_cli_is_on_path` guards
the CLI bypass. Drop the pin and restore `cli_add` once OpenCode respawns a fresh connection for
legacy fallback.
