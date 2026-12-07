# HttpPrompts reference

`HttpPrompts` fetches each prompt from its own HTTP endpoint. The response body is parsed in the [prompt format](../README.md#prompt-format).

## Install

```bash
pip install "pypromptr[http]"         # adds httpx, for get_prompt
pip install "pypromptr[http-async]"   # adds aiohttp, for native async aget_prompt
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
    async_client=None,    # an aiohttp.ClientSession for native async fetches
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

With an `async_client`, `aget_prompt` sends the request through that `aiohttp.ClientSession` on the event loop. Each `HttpPrompt`'s `method`, `headers` and `timeout` apply, as on the sync path. A `404` raises `KeyError(key)`. Any other error status raises `aiohttp.ClientResponseError`. Without an `async_client`, `aget_prompt` runs the sync request in a thread.

With only an `async_client`, `get_prompt` raises `TypeError`, as `CallablePromptSource` does for an async function. Pass both clients to serve sync and async callers. `keys()` makes no request, so it works with either client.

You own the session. Create it inside the event loop that uses it, and close it when you are done:

```python
import aiohttp

from pypromptr import PromptRegistry
from pypromptr.sources.http import HttpPrompt, HttpPrompts

async def main() -> None:
    async with aiohttp.ClientSession() as session:
        source = HttpPrompts({"welcome": HttpPrompt("https://prompts.internal/welcome")}, async_client=session)
        rendered = await PromptRegistry(source).aget("welcome", name="Alice")
```

An `aiohttp.ClientSession()` opens at most 100 connections at a time. Above 100 concurrent fetches, requests wait for a free connection. To raise the limit, pass `aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=0))`, where `0` means no limit.

### Why not httpx.AsyncClient

`HttpPrompts` raises `TypeError` for an `httpx.AsyncClient`. Under load, its connection pool does its bookkeeping on the event-loop thread, and the cost grows with the number of queued requests. With 500 concurrent fetches it served fewer requests per second than the thread pool and stalled the event loop for seconds. [The benchmark](BENCHMARKS.md#why-aiohttp-not-httpx) has the numbers. The sync `httpx.Client` does not have this problem, because each request runs in a worker thread.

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
