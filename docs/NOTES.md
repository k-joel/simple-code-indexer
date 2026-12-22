# Notes

Gotchas, oddities, and verified findings that are not open issues (`ISSUES.md`).
Read this before a live or coding session — the quirks below cost real time to rediscover.

<!--
NOTES.md MAINTENANCE GUIDE (FOR AGENTS & CONTRIBUTORS)

PURPOSE & SCOPE
- Audience: Future LLM agents and developers before coding, debugging, or running live sessions.
- Is: A dense operational reference of verified gotchas, non-obvious invariants, environment/tooling quirks, and fragile coupling that cost real time to rediscover.
- Is NOT: An issue tracker (`ISSUES.md`), architecture log (ADRs), changelog, TODO list, or general API tutorial.

UPDATE TRIGGERS
Update this file at the end of a session (or immediately during work) whenever you:
- Discover and verify a non-obvious failure mode, race, timeout, platform quirk, or workaround.
- Change a default, path, config key, ordering invariant, or constraint already documented here.
- Fix a bug whose regression prevention relies on preserving a hidden constraint (cite `(ISS-NNN)`).
- Retire a component, flag, or workaround, making its existing note obsolete.

INCLUSION / EXCLUSION CRITERIA
- Include:
  * Silent failure modes and ordering invariants ("must run X before Y because Z silently breaks").
  * Host/OS/tool/SDK version quirks, port/path/permissions traps, and test-harness constraints.
  * Intentional design traps where the "obvious" refactor breaks a subtle contract.
- Exclude:
  * Open bugs, unverified theories, or unresolved regressions (file in `ISSUES.md` instead).
  * Routine feature summaries, git-history narration, or facts obvious from reading one short function.
  * Speculative advice not directly observed in code, logs, or test runs.

STRUCTURE & FORMATTING
- Top-level structure: Keep `# Notes` and the short preamble visible; keep all entries under `## <component-or-area>` headings.
- Headings: Use short, lowercase component/area names (no `###` subheadings; omit empty `##` sections).
- Numbering/IDs: Do NOT assign numeric IDs (no `NOTE-01`). Use unnumbered `- ` bullets under each `##` heading.
- Sub-items: Keep bullets flat. Use indented numbered items (`  1. `) only for 2-4 tightly coupled consequences of a single root cause.
- Bullet anatomy:
  `- YYYY-MM-DD: **<Bold lead-in rule or quirk>** [(<ref>)]: <mechanism, what breaks if violated, exact symbol/path/workaround>.`
- Dates & versions: Prefix every entry with its ISO `YYYY-MM-DD` date; pin exact versions when version-specific (e.g., `SDK 2.x`).
- Cross-links: Put symbols, files, keys, and env vars in inline backticks; reference `(ISS-NNN)` or `(ADR-NNN)` inline when relevant.

QUALITY & STYLE RULES
- Tone & tense: Terse, factual, imperative or present tense for active invariants; past tense only for the observed failure/repro.
- Brevity: Target 1-4 sentences (one paragraph) per bullet.
- Evidence required: State concrete thresholds, paths, error behaviors, and symbols rather than vague adjectives ("slow", "broken"). Always pair a prohibition ("never do X") with its failure mode and the safe alternative.

LIFECYCLE & WORKFLOW
- Add: Append a new bullet under the most specific existing `## <component-or-area>` (or create a new `##` section). Merge closely related facts into one bullet instead of fragmenting.
- Edit in place: When behavior, defaults, or paths change, rewrite the existing bullet in place and update its date. Never append a second bullet that contradicts an older one.
- Promote/Migrate: Move unresolved defects to `ISSUES.md`. If an architectural choice gets an ADR, link `(ADR-NNN)` and keep only the operational footgun here.
- Retire: Delete bullets when the underlying component or quirk is removed, unless residual disk/state cleanup remains relevant (narrow the note to that residue).

ANTI-PATTERNS
- Dumping raw terminal logs, multi-paragraph essays, or fenced code blocks into bullets.
- Recording unverified guesses, open bugs, or personal workspace state irrelevant to other sessions.
- Writing "Do not change X" without explaining *what breaks* and *what to do instead*.
- Leaving stale bullets intact after refactoring, or leaving empty `##` sections behind.

