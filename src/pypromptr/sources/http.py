"""HttpPrompts: PromptSource that fetches prompts from HTTP endpoints.

Requires pip install pypromptr[http] for the sync httpx client, pypromptr[http-async] for an aiohttp session.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from pypromptr.sources.text import TextPrompts

if TYPE_CHECKING:
    import aiohttp
    import httpx


def _httpx_client() -> httpx.Client:
    try:
        import httpx
    except ImportError as e:
        raise ImportError("Install HTTP support with: pip install pypromptr[http]") from e
    return httpx.Client()


def _check_session(session: Any) -> None:
    try:
        import aiohttp
    except ImportError as e:
        raise ImportError("Install async HTTP support with: pip install pypromptr[http-async]") from e
    if not isinstance(session, aiohttp.ClientSession):
        raise TypeError(
            f"async_client must be an aiohttp.ClientSession, not {type(session).__name__}. "
            "httpx.AsyncClient is not supported: see docs/source_http.md#async."
        )


@dataclass
class HttpPrompt:
    """Configuration for a single HTTP-backed prompt."""

    url: str
    method: str = "GET"
    headers: dict[str, str] = field(default_factory=dict)
    timeout: float = 5.0


class HttpPrompts(TextPrompts):
    """Prompts fetched on demand from pre-configured HTTP endpoints (lazy).

    A 404 response is a missing key. ``client`` is an ``httpx.Client`` used by
    ``get_prompt`` (and, in a thread, by ``aget_prompt`` when there is no async
    client). ``async_client`` is an ``aiohttp.ClientSession`` that ``aget_prompt``
    awaits directly on the event loop; the caller opens and closes it. Pass
    either or both. With neither, an ``httpx.Client`` is created. With only
    ``async_client``, ``get_prompt`` raises TypeError: use ``aget_prompt``.
    """

    def __init__(
        self,
        mapping: dict[str, HttpPrompt],
        *,
        client: httpx.Client | None = None,
        async_client: aiohttp.ClientSession | None = None,
        metadata_model: type[BaseModel] | None = None,
    ) -> None:
        super().__init__(metadata_model=metadata_model)
        self._mapping = dict(mapping)
        if async_client is not None:
            _check_session(async_client)
        elif client is None:
            client = _httpx_client()
        self._client = client
        self._async_client = async_client

    def keys(self) -> list[str]:
        return list(self._mapping)

    def read(self, key: str) -> str:
        endpoint = self._mapping[key]
        if self._client is None:
            raise TypeError("HttpPrompts has only an async_client; use aget_prompt().")
        response = self._client.request(
            endpoint.method, endpoint.url, headers=endpoint.headers, timeout=endpoint.timeout
        )
        if response.status_code == 404:
            raise KeyError(key)
        response.raise_for_status()
        return response.text

    async def aread(self, key: str) -> str:
        if self._async_client is None:
            return await super().aread(key)
        from aiohttp import ClientTimeout

        endpoint = self._mapping[key]
        async with self._async_client.request(
            endpoint.method,
            endpoint.url,
            headers=endpoint.headers,
            timeout=ClientTimeout(total=endpoint.timeout),
        ) as response:
            if response.status == 404:
                raise KeyError(key)
            response.raise_for_status()
            return await response.text()
