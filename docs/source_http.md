# HttpPrompts reference

`HttpPrompts` fetches each prompt from its own HTTP endpoint. The response body is parsed in the [prompt format](../README.md#prompt-format).

## Install

```bash
pip install "pypromptr[http]"   # adds httpx
```

## Constructor

```python
from pypromptr.sources.http import HttpPrompt, HttpPrompts

source = HttpPrompts(
    {
        "system": HttpPrompt("https://prompts.internal/system"),
        "welcome": HttpPrompt("https://prompts.internal/welcome", headers={"X-Version": "2"}),
    },
    client=None,          # an httpx.Client to reuse; default: a new httpx.Client()
    metadata_model=None,  # Pydantic model that validates frontmatter
)
```

`HttpPrompt` describes one request:

| Field | Default | Meaning |
|-------|---------|---------|
| `url` | required | The URL to request. |
| `method` | `"GET"` | The HTTP method. |
| `headers` | `{}` | Request headers, for example `Authorization`. |
| `timeout` | `5.0` | Timeout in seconds. |

Each key has its own fully specified request. There is no base URL and no URL template, so the source never requests a URL you did not list.

## Behavior

- `keys()` returns the mapping's keys. It makes no request.
- `get_prompt(key)` raises `KeyError(key)` for a key that is not in the mapping, without a request. Otherwise it sends the request. A `404` response raises `KeyError(key)`. Any other error status raises `httpx.HTTPStatusError`.
- Every `get_prompt` call sends a request. Wrap the source in `CachedPromptSource` to cache responses.

## Example

```python
from pypromptr import CachedPromptSource, PromptRegistry
from pypromptr.sources.http import HttpPrompt, HttpPrompts

auth = {"Authorization": "Bearer <token>"}
registry = PromptRegistry(
    CachedPromptSource(
        HttpPrompts({"welcome": HttpPrompt("https://prompts.internal/v2/welcome", headers=auth)}),
        ttl=60,
        strategy="swr",
    )
)
rendered = registry.get("welcome", name="Alice")
```