EXAMPLE LAYOUT (4-SPACE INDENTED)

    ## worker-runtime

    - 2026-05-14: **Flush queue state before releasing the process lock** (`runtime.stop`): `clear_dirty_flags` is unscoped; releasing the lock first lets a newly spawned worker lose dirty state written concurrently. Always join background threads and flush while the lock is held.
    - 2026-06-02: **Loopback probes must target `127.0.0.1`, not `localhost`** (ISS-12): On dual-stack hosts where the service binds IPv4 only, `localhost` stalls on IPv6 connect timeouts (~1 s per request). Pass URLs through `net.ipv4_loopback` before calling the HTTP client.
-->

---


## languages & symbols

- 2026-12-10: **`symbol_lookup` miss payloads carry `coverage`, and `hint` only when coverage is not `full`** (`server._symbol_coverage`): a miss returns `coverage` (`none`/`partial`/`full`); the "use `search_code` instead" hint is added only for `none`/`partial`. Never read a miss as "symbol does not exist" unless coverage is `full`. `SIMPLE_CI_SYMBOL_FALLBACK=0` disables the pack `process()` fallback step.
- 2026-12-10: **Injections queries target highlighting, not symbols — do not add a per-host offset table**: 155 catalog grammars ship one, but only the six `INJECTION_HOSTS` are indexed and only `elixir`/`javascript`/`php_only`/`typescript` regions carry symbols (`parse.py`). `pattern_settings()` exposes `#set! injection.language` but not `#offset!`, so a query that captures a whole tag and trims it (Heex `<script>`/`<style>`) cannot be followed. `php_only` is not a pack grammar: it is parsed through `php` behind a newline-free `<?php ` prefix (`_INJECTION_PREFIXES`).

## embed & retrieval

- 2026-12-10: **llama.cpp batch env names are `LLAMA_ARG_BATCH`/`LLAMA_ARG_UBATCH`, not `..._SIZE`** (template sets 2048): with the wrong names the build ignores them and resets to 512, rejecting ~560-token inputs. Keep the ≤1200-char split + mean-pool guard in `embed_texts` (`_SAFE_CHARS`) for 512-default builds. Loopback URLs are normalised to `127.0.0.1` (`config.ipv4_loopback`) and the connect timeout is capped at 1 s, so closed-port failures are fast.
- 2026-12-10: **Chunk shape is load-bearing for retrieval (ISS-5); do not enlarge chunks or split lines casually**: `parse.chunk_source` emits 30-line windows, 15-line overlap, 1200-char budget (`CHUNK_LINES`/`CHUNK_CHARS`/`CHUNK_OVERLAP_LINES`; `CHUNKER_VERSION` feeds the fingerprint) — 80-line, symbol-boundary, header-prefixed and pooling variants all retrieved worse on EmbeddingGemma 2. A single line longer than `max_chars` stays one oversized chunk by design (line-aligned, `tests/test_parse.py` pins this); splitting lines is a `tests/retrieval_bench.py`-gated experiment, not a correctness fix. While windows overlap, `server._semantic_hits` must keep its `limit*3` over-fetch + same-file overlap dedupe, and the `_SAFE_CHARS` split is a llama.cpp size guard, not a retrieval lever.
- 2026-12-10: **A semantic query always returns nearest chunks — there is no relevance threshold** (`server._semantic_hits`): asking for a symbol the workspace does not contain still returns its closest chunk. Isolation tests must assert every hit belongs to the test workspace, never that an unrelated query returns nothing (`tests/test_multi_workspace_isolation.py`).

## vector stores

- 2026-12-10: **Collection names are path hashes, case-folded only where the filesystem ignores case** (ADR-033): `config._case_insensitive_filesystem` measures it (a case-flipped spelling resolves only on a case-insensitive volume) instead of trusting `sys.platform`; Windows is assumed insensitive, elsewhere probed. Digest is 16 hex chars; slug is non-alphanumerics→`-`, capped at 32, empty→`root` (`config.derive_collection_name`).
- 2026-12-10: **vec0 0.1.9 has no `INSERT OR REPLACE`** (`sqlite_vec_store.upsert_chunks`): upsert pre-partitions labels via `_existing_rowids`, batch-UPDATEs existing rowids and INSERTs new ones in one transaction. Do not simplify back to `INSERT OR REPLACE` or a per-row `rowcount` probe.

## sidecar & processes

