# pypromptr

[![PyPI](https://img.shields.io/pypi/v/pypromptr)](https://pypi.org/project/pypromptr/)

A prompt registry with swappable backends. Keep prompts in markdown files, in memory, or in an external store (S3, Git, HTTP, SQL, MongoDB, LangFuse, LangSmith), and read them through one API.

## Install

```bash
pip install pypromptr
```

The core package depends only on Pydantic and PyYAML. Each external store is an optional extra:

```bash
pip install "pypromptr[s3]"         # also: git, http, http-async, sql, mongo, langfuse, langsmith
```

pypromptr needs Python 3.12 or later.

## Quick start

Put each prompt in its own markdown file. The file name is the prompt key. This is `prompts/welcome.md`:

```markdown
---
title: Welcome
---
## system
You are a friendly assistant.

## user
Say hello to {{name}}.
```

Register the directory and render the prompt:

```python
import pypromptr
from pypromptr import FilePrompts, SimplePrompt

pypromptr.register_prompt_source(FilePrompts("prompts/"))
pypromptr.register_prompt("goodbye", SimplePrompt(content="Goodbye, {{name}}!"))

rendered = pypromptr.get("welcome", name="Alice")
print(rendered.messages)
# [{'role': 'system', 'content': 'You are a friendly assistant.'}, {'role': 'user', 'content': 'Say hello to Alice.'}]
print(pypromptr.get("goodbye", name="Alice").content)
# Goodbye, Alice!
```

The module-level functions use one default registry. The last source you register has the highest priority, and `register_prompt` overrides every source for its key.

## Prompt format

Every text-based source (files, S3, Git, HTTP, SQL, MongoDB) parses prompt text the same way:

- Optional YAML frontmatter between `---` lines becomes the prompt's metadata. Frontmatter that is not valid YAML, or is not a mapping, raises `ValueError`.
- `## system`, `## user` and `## assistant` headings split the body into messages, and the prompt is a `MessagesPrompt`. Without these headings, the whole body is the content of a `SimplePrompt`.
- `render(**kwargs)` replaces each `{{name}}` placeholder with the value you pass. Placeholders you do not pass stay as they are.

`RenderedPrompt.messages` is always a list of `{"role", "content"}` dicts. For a `SimplePrompt` it holds one `user` message, and `RenderedPrompt.content` holds the text.

## Registries

Use `PromptRegistry` for an isolated registry, for example one per application component or one per test. It tries its sources in order, and the first source that has the key wins:

```python
from pypromptr import FilePrompts, InMemoryPrompts, PromptRegistry, SimplePrompt

defaults = InMemoryPrompts({
    "welcome": SimplePrompt(content="Hello, {{name}}!"),
    "goodbye": SimplePrompt(content="Goodbye, {{name}}!"),
})
registry = PromptRegistry(FilePrompts("prompts/"), defaults)

print(registry.keys())
# ['goodbye', 'welcome']
print(registry.get("goodbye", name="Alice").content)
# Goodbye, Alice!
print(type(registry.get_prompt("welcome")).__name__)  # prompts/welcome.md wins over the default
# MessagesPrompt

# Add two registries to try the left one's sources first.
extra = PromptRegistry(InMemoryPrompts({"help": SimplePrompt(content="How can I help?")}))
combined = registry + extra
print(combined.keys())
# ['goodbye', 'help', 'welcome']
```

## Sources

| Source | Import | Extra | Stores |
|--------|--------|-------|--------|
| `InMemoryPrompts` | `pypromptr` | | A dict of key to prompt object. |
| `InMemoryTextPrompts` | `pypromptr` | | A dict of key to prompt text. |
| `FilePrompts` | `pypromptr` | | One file per prompt in a directory. |
| `CallablePromptSource` | `pypromptr` | | A dict of key to a function that returns a prompt. |
| `S3Prompts` | `pypromptr.sources.s3` | `s3` | One object per prompt in an S3-compatible bucket. [Reference](https://github.com/SebasEliens/pypromptr/blob/main/docs/source_s3.md) |
| `GitRepoPrompts` | `pypromptr.sources.git` | `git` | One file per prompt at a Git ref. [Reference](https://github.com/SebasEliens/pypromptr/blob/main/docs/source_gitrepo.md) |
| `HttpPrompts` | `pypromptr.sources.http` | `http`, `http-async` | One URL per prompt. [Reference](https://github.com/SebasEliens/pypromptr/blob/main/docs/source_http.md) |
| `SqlPrompts` | `pypromptr.sources.sql` | `sql` | One row per prompt in a SQL table. [Reference](https://github.com/SebasEliens/pypromptr/blob/main/docs/source_sql.md) |
| `MongoPrompts` | `pypromptr.sources.mongo` | `mongo` | One document per prompt in a MongoDB collection. [Reference](https://github.com/SebasEliens/pypromptr/blob/main/docs/source_mongo.md) |
| `LangFusePrompts` | `pypromptr.sources.langfuse` | `langfuse` | Prompts managed in LangFuse. |
| `LangSmithPrompts` | `pypromptr.sources.langsmith` | `langsmith` | Prompts managed in LangSmith. |

### LangFuse

`LangFusePrompts()` reads `LANGFUSE_SECRET_KEY`, `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_HOST` from the environment. You can also pass `secret_key`, `public_key` and `host`, or an existing `client`. The prompt's LangFuse `config` becomes its metadata.

```python
from pypromptr import PromptRegistry
from pypromptr.sources.langfuse import LangFusePrompts

registry = PromptRegistry(LangFusePrompts())
print(registry.get("welcome", name="Alice").content)
# Hello, Alice!
```

### LangSmith

`LangSmithPrompts` maps your keys to LangSmith prompt identifiers (`"owner/name"` or `"owner/name:commit"`). It reads `LANGSMITH_API_KEY` from the environment, or takes `api_key`, `api_url` or an existing `client`. LangChain `{name}` variables become `{{name}}` placeholders.

```python
from pypromptr import PromptRegistry
from pypromptr.sources.langsmith import LangSmithPrompts

registry = PromptRegistry(LangSmithPrompts({"welcome": "my-org/welcome"}))
print(registry.get("welcome", name="Alice").content)
# Hello, Alice!
```

### MongoDB

Each prompt is a document `{"key": ..., "content": ..., "metadata": {...}}`. `content` uses the prompt format above. `where` is an equality filter on other fields, such as an environment:

```python
from pypromptr import PromptRegistry
from pypromptr.sources.mongo import MongoPrompts

registry = PromptRegistry(MongoPrompts("mongodb://localhost/app", where={"env": "prod"}))
print(registry.get("welcome", name="Alice").content)
# Hello, Alice!
```

## Your own store

The fastest way to plug in custom retrieval is `CallablePromptSource`. Each value is a function with no arguments that returns a prompt:

```python
from pypromptr import CallablePromptSource, PromptRegistry, SimplePrompt

flags = {"tone": "formal"}

def greeting() -> SimplePrompt:
    text = "Good day, {{name}}." if flags["tone"] == "formal" else "Hey {{name}}!"
    return SimplePrompt(content=text)

registry = PromptRegistry(CallablePromptSource({"greeting": greeting}))
print(registry.get("greeting", name="Alice").content)
# Good day, Alice.
```

If your store holds one text document per key, subclass `TextPrompts`. Implement `keys()` and `read(key)`, and raise `KeyError(key)` for a missing key. The base class parses the text in the prompt format above:

```python
import os

from pypromptr import PromptRegistry, TextPrompts

class EnvPrompts(TextPrompts):
    """Prompts in environment variables named PROMPT_<KEY>."""

    def keys(self) -> list[str]:
        return [name.removeprefix("PROMPT_").lower() for name in os.environ if name.startswith("PROMPT_")]

    def read(self, key: str) -> str:
        try:
            return os.environ[f"PROMPT_{key.upper()}"]
        except KeyError:
            raise KeyError(key) from None

os.environ["PROMPT_GREETING"] = "Hi {{name}}!"
print(PromptRegistry(EnvPrompts()).get("greeting", name="Alice").content)
# Hi Alice!
```

Any object with `get_prompt(key)` is a source. `keys()`, `async akeys()` and `async aget_prompt(key)` are optional:

```python
from pypromptr import PromptRegistry, SimplePrompt

class VersionedPrompts:
    """Serves the latest version of each prompt."""

    def __init__(self, versions: dict[str, list[str]]) -> None:
        self._versions = versions

    def keys(self) -> list[str]:
        return list(self._versions)

    def get_prompt(self, key: str) -> SimplePrompt:
        if key not in self._versions:
            raise KeyError(key)  # a missing key must raise KeyError
        history = self._versions[key]
        return SimplePrompt(content=history[-1], metadata={"version": len(history)})

registry = PromptRegistry(VersionedPrompts({"welcome": ["Hi {{name}}", "Hello, {{name}}!"]}))
print(registry.get_prompt("welcome").metadata.version)
# 2
```

The registry treats `KeyError` as "not in this source" and tries the next source. Any other exception reaches the caller. [Adding a prompt store](https://github.com/SebasEliens/pypromptr/blob/main/docs/ADDING_A_PROMPT_STORE.md) describes the full contract.

## Async

Async calls never run a source's blocking I/O on the event loop. `aget_prompt` and `aget` await sources that implement `aget_prompt`, such as `CachedPromptSource` and async functions in `CallablePromptSource`. They run every other source's `get_prompt` in a thread pool. `PromptRegistry.akeys()` does the same for key listing: it awaits a source's `akeys()` when it has one, else runs its `keys()` in a thread, and shares the cache of `keys()`.

Two sources do native async I/O when you give them an async client:

- `HttpPrompts(..., async_client=aiohttp.ClientSession())`, with the `http-async` extra. `httpx.AsyncClient` is not supported, because its connection pool stalls the event loop under load. The sync `httpx.Client` is fine. [Reference](https://github.com/SebasEliens/pypromptr/blob/main/docs/source_http.md#async)
- `MongoPrompts(async_client=pymongo.AsyncMongoClient(uri))`. [Reference](https://github.com/SebasEliens/pypromptr/blob/main/docs/source_mongo.md#async)

Pass the sync client too if you also call `get_prompt`. With only an async client, `get_prompt` raises `TypeError`. A `TextPrompts` subclass built on an async client overrides `async aread(key)`, and `async akeys()` if listing does I/O. For a one-off async fetch, use an async function in `CallablePromptSource`:

```python
import asyncio

import pypromptr
from pypromptr import CallablePromptSource, SimplePrompt

async def fetch_welcome() -> SimplePrompt:
    await asyncio.sleep(0)  # stands in for an HTTP call or a database query
    return SimplePrompt(content="Hello, {{name}}!")

pypromptr.register_prompt_source(CallablePromptSource({"welcome": fetch_welcome}))
rendered = await pypromptr.aget("welcome", name="Alice")
print(rendered.content)
# Hello, Alice!
```

## Caching

Wrap any source in `CachedPromptSource` so that repeated lookups do not fetch again:

```python
from pypromptr import CachedPromptSource, FilePrompts, PromptRegistry

source = CachedPromptSource(FilePrompts("prompts/"), ttl=300, strategy="swr")
registry = PromptRegistry(source)
registry.get("welcome", name="Alice")

source.invalidate("welcome")  # evict one key
source.clear()                # evict every key
```

- `strategy="ttl"` (the default) serves the cached prompt until `ttl` seconds pass, then fetches again while the caller waits.
- `strategy="swr"` (stale-while-revalidate) serves the cached prompt even after it expires and refreshes it in the background. After the first fetch, callers never wait. Use it for remote sources.
- `ttl=None` caches each prompt until you invalidate it.

The cache stores `keys()` with the same `ttl`. It never caches errors.

## Typed metadata

Pass a Pydantic model as `metadata_model` to validate each prompt's metadata. `FilePrompts`, `InMemoryTextPrompts`, `S3Prompts`, `GitRepoPrompts`, `HttpPrompts`, `SqlPrompts` and `MongoPrompts` accept it:

```python
from pydantic import BaseModel

from pypromptr import FilePrompts, PromptRegistry

class PromptMeta(BaseModel):
    title: str
    temperature: float = 0.7

registry = PromptRegistry(FilePrompts("prompts/", metadata_model=PromptMeta))
print(registry.get_prompt("welcome").metadata)
# title='Welcome' temperature=0.7
```

Metadata that does not match the model raises `pydantic.ValidationError` when you fetch the prompt. Without a model, metadata is a `PromptMetadata` that accepts any keys.

## Lazy loading

Sources load a prompt only when you ask for its key. `PromptRegistry.keys()` asks each source for its keys on the first call and caches the result for the registry's lifetime. To fail at startup when a prompt is missing or malformed, pass `validate_at_init=True`: the registry then fetches every key when you create it.

## Feedback

Found a bug or have a question? [Open an issue](https://github.com/SebasEliens/pypromptr/issues).
