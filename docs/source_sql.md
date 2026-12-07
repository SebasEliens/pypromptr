# SqlPrompts reference

`SqlPrompts` reads one row per prompt from a SQL table through SQLAlchemy. It works with any database that SQLAlchemy supports, such as PostgreSQL, MySQL and SQLite. The content column is parsed in the [prompt format](../README.md#prompt-format).

## Install

```bash
pip install "pypromptr[sql]"   # adds SQLAlchemy; install your database driver too
```

## Constructor

```python
from pypromptr.sources.sql import SqlPrompts

source = SqlPrompts(
    "postgresql+psycopg://user:pass@localhost/app",  # url, or pass engine=
    engine=None,                # an existing SQLAlchemy engine
    table="prompts",
    key_column="key",
    content_column="content",
    metadata_column="metadata",
    where=None,                 # equality filter, for example {"env": "prod"}
    metadata_model=None,        # Pydantic model that validates metadata
)
```

Give `url` or `engine`. With `url`, the source creates an engine with `create_engine(url)`.

`where` is a dict of column name to value. Each pair becomes an `AND`-joined `column = :value` condition, with the value as a bound parameter. The table name, the column names, and the `where` keys go into the SQL text as written. Set them from your code, never from user input.

## Expected schema

```sql
CREATE TABLE prompts (
    key      TEXT PRIMARY KEY,
    content  TEXT NOT NULL,
    metadata JSONB             -- a JSON object, as JSON, JSONB or text; NULL for none
);
```

The source ignores other columns unless `where` names them. If you filter on a column such as `env`, make `(key, env)` unique so each lookup matches one row.

## Behavior

- `keys()` runs `SELECT key FROM prompts [WHERE ...]`.
- `get_prompt(key)` runs `SELECT content, metadata FROM prompts WHERE [...] AND key = :key`. No row raises `KeyError(key)`.
- The metadata column holds a JSON object: a JSON or JSONB column that the driver decodes, or JSON text. Its keys override frontmatter keys in `content`. NULL or an empty value means no metadata. Text that is not valid JSON raises `ValueError`.
- Every call runs a query on a pooled connection. Wrap the source in `CachedPromptSource` to cache prompts.

## Example

```python
from pypromptr import PromptRegistry
from pypromptr.sources.sql import SqlPrompts

registry = PromptRegistry(SqlPrompts("sqlite:///prompts.db", where={"env": "prod"}))
rendered = registry.get("welcome", name="Alice")
```