- 2026-12-10: **Discovery files are invalidated, not always deleted** (`sidecar/paths._clear`, ADR-027): Windows denies `unlink` while a reader holds the file open, and readers poll `daemon.json` continuously, so `_clear` falls back to truncating to empty — which every reader treats as absence (`read_ready`/`read_token`). Never restore a bare `unlink` there, and never treat `Path.exists()` as liveness.
- 2026-12-10: **`get_status.embed_ok` is the writer's last attempt, not this reader's** (`server._status_payload`): a connected reader reports the daemon status RPC's `embed_ok`; the reader-local `embed.LAST_OK` is only the unreachable-daemon fallback. Judge readiness by `vectors_indexed`/`pending_embeddings`/`vector_store_ok` plus an actual semantic query.
- 2026-12-10: **Windows spawn rules: `pythonw.exe` entries, never `DETACHED_PROCESS` for the daemon** (`setup_wizard/install.py`, `sidecar/client._spawn_daemon`): a console child of a windowless parent allocates a visible console even with redirected stdio; `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP` (breakaway fallback) hides the whole tree, while the venv `python.exe` redirector strips creation flags so a detached redirector's real interpreter flashes a window. The daemon starts via `sys._base_executable` (one process, package via `.pth`); `_spawn_if_needed` waits for its own `_children` and the 600 s `daemon.spawn.json` claim written under the spawn lock, so a slow-starting daemon is waited for, not raced into duplicates.
- 2026-12-10: **Count servers by `get_status.sessions`/`daemon.json`, never by raw `pythonw.exe` count, and the watchdog watches the harness only** (`parent_watch.harness_process`): a reader is two OS processes (venv redirector + base interpreter) and a reused `opencode-cli serve --service` *is* the harness, so its readers live until `opencode service stop`. The walk skips `uv`/`uvx`, the venv trampoline, and a shell shim below the harness; a shell above the harness still ends the walk. `get_status.sessions` is a point-in-time snapshot — re-read it immediately before recording a count.
- 2026-12-10: **Process liveness on POSIX must exclude zombies, and process-name tables are platform-built** (`parent_watch._alive`): a zombie still answers `kill(pid, 0)` and `psutil.Process.is_running()` returns True for it, so `_alive` also checks `status() != STATUS_ZOMBIE` (pinned by `tests/test_parent_watch.py`). `_SHELL_NAMES`/`_BOUNDARY_NAMES` are built for the host platform, so tests must take names from `sys.platform` constants, not hardcode the other OS's. The process table is rebuilt per `parent_watch` call with no TTL cache, by design (ADR-030).
- 2026-12-10: **Never open the index DB on a short timer** (`db.connect`): every call logs `db open` at DEBUG (`db.py:111`) and `log_level` defaults to `debug` (`config.py:88`), so a 5 s loop writes ~17k lines/day and rotates `writer.log` daily — exactly what the removed `writer-heartbeat` thread did (ADR-032). Periodic DB access must reuse a connection; `connect` has no logging opt-out (only `readonly`).
- 2026-12-10: **`os.chmod` is a silent no-op on Windows, so POSIX guards around it are load-bearing** (`configfile.write_config`, `provision.install_gpu_script`, `sidecar/daemon`): they stop code claiming permissions it did not set; note `sidecar/paths._private` has no guard, only try/except. Likewise choose `Scripts`/`bin` from `InstallResult.platform`, never `sysconfig.get_path("scripts")` of the running interpreter (ADR-030).

## setup, install & uninstall

