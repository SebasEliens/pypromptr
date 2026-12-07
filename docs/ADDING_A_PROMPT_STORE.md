# Adding a prompt store

pypromptr's registry works with any **PromptSource**: implement `get_prompt(key)` and pass it to `PromptRegistry(source, ...)`.

## Contract

### Required: `get_prompt(key: str) -> PromptLike`

Load and return the prompt for `key`. Return one of the pypromptr prompt types: `SimplePrompt` (one content block) or `MessagesPrompt` (role/content messages). Both substitute `{{name}}` placeholders on render.

**KeyError contract:** raise `KeyError(key)` when the key does not exist in your source. The registry catches `KeyError` to fall through to the next source in the chain. If your backend raises a different exception for missing keys (e.g. `FileNotFoundError`, `ValueError`), convert it to `KeyError` — otherwise the chain breaks and the error propagates to the caller.

```python
def get_prompt(self, key: str) -> PromptLike:
    try:
        data = self._backend.fetch(key)
    except BackendNotFoundError:
        raise KeyError(key)  # must be KeyError
    return SimplePrompt(content=data["content"])
```

Other errors (network failures, parse errors, auth failures) may propagate freely.

### Optional: `async aget_prompt(key: str) -> PromptLike`

Implement for native async I/O (aiohttp, asyncpg, etc.). When present, `PromptRegistry.aget_prompt` awaits it directly instead of wrapping `get_prompt` in a thread pool. The same KeyError contract applies: raise `KeyError(key)` when the key is not found, let other errors propagate.

### Optional: `keys() -> list[str]`

Return the prompt keys **without** loading prompt bodies. `PromptRegistry.keys()` calls it on its first call and caches the result; `validate_at_init=True` fetches every key it returns. Sources without `keys()` are skipped for enumeration but still participate fully in resolution.

Omit `keys()` if listing all prompts is expensive or unsupported by your backend (e.g. a remote store with no list API).

### Optional: `async akeys() -> list[str]`

The async form of `keys()`. When present, `PromptRegistry.akeys()` awaits it. Without it, `akeys()` runs `keys()` in a thread, so a blocking `keys()` never stalls the event loop. `PromptRegistry.keys()` and `akeys()` share one cache.

## Text stores: subclass `TextPrompts`

If your store holds one text document per key (files, objects, blobs, rows of markdown), subclass `TextPrompts` and implement two methods. Parsing is shared: YAML frontmatter becomes metadata (validated by `metadata_model`), and `## system` / `## user` / `## assistant` sections become a `MessagesPrompt`.

```python
from pypromptr import TextPrompts

class MyStorePrompts(TextPrompts):
    def __init__(self, client, *, metadata_model=None):
        super().__init__(metadata_model=metadata_model)
        self._client = client

    def keys(self) -> list[str]:
        return self._client.list_names()

    def read(self, key: str) -> str:
        try:
            return self._client.fetch_text(key)
        except MyStoreNotFound:
            raise KeyError(key) from None
```

`TextPrompts.aget_prompt` parses the text from `async aread(key)`, which runs `read` in a thread by default. If your store has an async client, override `aread` (and `akeys` if listing does I/O) to fetch on the event loop, as `HttpPrompts` does with an `aiohttp.ClientSession`. The same `KeyError` contract applies.

If your store keeps metadata in its own field rather than in frontmatter (as `SqlPrompts` does with its JSON column), implement `get_prompt` yourself and parse the text with `parse_prompt_text(text, metadata_model, metadata=fields)` from `pypromptr._parsing`; `fields` override frontmatter keys.

## Built-in sources

- **InMemoryPrompts** — dict of key → prompt; no I/O.
- **FilePrompts**, **S3Prompts**, **GitRepoPrompts**, **HttpPrompts** — `TextPrompts` over a directory, a bucket, a Git ref, or HTTP endpoints.
- **InMemoryTextPrompts** — `TextPrompts` over a dict of key → raw text; handy in tests.
- **SqlPrompts**, **MongoPrompts** — optional extras (`sql`, `mongo`); one row or document per key, metadata in its own column or field.
- **LangFusePrompts**, **LangSmithPrompts** — optional extras (`langfuse`, `langsmith`); prompts managed in those services.
- **CallablePromptSource** — dict of key → function that returns a prompt.
