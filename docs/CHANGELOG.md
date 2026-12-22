# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.2] - 2026-12-22

### Changed

- Switching the embedding model, even at the same dimension or with a pinned `qdrant.collection`, now invalidates and re-embeds the workspace instead of mixing vectors from two models. Existing indexes re-embed once on upgrade.
- Derived Qdrant collection names now include the embedding model and a longer workspace-path hash, and workspace paths are case-folded only on case-insensitive filesystems; existing derived collections are left in place.
- `symbol_lookup` now returns consistent `symbol`, `found`, `matches`, and `truncated` fields for zero, one, or many matches, caps results at 100, and keeps the flat fields on single-match responses.
- Indexing skips non-regular files and files larger than 10 MiB, logging a warning instead of reading them.
- Malformed URLs, out-of-range numeric settings, prompt templates with invalid placeholders, and invalid Docker service names are rejected with clear errors when configuration loads; relative `compose_file` paths resolve from the workspace root.
- Setup warns when rewriting a JSONC client config will drop comments or trailing commas.

### Removed

- **BREAKING:** Harness plugins in `<workspace>/harnesses/` are no longer loaded, so an indexed workspace cannot execute code in the server. Custom harness plugins must live in the repository's `harnesses/` directory.

### Fixed

- OpenCode entries now pin `protocol: legacy` and are written directly into `opencode.json(c)`, fixing intermittent MCP startup timeouts on OpenCode 2.4+.
- Environment overrides now win over invalid config-file values, and empty environment variables count as unset instead of masking file settings (the prompt-prefix variables still treat empty as disabled).
- Unknown and duplicate keys in the config file now produce warnings in the workspace log (`writer.log`, `embed.log`, or `reader.log`) instead of being silently ignored or shown only on stderr.
- `symbol_lookup` now reports the resolved symbol name for a single prefix match instead of the text that was typed.
- A recycled process ID no longer makes a dead sidecar daemon or index writer look alive, and a reader can no longer evict an active sidecar session or delete the files of a replacement daemon.
- `get_status` now reports the writer's actual uptime and embedding health, and cached sidecar status expires instead of showing a dead daemon as healthy.
- Qdrant re-indexing now removes stale vectors for chunks that no longer exist, and collections create a `path` payload index automatically so per-file cleanup does not scan the whole collection.
- Files with more chunks than SQLite's bound-parameter limit no longer fail their sqlite-vec vector write and re-embed on every sweep.
- A single unreadable or unparseable file no longer forces the whole index to be re-parsed on every startup; only failed files are retried.
- When the embedding endpoint fails during a sweep, the remaining files still receive lexical entries and their vectors are retried on the next sweep.
- Re-embedding processes pending files in pages rather than loading every pending chunk at once, and a file that stays pending cannot trap the pass in a loop.
- A transient tree-sitter grammar load failure now retries once and falls back to regex symbols instead of failing symbol extraction.
- Moving or deleting a directory now triggers a reconciliation sweep so files at old paths are removed and new locations are indexed.
- Periodic reconciliation sweeps no longer stop being scheduled after the startup sweep or pile up requests behind a sweep that has not finished.
- Twig macro signatures now show only the declaration line instead of the whole macro body.
- Harness setup now finds CLIs under fallback binary names, verifies project entries pin the current workspace, does not record failed writes as installed, and skips a second harness whose entry was already written to a shared config file.
- Drop-in harness plugins may declare `entry`, `render`, and `remove` parameters positionally as well as by keyword.

### Security

- Config and sidecar token files are now written atomically with `0600` permissions on POSIX before secret data is written, and secret setup prompts no longer echo on interactive terminals.
- Model downloads now drop the `Authorization` header when a redirect crosses to another host.
- The uv bootstrap script is now pinned to a specific version and its URL is printed before execution.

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

[unreleased]: https://github.com/k-joel/simple-code-indexer/compare/v0.1.2...HEAD
[0.1.2]: https://github.com/k-joel/simple-code-indexer/releases/tag/v0.1.2
[0.1.1]: https://github.com/k-joel/simple-code-indexer/releases/tag/v0.1.1