- 2026-12-10: **Managed services block writer startup sequentially, fail-soft after** (`services.ensure_managed_services`, called first from `runtime`): each service waits up to `startup_timeout_s` (default 45 s) before the writer proceeds. Only Kilo/MiMo harness entries set `timeout: 120000`; Codex/Pi use 120, Goose 300, others none — do not copy 120000 blindly.
- 2026-12-10: **Global Docker assets live under `~/.simple-ci/docker/` + `~/.simple-ci/models/`, and the compose template must stay inside the package** (`setup_wizard/templates/`, loaded via `importlib.resources`): keep the model mount relative (`../models:/models:ro`) so the file stays portable, and keep the wizard `mkdir`ing `models/` before writing compose so Docker does not root-create the bind source. Nothing outside `src/simple_code_indexer/` ships in the wheel — a repo-root `docker_template/` would silently not reach `uvx` installs. Singular `~/.simple-ci/model/` is retired; nothing reads it.
- 2026-12-10: **`LLAMA_ARG_ALIAS` pins the OpenAI `model` id to the catalog `api_model`** (compose template, `provision.write_compose`): without it llama.cpp reports the GGUF `general.name`, and a config/wizard probe can disagree with the served name.
- 2026-12-10: **Compose owns container names; never hardcode them** (`provision.compose_container_name`, `services._compose_container_name`): the template pins top-level `name: simple-ci`, so real containers are `simple-ci-embed-1`/`simple-ci-qdrant-1` — unless a hand-edited `name:` changes the project. Resolve the name via `docker compose ps` (derived-name fallback) and store that; a stale `service.container` otherwise sends readiness waits to a nonexistent container.
- 2026-12-10: **Qwen3-Embedding needs last-token pooling** (`LLAMA_ARG_POOLING=last` in catalog/template): mean-pooling a Qwen3 container degrades retrieval badly but does not crash, so the wizard warns on any non-`last` pooling for a Qwen3 model — keep the warning.
- 2026-12-10: **Service waits print a heartbeat only where `output=` is passed** (`provision.wait_until`, 15 s `still waiting`): the embedding/Qdrant waits in `setup_wizard/__init__.py` pass `output=self.prompts.say`; the two `docker_available` waits pass none. Add `output=` to any new long wait — a silent multi-minute wait is indistinguishable from a hang.
- 2026-12-10: **Menu traps in `setup_wizard/prompts.ask_choice`** (`questionary`): pass `default=choices[default]`, not a title string; `use_jk_keys` together with `use_search_filter` raises `ValueError`, so set `use_jk_keys=not search`. Non-TTY/`SIMPLE_CI_NO_TUI=1` uses the numbered `input()` fallback (the autouse test fixture sets it).
- 2026-12-10: **A test run must never repoint real harness entries** (ISS-023): `_repin_recorded_harnesses` reads the install record through `configfile.find_config_file` (so `SIMPLE_CI_CONFIG=none` isolates it) and refuses to write an entry whose interpreter does not exist; a `--dry-run` repin also tolerates a missing tool environment. `tests/conftest.py` additionally redirects `HOME`/`USERPROFILE` per test, pinning `TREE_SITTER_LANGUAGE_PACK_CACHE_DIR` to the real cache (else a session tmp) so the pack does not re-download ~300 grammars.
- 2026-12-10: **Only `uvx --isolated` ignores an installed tool; `--refresh`/`--no-cache` do not** (verified uv 0.12.23, `install.UV_INSTALL_VERSION`): plain `uvx` runs the tool env's interpreter, so a synchronous re-exec would keep the parent alive holding the locked interpreter — defer a reinstall instead. `--isolated` resolves from PyPI, so it cannot run an unpublished checkout.
- 2026-12-10: **PyPI rejects an SPDX `license` plus a `License ::` classifier**: `pyproject.toml` uses `license = "Apache-2.0"` with `license-files` and no classifier. A published version can never be re-uploaded — yank and ship a patch.
- 2026-12-10: **Uninstall is record-driven and idempotent** (`setup_wizard/uninstall.Uninstaller`): `setup.harnesses` (`{name, scope}`, ADR-029) is the only source and entry files are re-derived from the plugin, so deleting `config.yaml` by hand orphans unrecorded entries by design. Removal also deletes the `<config>.bak.<timestamp>` backups `write.install` created, prunes emptied parents up to home, runs `docker compose -f ~/.simple-ci/docker/docker-compose.yml down --remove-orphans` fail-soft (own compose file only; external/`--embedding-url` services and workspace `.simple-ci/` untouched), and keeps `config.yaml` (exit 1) when a harness edit failed so the record survives for retry — a compose failure alone still deletes it. A Windows tool env running this very command is deferred with its `uv tool uninstall` line printed; it never touches a source checkout.
- 2026-12-10: **`install` cannot provision a bare machine**: it is `--install-only` (tool env + repoint of recorded entries), so with no `~/.simple-ci/config.yaml` it creates the environment and nothing else. On a fresh profile run `setup` first (`--yes --model … --vector-store … --harnesses … --harness-scope global` unattended); `install` is the re-link step once a config exists.
- 2026-12-10: **The two meanings of `--harnesses`** (`setup_wizard/cli.py:build_parser`): bare `setup --harnesses` lists detections and exits (`nargs="?"`, `LIST_HARNESSES` sentinel); `setup --harnesses all|cursor,pi` selects. Bare form combined with `--uninstall`/`--install-only` is a parser error, not a silently ignored report.
- 2026-12-10: **`tools/release.py` moves the CHANGELOG heading but never reference links**: after every cut, rewrite `[unreleased]` to `v<new>...HEAD` and add the new version's `releases/tag/v<new>` link in a follow-up commit (the release body is extracted from the CHANGELOG section by `release.yml`).
- 2026-12-10: **Dev scripts carry no shebang**: `core.filemode=false` on the Windows dev host tracks every file `100644`. Invoke as `python tools/<name>.py`; if a shebang is ever required, pair it with `git update-index --chmod=+x <path>` in the same commit.

