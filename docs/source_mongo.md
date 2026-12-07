# MongoPrompts reference

`MongoPrompts` reads one document per prompt from a MongoDB collection. The content field is parsed in the [prompt format](../README.md#prompt-format).

## Install

```bash
pip install "pypromptr[mongo]"   # adds pymongo
```

## Constructor

```python
from pypromptr.sources.mongo import MongoPrompts

source = MongoPrompts(
    "mongodb://localhost:27017/app",  # uri, or pass client=
    client=None,                # an existing pymongo MongoClient
    async_client=None,          # a pymongo AsyncMongoClient for native async reads
    database=None,              # default: the client's default database
    collection="prompts",
    key_field="key",
    content_field="content",
    metadata_field="metadata",  # optional sub-document
    where=None,                 # equality filter, for example {"env": "prod"}
    metadata_model=None,        # Pydantic model that validates metadata
)
```

Give `uri`, `client` or `async_client`. `MongoClient` is thread-safe and pools connections, so share one client across sources.

## Document shape

```json
{
  "key": "welcome",
  "content": "## system\nYou are helpful.\n\n## user\nHi {{name}}!",
  "metadata": {"title": "Welcome"},
  "env": "prod"
}
```

Keys in `metadata` override frontmatter keys in `content`. The source ignores other fields unless `where` names them.

## Behavior

- `keys()` runs `find(where)` and reads only the key field, so it loads no prompt text.
- `get_prompt(key)` runs `find_one({**where, key_field: key})`. No match raises `KeyError(key)`. Add a unique index on the key field plus your `where` fields so each lookup matches one document.
- Every `get_prompt` call queries the database. Wrap the source in `CachedPromptSource` to cache prompts.

## Async

With an `async_client` (pymongo's `AsyncMongoClient`, pymongo 4.13 or later), `aget_prompt` and `akeys` run the same queries natively on the event loop. Without one, they run `get_prompt` and `keys` in a thread.

With only an `async_client`, `get_prompt` and `keys` raise `TypeError`, as `CallablePromptSource` does for an async function. Pass `uri` or `client` as well to serve sync callers.

```python
from pymongo import AsyncMongoClient

from pypromptr import PromptRegistry
from pypromptr.sources.mongo import MongoPrompts

async def main() -> None:
    source = MongoPrompts(async_client=AsyncMongoClient("mongodb://db/app"), where={"env": "prod"})
    registry = PromptRegistry(source)
    print(await registry.akeys())
    rendered = await registry.aget("welcome", name="Alice")
```

A `CachedPromptSource` around an async-only `MongoPrompts` caches prompts but lists keys through the sync `keys()`, so give it a sync client too if you list keys.

## Example

```python
from pypromptr import PromptRegistry
from pypromptr.sources.mongo import MongoPrompts

registry = PromptRegistry(MongoPrompts("mongodb://db/app", where={"env": "prod"}))
rendered = registry.get("welcome", name="Alice")
```
