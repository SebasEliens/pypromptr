"""Tests for prompt types. User-perspective: create prompts and render them."""

from pydantic import BaseModel

from pypromptr.prompts import (
    MessagesPrompt,
    PromptMetadata,
    RenderedPrompt,
    SimplePrompt,
)


class MinimalMetadata(BaseModel):
    """Minimal metadata for tests."""

    pass


def test_simple_prompt_render_returns_same_content():
    """I have a static prompt with content; when I render it, I get the same content back."""
    prompt = SimplePrompt(metadata=MinimalMetadata(), content="Hello")
    result = prompt.render()
    assert isinstance(result, RenderedPrompt)
    assert result.content == "Hello"
    assert result.metadata == prompt.metadata


def test_simple_prompt_render_substitutes_variables():
    """I have a prompt with placeholders; when I render it with variables, I get the final string."""
    prompt = SimplePrompt(
        metadata=MinimalMetadata(), content="Hello, {{name}}!"
    )
    result = prompt.render(name="Alice")
    assert result.content == "Hello, Alice!"


def test_messages_prompt_render_returns_same_messages():
    """I have a prompt made of multiple role/content blocks; when I render it, I get those same messages back."""
    messages = [
        {"role": "user", "content": "Hi"},
        {"role": "assistant", "content": "Hi there"},
    ]
    prompt = MessagesPrompt(metadata=MinimalMetadata(), messages=messages)
    result = prompt.render()
    assert result.messages == messages


def test_messages_prompt_render_substitutes_variables():
    """I have a multi-message prompt with placeholders; when I render it with variables, I get the final messages."""
    messages = [{"role": "user", "content": "Hello, {{name}}"}]
    prompt = MessagesPrompt(
        metadata=MinimalMetadata(), messages=messages
    )
    result = prompt.render(name="Alice")
    assert result.messages == [{"role": "user", "content": "Hello, Alice"}]


def test_metadata_is_optional_and_accepts_a_dict():
    """I can omit metadata or pass a plain dict; either way the prompt has usable PromptMetadata."""
    assert SimplePrompt(content="Hi").metadata == PromptMetadata()
    prompt = SimplePrompt(content="Hi", metadata={"title": "Greeting"})
    assert prompt.metadata.title == "Greeting"
    assert prompt.render().metadata.title == "Greeting"
    assert MessagesPrompt(messages=[], metadata={"v": 2}).metadata.v == 2