## harnesses & workspace resolution

- 2026-12-10: **Global harness entries stay workspace-free; project entries are the opposite** (ADR-015/022/029): a global entry carries no `SIMPLE_CI_WORKSPACE_ROOT`, `cwd`, `--workspace`, index-path env, or `env` block — only an optional `serve --harness <NAME>` (carries no project data). A project entry lives in the workspace config and always carries `serve --workspace <abs workspace>`; that pin is machine-specific, so the wizard offers `.gitignore` (via `ignore.IgnoreRules`) for the project config and `.simple-ci/`. Confirm resolution with `get_status.workspace`/`workspace_source`; remove a debug pin by re-running `setup --harnesses <name>`.
- 2026-12-10: **The install record carries no paths** (ADR-029): `setup.harnesses` rows are `name` + union `scope` only (legacy `config`/`workspace` rows ignored on load, stripped on write), and every entry location is re-derived from `harnesses/<name>.py` at use time. Pruning an undetected harness removes its entries via `spec.remove` (both root keys, incl. Cursor's CLI file and `~/.claude.json`) *before* dropping the row, because the row can never be cleaned again. A project row only reaches the workspace the cleanup command runs in — accepted cost of ADR-015.
- 2026-12-10: **The harness entry ladder is CLI-first with no per-client branches in the wizard** (`setup_wizard/entries.install_entry`): plugin `cli_add`/`cli_remove` → `write.install` merge → the client's global entry (with a warning) when it has no project config. Traps: Cursor's CLI writes `%APPDATA%/Cursor/User/settings.json` under `mcp.servers` (`cli_target` only, never `GLOBAL_CONFIGS`, or the merge corrupts editor settings); Zed declares no binaries/CLI (PATH `zed` is usually authzed's SpiceDB CLI) and merges `settings.json`; `.cmd`/`.bat` shims must run via `%COMSPEC% /c` on the `shutil.which`-resolved path (`entries._run_cli`); `cmdc` is safe, bare `cmd` is the Windows shell and never a CLI binary. OpenCode entries carry no `enabled` key (it uses `disabled`) and pin `protocol: legacy` (ADR-036), so its plugin declares `cli_remove` only; `enabled: true` only where the client documents it.
- 2026-12-10: **Workspace resolution waits for the MCP handshake** (ADR-018): `ServerState` defers `load_settings()` to `notifications/initialized` (first `tools/*` call as fallback) because `roots/list` is server-initiated and the SDK parks the read loop during `initialize`; a `--workspace` pin skips the probe entirely. `SIMPLE_CI_ROOTS_TIMEOUT_S` (default 1, 0 disables) bounds it — Command Code's extension advertises roots but never answers, paying the timeout once before falling through to `harness:commandcode`. Early startup lines reach stderr only; the file log handler exists only after the workspace is known.
- 2026-12-10: **The `--harness` marker is optional at runtime; plausible cwds are never overridden** (`harnesses.discover_workspace`, `config._implausible_reason`): with no marker, an implausible cwd (home or a live ancestor's install dir, via `psutil.Process.exe()`) retries `require_marker=False` across every resolver plugin; if none publishes, `load_settings` raises `ConfigError` naming the directory instead of indexing the install tree. Command Code discovery files (`~/.commandcode/ide/<ide>-<8hex>.json`) are not self-cleaning: its resolver accepts only a pid in the live ancestor chain with matching image name, never file recency.
- 2026-12-10: **Detection probes execute binaries — never probe a GUI/no-CLI client** (`harnesses/_probe.py`, `PROBE_TIMEOUT_S=10`): clients whose exe would open a window declare `BINARIES=[]` and rely on `HOME_DIRS` (Claude Desktop has no CLI; Zed's name collides with authzed's SpiceDB CLI). `opencode-cli` is a `CLI_BINARIES` fallback for `cli_remove`, never a probe target (not on PATH). Never probe `cmd` on Windows (the shell): Command Code probes `command-code`/`cmdc` there, `command-code`/`cmd` on POSIX, with `~/.commandcode` as fallback. Hermes `mcp add` is interactive-only (no `cli_add`; the wizard merges its config), and `openclaw mcp` reporting `unknown command` means upgrade OpenClaw — never substitute `openclaw config set`.
- 2026-12-22: **OpenCode entries pin `protocol: legacy` and skip its CLI add** (`harnesses/opencode.py`, ADR-036): OpenCode 2.4+ defaults `protocol: auto`, probing `server/discover` with a 5 s timeout then falling back to `initialize` on the same stdio connection; the mcp SDK 2.x dual-era router locks that connection to 2026-07-28 on the probe, so a missed probe (slow/cold start, several servers starting) fails with "connection is serving the 2026-07-28 protocol; the initialize handshake is not accepted" (anomalyco/opencode#66577, open in 2.6.6). `opencode mcp add` has no `protocol` flag, so the plugin declares `cli_remove` only and `install_entry` merges `opencode.json(c)`; legacy `initialize` is accepted first because the server is dual-era. Do not drop the pin or restore `cli_add` until OpenCode falls back to legacy on a fresh connection.

## logging

- 2026-12-10: **Logging: stderr INFO, file at `log.level` (default `debug`), package pinned to DEBUG** (`logging_setup`): the file handler sits on the root logger with a filter (package `simple_code_indexer.*` at `log.level`, everything else WARNING+), and `configure_console()` gives stderr its own INFO level so propagated package DEBUG never reaches the terminal. The log path follows `index_db_path.parent` (`log_file: null` when unwritable, fail-soft); `detach_file()` keeps tests from leaking handles that break Windows `tmp_path` cleanup. `install_excepthooks()` chains thread/sys hooks (CRITICAL + traceback, idempotent) — tests invoking the global hook must stub pytest's previous hook. `reader.log` carries neither sweep lines (writer thread) nor the pre-handler watchdog banner (stderr only); judge reader identity from the later harness-lookup lines.

## tests & benchmarks

- 2026-12-10: **Tests that spawn a real daemon kill it via `_helpers.kill_daemon`** (pid from `.simple-ci/run/daemon.json`, psutil — not `taskkill`): `tests/test_sidecar_daemon.py`/`test_sidecar_mcp.py` do it in an autouse fixture/`finally`, then clear ready/token, so a detached daemon cannot outlive the suite.
- 2026-12-10: **Benchmarks run in a fresh process per model/backend and never touch the live index** (`tests/retrieval_bench.py`, `tests/bench_matrix.py`): `--local-path DIR` (applied after env overrides are cleared, so `QDRANT_COLLECTION` cannot pin) redirects index/FAISS paths and derives the Qdrant collection from `DIR`; `bench_matrix` gives every run a per-run scratch under `artifacts/bench/<timestamp>/local/` and stops the other embedding container first. `--reset` warns before deleting `<workspace>/.simple-ci/index.db` when no `--local-path` was given. Reports land in gitignored `artifacts/`.

## acp probes

- 2026-12-10: **OpenCode ACP (2.2.5) ignores `session/new.mcpServers`; only the configured entry launches** (`tests/acp_probe._preflight_entry`): never mask or replace that entry for an ACP run — the probe exits 1 before spawning the agent when it is missing or does not launch the tool env. Verify pickup with `opencode debug config` / `mcp connected … tools=3`, not `mcp list` (can falsely report none), and stop the always-on `opencode-cli serve --service` first or its reader inflates `get_status.sessions` to 2. ACP runs may resolve the workspace via `roots` — assert the workspace path, never `workspace_source`. A stale gitignored project entry (e.g. `<repo>/.mcp.json`) is invisible to preflight and keeps a second reader alive: remove that file before killing readers or deleting `.simple-ci/index.db*`/`run/`.
- 2026-12-10: **ACP client mechanics that look like hangs** (`tests/acp_probe.AcpClient`): drain the agent's stderr on a thread (an unread pipe blocks it inside a log write); a message with both `id` and `method` is a server request and must be answered (`session/request_permission` → `allow_once`), method-only is a notification to dispatch — swapping them kills the reader thread and later prompts time out. Parse tool results from `tool_call_update` content with `raw_decode` from the first `{`; never assert on model prose, and retry once / poll `get_status` readiness instead of sampling free-model adherence once. An ACP harness kills its MCP reader on exit with no `unregistered` lines — judge clean shutdown from `writer.log` (`sidecar client disconnected … registered=True`, then idle/flush/lock-released/stopped), not `reader.log`.
