"""Tests for TextPrompts: every text-backed source (file, S3, Git, HTTP) parses prompts this way."""

import pytest
from pydantic import BaseModel, ValidationError

from pypromptr import PromptRegistry
from pypromptr.prompts import MessagesPrompt, SimplePrompt
from pypromptr.sources.text import InMemoryTextPrompts

FRONTMATTER_TEXT = "---\ntitle: Greeting\n---\nHello {{name}}!\n"
MESSAGES_TEXT = "## system\nYou are helpful.\n\n## user\nHello\n"


def test_keys_lists_stored_keys():
    source = InMemoryTextPrompts({"greeting": "Hi", "farewell": "Bye"})
    assert set(source.keys()) == {"greeting", "farewell"}


def test_plain_text_becomes_simple_prompt():
    prompt = InMemoryTextPrompts({"greeting": "Hello!"}).get_prompt("greeting")
    assert isinstance(prompt, SimplePrompt)
    assert prompt.content == "Hello!"


def test_frontmatter_becomes_metadata():
    prompt = InMemoryTextPrompts({"fm": FRONTMATTER_TEXT}).get_prompt("fm")
    assert prompt.content == "Hello {{name}}!"
    assert prompt.metadata.model_extra["title"] == "Greeting"


def test_role_sections_become_messages():
    prompt = InMemoryTextPrompts({"chat": MESSAGES_TEXT}).get_prompt("chat")
    assert isinstance(prompt, MessagesPrompt)
    assert prompt.messages == [
        {"role": "system", "content": "You are helpful."},
        {"role": "user", "content": "Hello"},
    ]


def test_metadata_model_validates_frontmatter():
    class Meta(BaseModel):
        title: str

    source = InMemoryTextPrompts({"ok": FRONTMATTER_TEXT, "bad": "---\nother: 1\n---\nBody"}, metadata_model=Meta)
    assert source.get_prompt("ok").metadata.title == "Greeting"
    with pytest.raises(ValidationError):
        source.get_prompt("bad")


def test_unknown_key_raises_key_error():
    with pytest.raises(KeyError):
        InMemoryTextPrompts({}).get_prompt("missing")


def test_renders_through_registry():
    registry = PromptRegistry(InMemoryTextPrompts({"fm": FRONTMATTER_TEXT}))
    assert registry.get("fm", name="Ann").content == "Hello Ann!"


async def test_aget_prompt_parses_like_get_prompt():
    source = InMemoryTextPrompts({"fm": FRONTMATTER_TEXT, "chat": MESSAGES_TEXT})
    assert await source.aget_prompt("fm") == source.get_prompt("fm")
    assert await source.aget_prompt("chat") == source.get_prompt("chat")
    with pytest.raises(KeyError):
        await source.aget_prompt("missing")


async def test_overridden_aread_is_the_async_path():
    """A store built on an async client overrides aread; aget_prompt never calls read."""

    class AsyncStore(InMemoryTextPrompts):
        def read(self, key: str) -> str:
            raise AssertionError("sync read must not run")

        async def aread(self, key: str) -> str:
            return self._texts[key]

    registry = PromptRegistry(AsyncStore({"fm": FRONTMATTER_TEXT}))
    assert (await registry.aget("fm", name="Ann")).content == "Hello Ann!"
