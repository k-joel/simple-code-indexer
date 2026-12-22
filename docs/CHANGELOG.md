# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- **Vector identity now includes the embedding model** (ADR-033). Switching embedding models — even
  to another model with the same dimension — invalidates stored vectors and re-embeds on upgrade,
  instead of silently mixing two vector spaces in one index. Derived Qdrant collection names also
  use a wider path hash, and workspace paths are case-folded only on a case-insensitive filesystem
  (measured, not assumed from the platform).
- Hardening across config validation (env overrides now genuinely win over invalid file values),
  the sidecar writer lease and identity checks, watcher debouncing, and setup-wizard harness
  installation; see the audit fix series in git history.
- **A workspace's own `harnesses/` directory is no longer a plugin source.** Only the builtins and
  this checkout's tracked `harnesses/` are loaded, so the tree being indexed can never inject code
  that the server executes.

### Fixed

- OpenCode harness entries now pin `protocol: legacy` and are always written by merging
  `opencode.json(c)`, avoiding OpenCode 2.4+'s `server/discover` timeout race against the server's
  2026-07-28 protocol (ADR-036; upstream anomalyco/opencode#66577).
- Switching embedding models with a **pinned** `qdrant.collection` now invalidates and re-embeds
  instead of leaving old-model points in the collection (the vector fingerprint is part of the
  Qdrant binding).
- A source file with more chunks than SQLite's bound-parameter limit no longer fails its vector
  write (and re-embeds on every sweep); the existence check is batched.
- One unreadable file no longer keeps `symbol_map_version` unstamped, which re-parsed the whole
  index on every start. Failures are recorded and retried on their own.
- Semantic search no longer counts the whole sqlite-vec table on every query.
- Qdrant indexes the `path` payload field, so per-file vector cleanup stops scanning the collection.
- `symbol_lookup` reports the *resolved* name for a single prefix hit, not the typed prefix.
- Config-file warnings (unknown or duplicate keys) now appear in `writer.log`/`embed.log`/
  `reader.log`, not only on stderr.
- Drop-in plugins may declare `entry`/`render`/`remove` parameters positionally; the arity check
  binds the call the way the call sites do.

## [0.1.1] - 2026-12-01

### Highlights

- **First release, published on PyPI.** Install with `uvx simple-code-indexer setup`.
- **Hybrid code search over MCP.** `search_code` (lexical FTS5 + semantic), `symbol_lookup`, and `get_status` tools for AI coding assistants.
- **322 languages.** Tree-sitter indexing with chunk, lexical, and semantic search; symbol lookup for 174 of them, including embedded code in Vue, Svelte, Astro, Heex, Blade, and Templ.
- **Zero-service semantic search.** Vectors live in the same SQLite index (sqlite-vec); FAISS and Qdrant are selectable backends.
- **One-command setup for 17 MCP clients.** Claude Code, VS Code, Cursor, OpenCode, Codex, Gemini CLI, Zed, Windsurf, Goose, and more.
- **Always-fresh index.** A per-workspace sidecar daemon re-indexes on save, shared by every connected harness.

### Added

- `simple-code-indexer` CLI: `setup`, `install`, `serve`, `uninstall`, `status`, `version`; installs as a uv tool (`uvx simple-code-indexer setup`).
- Workspace discovery from MCP roots, harness plugins, or the working directory.
- `.gitignore`-aware indexing and watching, batched embedding with retries, optional periodic sweep.
- OpenAI-compatible embedding endpoints; EmbeddingGemma 2 (768-dim) is the default model.

[unreleased]: https://github.com/k-joel/simple-code-indexer/compare/v0.1.1...HEAD
[0.1.1]: https://github.com/k-joel/simple-code-indexer/releases/tag/v0.1.1
