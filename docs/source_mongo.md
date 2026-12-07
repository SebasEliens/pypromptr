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
    database=None,              # default: the URI's database
    collection="prompts",
    key_field="key",
    content_field="content",
    metadata_field="metadata",  # optional sub-document
    where=None,                 # equality filter, for example {"env": "prod"}
    metadata_model=None,        # Pydantic model that validates metadata
)
```

Give `uri` or `client`. `MongoClient` is thread-safe and pools connections, so share one client across sources.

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

## Example

```python
from pypromptr import PromptRegistry
from pypromptr.sources.mongo import MongoPrompts

registry = PromptRegistry(MongoPrompts("mongodb://db/app", where={"env": "prod"}))
rendered = registry.get("welcome", name="Alice")
```
