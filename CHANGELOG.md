# Changelog

All notable changes to this project will be documented here.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This project uses [semantic versioning](https://semver.org/).

## [Unreleased]

### Added
- `MongoPrompts` source (`pip install pypromptr[mongo]`): one prompt per document in a MongoDB collection, with configurable field names, an optional metadata sub-document and an equality filter.
- `SqlPrompts(metadata_model=...)` validates each prompt's merged frontmatter and metadata-column values with a Pydantic model, like the other sources.

### Changed
- `SimplePrompt` and `MessagesPrompt` now substitute `{{name}}` placeholders on `render(**kwargs)`. `SimplePromptTemplate` and `MessagesPromptTemplate` are removed; use the plain types.

### Fixed
- `SqlPrompts` dropped metadata when the driver returned a JSON/JSONB column as a dict, and silently replaced malformed metadata JSON with empty metadata; it now uses the dict and raises `ValueError` on invalid JSON.
- Prompts loaded by `FilePrompts`, `S3Prompts`, `GitRepoPrompts` and `HttpPrompts` ignored template variables on render.
- The default registry's `aget`/`aget_prompt` ran every source's sync `get_prompt` in a thread, so native async sources (async `CallablePromptSource` entries, `CachedPromptSource`) failed or skipped their async path. Both registries now share one resolver.
- `GitRepoPrompts` listed prompts in subdirectories by file name but could not read them. Nested prompts are now keyed by their path under `path`, e.g. `team/welcome`.
- `LangSmithPrompts` turned `{var}` into a placeholder inside literal chat messages (`SystemMessage`, `HumanMessage`, `AIMessage`, `ChatMessage`). Only template messages are converted now; literal text is kept verbatim.

## [0.1.0] — 2026-06-21

### Added
- `PromptRegistry` — single entry point; accepts multiple sources tried in order (first wins), with `+` for combining registries.
- `InMemoryPrompts` — dict-backed source; no I/O.
- `FilePrompts` — directory of markdown files; keys from filenames; lazy load on `get_prompt(key)`.
- `FilePromptsConfig` — configurable extension, parsing strategy, and message delimiters.
- Prompt types: `SimplePrompt`, `SimplePromptTemplate`, `MessagesPrompt`, `MessagesPromptTemplate`, `RenderedPrompt`, `Message`.
- Optional LangFuse source via `pip install pypromptr[langfuse]`.
- `PromptSource` protocol and `PromptLike` type alias exported for custom backend authors.
- `PromptRegistry.aget_prompt(key)` and `PromptRegistry.aget(key, **kwargs)` — async versions of `get_prompt`/`get`; blocking source I/O runs in a thread pool via `asyncio.to_thread`.
- Module-level default registry: `register_prompt`, `register_prompt_source`, `get_prompt`, `get`, `aget_prompt`, `aget`, `clear`.

### Fixed
- `FilePrompts.get_prompt()` had a TOCTOU race (existence check then read); replaced with direct `read_text()` converting `FileNotFoundError` to `KeyError`.
