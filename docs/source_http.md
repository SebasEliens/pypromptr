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
    client=None,          # an httpx.Client to reuse
    async_client=None,    # an httpx.AsyncClient for native async fetches
    metadata_model=None,  # Pydantic model that validates frontmatter
)
```

With neither `client` nor `async_client`, the source creates one `httpx.Client()` and reuses it for every request.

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

## Async

With an `async_client`, `aget_prompt` awaits `async_client.request(...)` on the event loop. Without one, it runs the sync request in a thread. The `404` and error-status rules are the same on both paths.

With only an `async_client`, `get_prompt` raises `TypeError`, as `CallablePromptSource` does for an async function. Pass both clients to serve sync and async callers. `keys()` makes no request, so it works with either client.

```python
import httpx

from pypromptr import PromptRegistry
from pypromptr.sources.http import HttpPrompt, HttpPrompts

async def main() -> None:
    async with httpx.AsyncClient() as client:
        source = HttpPrompts({"welcome": HttpPrompt("https://prompts.internal/welcome")}, async_client=client)
        rendered = await PromptRegistry(source).aget("welcome", name="Alice")
```

An `httpx.AsyncClient` belongs to the event loop that first uses it, so create it inside that loop.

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
