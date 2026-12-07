# Design: MongoPrompts

## Motivation

Teams that already run MongoDB can keep prompts beside their application data and change them without a deploy. An equality filter on extra fields (`env`, `version`, `tenant`) selects one variant per key from a shared collection.

## Optional dependency

```bash
pip install pypromptr[mongo]
# adds: pymongo
```

## Interface

```python
from pypromptr.sources.mongo import MongoPrompts

source = MongoPrompts(
    "mongodb://localhost:27017/app",  # connection URI
    # OR pass an existing pymongo MongoClient
    client=my_client,

    database=None,              # database name; default: the URI's default database
    collection="prompts",       # default: "prompts"
    key_field="key",            # field holding the prompt key; default: "key"
    content_field="content",    # field holding the prompt text; default: "content"
    metadata_field="metadata",  # optional sub-document; default: "metadata"
    where=None,                 # equality filter, e.g. {"env": "prod"}
    metadata_model=None,        # pydantic model to validate metadata
)
```

## Document shape

```json
{
  "key": "welcome",
  "content": "## system\nYou are helpful.\n\n## user\nHi {{name}}!",
  "metadata": {"title": "Welcome"},
  "env": "prod"
}
```

`content` is parsed like a markdown prompt file: optional YAML frontmatter becomes metadata, and `## system` / `## user` / `## assistant` sections make a `MessagesPrompt`; otherwise the text is a `SimplePrompt`. Keys in `metadata` override frontmatter keys. Fields not named here are ignored unless `where` filters on them.

## Behaviour

### `keys() -> list[str]`
`find(where, {key_field: 1})`. Projects the key field only, so prompt bodies are not loaded. Called at registry init.

### `get_prompt(key: str) -> PromptLike`
`find_one({**where, key_field: key})`. Raises `KeyError(key)` if no document matches. Add a unique index on the key field plus your filter fields so each lookup matches at most one document.

## Notes

- pymongo is imported lazily, so `import pypromptr` works without it.
- `MongoClient` is thread-safe and pools connections; share one client across sources.
- No caching; wrap the source in `CachedPromptSource` to avoid a round trip per lookup.

## Example

```python
from pypromptr import PromptRegistry
from pypromptr.sources.mongo import MongoPrompts

registry = PromptRegistry(
    MongoPrompts("mongodb://db/app", where={"env": "prod"}),
)
rendered = registry.get("welcome", name="Alice")
```
