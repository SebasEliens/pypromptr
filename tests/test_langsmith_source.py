"""Tests for LangSmithPrompts against a stand-in langsmith client (no network required)."""

from __future__ import annotations

import pytest

from pypromptr import PromptRegistry, SimplePrompt
from pypromptr.prompts import MessagesPrompt
from pypromptr.sources.langsmith import LangSmithPrompts, _langchain_to_mustache


class FakeClient:
    """Implements langsmith.Client.pull_prompt as LangSmithPrompts calls it."""

    def __init__(self, prompts: dict[str, object]) -> None:
        self._prompts = prompts
        self.pulled: list[str] = []

    def pull_prompt(self, identifier: str) -> object:
        self.pulled.append(identifier)
        return self._prompts[identifier]


@pytest.fixture
def lc():
    return pytest.importorskip("langchain_core.prompts")


# ---------------------------------------------------------------------------
# _langchain_to_mustache conversion
# ---------------------------------------------------------------------------


def test_converts_single_brace_variable():
    assert _langchain_to_mustache("Hello {name}!") == "Hello {{name}}!"


def test_converts_multiple_variables():
    assert _langchain_to_mustache("{greeting}, {name}!") == "{{greeting}}, {{name}}!"


def test_preserves_literal_escaped_braces():
    """LangChain {{ / }} are literal braces — they should become { / } in output."""
    assert _langchain_to_mustache("Price: {{price}}") == "Price: {price}"


def test_no_variables_unchanged():
    assert _langchain_to_mustache("Hello world!") == "Hello world!"


def test_mixed_variables_and_literals():
    assert _langchain_to_mustache("{{literal}} and {var}") == "{literal} and {{var}}"


# ---------------------------------------------------------------------------
# LangSmithPrompts
# ---------------------------------------------------------------------------


def test_keys_returns_mapping_keys_without_pulling():
    client = FakeClient({})
    source = LangSmithPrompts({"welcome": "myorg/welcome", "system": "myorg/system"}, client=client)
    assert set(source.keys()) == {"welcome", "system"}
    assert client.pulled == []


def test_unmapped_key_raises_key_error():
    client = FakeClient({})
    with pytest.raises(KeyError):
        LangSmithPrompts({"welcome": "myorg/welcome"}, client=client).get_prompt("missing")
    assert client.pulled == []


def test_langsmith_not_found_raises_key_error_and_other_errors_propagate():
    """Only LangSmith's own not-found error means a missing key; a 404 from elsewhere is a real failure."""
    utils = pytest.importorskip("langsmith.utils")

    class RaisingClient:
        error: Exception

        def pull_prompt(self, identifier):
            raise self.error

    client = RaisingClient()
    source = LangSmithPrompts({"welcome": "myorg/welcome"}, client=client)

    client.error = utils.LangSmithNotFoundError("Resource not found")
    with pytest.raises(KeyError):
        source.get_prompt("welcome")

    client.error = RuntimeError("404 Not Found from proxy")
    with pytest.raises(RuntimeError):
        source.get_prompt("welcome")


def test_prompt_template_becomes_simple_prompt(lc):
    client = FakeClient({"myorg/welcome": lc.PromptTemplate.from_template("Hello {name}!")})
    source = LangSmithPrompts({"welcome": "myorg/welcome"}, client=client)
    prompt = source.get_prompt("welcome")
    assert isinstance(prompt, SimplePrompt)
    assert prompt.content == "Hello {{name}}!"
    assert client.pulled == ["myorg/welcome"]


def test_prompt_template_renders_through_registry(lc):
    client = FakeClient({"myorg/welcome": lc.PromptTemplate.from_template("Hello {name}!")})
    registry = PromptRegistry(LangSmithPrompts({"welcome": "myorg/welcome"}, client=client))
    assert registry.get("welcome", name="Alice").content == "Hello Alice!"


def test_chat_prompt_template_becomes_messages_prompt(lc):
    chat = lc.ChatPromptTemplate.from_messages(
        [("system", "You are helpful."), ("human", "Tell me about {topic}."), ("ai", "Sure.")]
    )
    source = LangSmithPrompts({"chat": "myorg/chat"}, client=FakeClient({"myorg/chat": chat}))
    prompt = source.get_prompt("chat")
    assert isinstance(prompt, MessagesPrompt)
    assert prompt.messages == [
        {"role": "system", "content": "You are helpful."},
        {"role": "user", "content": "Tell me about {{topic}}."},
        {"role": "assistant", "content": "Sure."},
    ]


def test_chat_prompt_with_literal_and_custom_role_messages(lc):
    messages = pytest.importorskip("langchain_core.messages")
    chat = lc.ChatPromptTemplate.from_messages(
        [
            messages.SystemMessage(content="Be brief."),
            messages.AIMessage(content="Hello."),
            lc.ChatMessagePromptTemplate.from_template("Note {x}", role="developer"),
        ]
    )
    source = LangSmithPrompts({"chat": "myorg/chat"}, client=FakeClient({"myorg/chat": chat}))
    assert [m["role"] for m in source.get_prompt("chat").messages] == ["system", "assistant", "developer"]


@pytest.mark.xfail(strict=True, reason="literal messages are converted as if they were templates")
def test_literal_messages_keep_their_text_verbatim(lc):
    messages = pytest.importorskip("langchain_core.messages")
    chat = lc.ChatPromptTemplate.from_messages(
        [
            messages.SystemMessage(content='Reply as JSON: {"answer": "..."} or {x}, {{y}}'),
            ("human", "Ask about {topic}."),
        ]
    )
    registry = PromptRegistry(LangSmithPrompts({"chat": "myorg/chat"}, client=FakeClient({"myorg/chat": chat})))
    assert registry.get("chat", topic="git", x="X").messages == [
        {"role": "system", "content": 'Reply as JSON: {"answer": "..."} or {x}, {{y}}'},
        {"role": "user", "content": "Ask about git."},
    ]


def test_unsupported_chat_message_raises_type_error(lc):
    chat = lc.ChatPromptTemplate.from_messages([("system", "Hi"), lc.MessagesPlaceholder("history")])
    source = LangSmithPrompts({"chat": "myorg/chat"}, client=FakeClient({"myorg/chat": chat}))
    with pytest.raises(TypeError):
        source.get_prompt("chat")


def test_unsupported_prompt_type_raises_type_error(lc):
    source = LangSmithPrompts({"odd": "myorg/odd"}, client=FakeClient({"myorg/odd": object()}))
    with pytest.raises(TypeError):
        source.get_prompt("odd")
