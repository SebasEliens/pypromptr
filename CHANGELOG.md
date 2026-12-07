# Changelog

All notable changes to this project are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This project uses [semantic versioning](https://semver.org/).

## [0.1.0] - Unreleased

First release.

### Registries
- `PromptRegistry(*sources)` tries its sources in order and returns the first match. `get_prompt(key)` returns the prompt, and `get(key, **variables)` returns it rendered. `keys()` lists the keys of every source. `registry + other` combines two registries. `validate_at_init=True` fetches every key at construction.
- `aget_prompt` and `aget` await sources that implement `aget_prompt` and run other sources in a thread pool.
- `akeys()` lists keys without blocking the event loop: it awaits a source's `akeys()`, or runs its `keys()` in a thread, and shares the cache of `keys()`.
- A module-level default registry: `register_prompt`, `register_prompt_source`, `get_prompt`, `get`, `aget_prompt`, `aget` and `clear`. The last registered source has the highest priority, and `register_prompt` overrides every source.

### Prompts
- `SimplePrompt` (one block of text) and `MessagesPrompt` (a list of `{"role", "content"}` messages). `render(**variables)` replaces `{{name}}` placeholders and returns a `RenderedPrompt`.
- Metadata is any Pydantic model. It defaults to `PromptMetadata`, which accepts any keys. A plain dict becomes a `PromptMetadata`.
- One text format for all text-based sources: optional YAML frontmatter becomes metadata, and `## system`, `## user` and `## assistant` headings make a `MessagesPrompt`. Malformed frontmatter raises `ValueError`. A `metadata_model` validates metadata.

### Sources
- Built in: `InMemoryPrompts`, `InMemoryTextPrompts`, `FilePrompts` and `CallablePromptSource` (sync or async functions).
- Optional extras: `S3Prompts` (`s3`), `GitRepoPrompts` (`git`), `HttpPrompts` (`http` for the sync client, `http-async` for the async one), `SqlPrompts` (`sql`), `MongoPrompts` (`mongo`), `LangFusePrompts` (`langfuse`) and `LangSmithPrompts` (`langsmith`).
- `SqlPrompts` and `MongoPrompts` read metadata from their own column or field, which overrides frontmatter. `SqlPrompts` accepts JSON text or a JSON column that the driver decodes, and raises `ValueError` for invalid JSON.
- `TextPrompts`, a base class for any store that keeps one text document per key, and the `PromptSource`, `KeyedPromptSource`, `AsyncKeyedPromptSource` and `AsyncPromptSource` protocols for custom sources. `TextPrompts.aget_prompt` reads through an overridable `async aread(key)`, which runs `read` in a thread by default.
- `HttpPrompts` takes an `httpx.Client` (`client=`) and an `aiohttp.ClientSession` (`async_client=`) and reuses them. You open and close the session. `MongoPrompts` takes a pymongo `AsyncMongoClient` (`async_client=`). With an async client their async methods do native async I/O. With only an async client their sync methods raise `TypeError`. The `mongo` extra needs pymongo 4.13 or later, and the `http-async` extra needs aiohttp 3.9 or later.
- `HttpPrompts` rejects an `httpx.AsyncClient` with `TypeError`. Under 500 concurrent calls its connection pool served 148 to 283 req/s and stalled the event loop for up to 2.7 s. An `aiohttp.ClientSession()` served 4,584 req/s with a longest stall of 12.3 ms. See [docs/BENCHMARKS.md](docs/BENCHMARKS.md#why-aiohttp-not-httpx).
- `CachedPromptSource` caches any source with a TTL or a stale-while-revalidate strategy. It runs one fetch per key at a time and never caches errors. It has `akeys()` too, which lists through the wrapped source's `akeys()` and shares the `keys()` cache.
