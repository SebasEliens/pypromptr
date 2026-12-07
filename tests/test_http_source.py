"""Tests for HttpPrompts: a stand-in httpx.Client for the sync path, a real aiohttp session against an in-process aiohttp.web server for the async one."""

import asyncio
import subprocess
import sys
import time

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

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


# --- async: a real aiohttp.ClientSession against an in-process aiohttp.web server ---


async def _greeting(request: web.Request) -> web.Response:
    return web.Response(text="Hi {{name}}")


async def _echo(request: web.Request) -> web.Response:
    return web.Response(text=f"{request.method} {request.headers.get('X-Token')}")


async def _slow(request: web.Request) -> web.Response:
    await asyncio.sleep(0.2)
    return web.Response(text="slow")


async def _broken(request: web.Request) -> web.Response:
    return web.Response(status=500)


@pytest.fixture
async def server():
    app = web.Application()
    app.router.add_get("/greeting", _greeting)
    app.router.add_route("*", "/echo", _echo)
    app.router.add_get("/slow", _slow)
    app.router.add_get("/broken", _broken)
    async with TestServer(app) as server:
        yield server


@pytest.fixture
async def session():
    async with aiohttp.ClientSession() as session:
        yield session


def http_mapping(server: TestServer, **extra: HttpPrompt) -> dict[str, HttpPrompt]:
    base = {name: HttpPrompt(str(server.make_url(f"/{name}"))) for name in ("greeting", "missing", "broken", "slow")}
    return base | extra


async def test_session_fetches_and_renders_without_the_sync_client(server, session):
    sync_client = FakeClient({})
    source = HttpPrompts(http_mapping(server), client=sync_client, async_client=session)
    rendered = await PromptRegistry(source).aget("greeting", name="Ann")
    assert rendered.content == "Hi Ann"
    assert sync_client.requests == []


async def test_session_404_and_unmapped_raise_key_error_and_other_errors_propagate(server, session):
    source = HttpPrompts(http_mapping(server), async_client=session)
    with pytest.raises(KeyError):
        await source.aget_prompt("missing")
    with pytest.raises(KeyError):
        await source.aget_prompt("unmapped")
    with pytest.raises(aiohttp.ClientResponseError) as info:
        await source.aget_prompt("broken")
    assert info.value.status == 500


async def test_session_sends_configured_method_and_headers(server, session):
    url = str(server.make_url("/echo"))
    source = HttpPrompts({"echo": HttpPrompt(url, method="POST", headers={"X-Token": "abc"})}, async_client=session)
    assert (await source.aget_prompt("echo")).content == "POST abc"


async def test_session_honors_the_per_prompt_timeout(server, session):
    url = str(server.make_url("/slow"))
    source = HttpPrompts({"slow": HttpPrompt(url, timeout=0.05)}, async_client=session)
    with pytest.raises(TimeoutError):
        await source.aget_prompt("slow")


async def test_session_fetch_leaves_the_event_loop_free(server, session):
    """While aget_prompt waits 200 ms on the server, a 1 ms ticker keeps running."""
    source = HttpPrompts(http_mapping(server), async_client=session)
    gaps: list[float] = []
    fetch = asyncio.create_task(source.aget_prompt("slow"))
    while not fetch.done():
        start = time.perf_counter()
        await asyncio.sleep(0.001)
        gaps.append(time.perf_counter() - start)
    assert (await fetch).content == "slow"
    assert len(gaps) >= 20
    assert max(gaps) < 0.1


async def test_get_prompt_with_only_a_session_raises_type_error(server, session):
    source = HttpPrompts(http_mapping(server), async_client=session)
    assert source.keys() == ["greeting", "missing", "broken", "slow"]
    with pytest.raises(TypeError, match="aget_prompt"):
        source.get_prompt("greeting")


async def test_httpx_async_client_is_rejected():
    import httpx

    async with httpx.AsyncClient() as client:
        with pytest.raises(TypeError, match="aiohttp.ClientSession"):
            HttpPrompts({}, async_client=client)


def test_importing_pypromptr_does_not_import_aiohttp():
    code = "import sys, pypromptr, pypromptr.sources.http; assert 'aiohttp' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True)


async def test_sync_client_alone_serves_aget_prompt_from_a_thread():
    url = "https://x/greeting"
    client = FakeClient({url: FakeResponse(200, "Hi")})
    source = HttpPrompts({"greeting": HttpPrompt(url)}, client=client)
    assert (await source.aget_prompt("greeting")).content == "Hi"
    assert len(client.requests) == 1
