# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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
