"""Tests for HttpPrompts against a stand-in for an httpx.Client (no httpx or network required)."""

import pytest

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
