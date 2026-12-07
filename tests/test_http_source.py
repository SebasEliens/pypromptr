"""Tests for HttpPrompts: a stand-in httpx.Client for the sync path, a real httpx.AsyncClient over MockTransport for the async one."""

import threading

import pytest

from pypromptr import PromptRegistry
from pypromptr.prompts import SimplePrompt
from pypromptr.sources.http import HttpPrompt, HttpPrompts


class HTTPStatusError(Exception):
    pass


class FakeResponse:
    def __init__(self, status_code: int, text: str = "") -> None:
        self.status_code = status_code
        self.text = text

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise HTTPStatusError(self.status_code)


class FakeClient:
    """Implements httpx.Client.request as HttpPrompts calls it."""

    def __init__(self, responses: dict[str, FakeResponse]) -> None:
        self._responses = responses
        self.requests: list[dict] = []

    def request(self, method, url, *, headers, timeout):
        self.requests.append({"method": method, "url": url, "headers": headers, "timeout": timeout})
        return self._responses.get(url, FakeResponse(404))


def test_keys_returns_mapping_keys_without_requests():
    client = FakeClient({})
    source = HttpPrompts({"greeting": HttpPrompt("https://x/greeting")}, client=client)
    assert source.keys() == ["greeting"]
    assert client.requests == []


def test_get_prompt_parses_response_body():
    url = "https://x/greeting"
    source = HttpPrompts({"greeting": HttpPrompt(url)}, client=FakeClient({url: FakeResponse(200, "---\ntitle: T\n---\nHi")}))
    prompt = source.get_prompt("greeting")
    assert isinstance(prompt, SimplePrompt)
    assert prompt.content == "Hi"
    assert prompt.metadata.model_extra["title"] == "T"


def test_unmapped_key_raises_key_error():
    with pytest.raises(KeyError):
        HttpPrompts({}, client=FakeClient({})).get_prompt("nonexistent")


def test_404_raises_key_error():
    source = HttpPrompts({"missing": HttpPrompt("https://x/missing")}, client=FakeClient({}))
    with pytest.raises(KeyError):
        source.get_prompt("missing")


def test_other_error_statuses_propagate():
    url = "https://x/broken"
    source = HttpPrompts({"broken": HttpPrompt(url)}, client=FakeClient({url: FakeResponse(500)}))
    with pytest.raises(HTTPStatusError):
        source.get_prompt("broken")


def test_sends_configured_method_headers_and_timeout():
    url = "https://x/secure"
    client = FakeClient({url: FakeResponse(200, "content")})
    source = HttpPrompts(
        {"secure": HttpPrompt(url, method="POST", headers={"X-Token": "abc"}, timeout=10.0)}, client=client
    )
    source.get_prompt("secure")
    assert client.requests == [{"method": "POST", "url": url, "headers": {"X-Token": "abc"}, "timeout": 10.0}]


# --- async: a real httpx.AsyncClient over a MockTransport ---


def async_client(seen_threads: list[int]):
    httpx = pytest.importorskip("httpx")

    async def handler(request):
        seen_threads.append(threading.get_ident())
        if request.url.path == "/greeting":
            return httpx.Response(200, text="Hi {{name}}")
        if request.url.path == "/broken":
            return httpx.Response(500)
        return httpx.Response(404)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


MAPPING = {name: HttpPrompt(f"https://x/{name}") for name in ("greeting", "missing", "broken")}


async def test_async_client_fetches_on_the_event_loop_thread():
    """With an async client, aget_prompt does native async I/O: no thread hop, no sync client."""
    seen: list[int] = []
    sync_client = FakeClient({})
    source = HttpPrompts(MAPPING, client=sync_client, async_client=async_client(seen))
    rendered = await PromptRegistry(source).aget("greeting", name="Ann")
    assert rendered.content == "Hi Ann"
    assert seen == [threading.get_ident()]
    assert sync_client.requests == []


async def test_async_client_404_raises_key_error_and_other_errors_propagate():
    import httpx

    source = HttpPrompts(MAPPING, async_client=async_client([]))
    with pytest.raises(KeyError):
        await source.aget_prompt("missing")
    with pytest.raises(KeyError):
        await source.aget_prompt("unmapped")
    with pytest.raises(httpx.HTTPStatusError):
        await source.aget_prompt("broken")


def test_get_prompt_with_only_an_async_client_raises_type_error():
    source = HttpPrompts(MAPPING, async_client=async_client([]))
    assert source.keys() == ["greeting", "missing", "broken"]
    with pytest.raises(TypeError, match="aget_prompt"):
        source.get_prompt("greeting")


async def test_sync_client_alone_serves_aget_prompt_from_a_thread():
    url = "https://x/greeting"
    client = FakeClient({url: FakeResponse(200, "Hi")})
    source = HttpPrompts({"greeting": HttpPrompt(url)}, client=client)
    assert (await source.aget_prompt("greeting")).content == "Hi"
    assert len(client.requests) == 1
