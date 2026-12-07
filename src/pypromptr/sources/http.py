"""HttpPrompts: PromptSource that fetches prompts from HTTP endpoints. Requires pip install pypromptr[http]."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from pypromptr.sources.text import TextPrompts


def _httpx_client() -> Any:
    try:
        import httpx
    except ImportError as e:
        raise ImportError("Install HTTP support with: pip install pypromptr[http]") from e
    return httpx.Client()


@dataclass
class HttpPrompt:
    """Configuration for a single HTTP-backed prompt."""

    url: str
    method: str = "GET"
    headers: dict[str, str] = field(default_factory=dict)
    timeout: float = 5.0


class HttpPrompts(TextPrompts):
    """Prompts fetched on demand from pre-configured HTTP endpoints (lazy).

    A 404 response is a missing key. Pass ``client`` to reuse an existing
    ``httpx.Client``; otherwise one is created.
    """

    def __init__(
        self,
        mapping: dict[str, HttpPrompt],
        *,
        client: Any = None,
        metadata_model: type[BaseModel] | None = None,
    ) -> None:
        super().__init__(metadata_model=metadata_model)
        self._mapping = dict(mapping)
        self._client = client if client is not None else _httpx_client()

    def keys(self) -> list[str]:
        return list(self._mapping)

    def read(self, key: str) -> str:
        endpoint = self._mapping[key]
        response = self._client.request(
            endpoint.method, endpoint.url, headers=endpoint.headers, timeout=endpoint.timeout
        )
        if response.status_code == 404:
            raise KeyError(key)
        response.raise_for_status()
        return response.text
