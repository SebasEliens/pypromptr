"""pypromptr: prompt registry with swappable backends."""

from pypromptr.prompts import (
    Message,
    MessagesPrompt,
    PromptMetadata,
    RenderedPrompt,
    SimplePrompt,
)
from pypromptr.sources.callable import CallablePromptSource
from pypromptr.sources.file import FilePromptMetadata, FilePrompts
from pypromptr.sources.text import InMemoryTextPrompts, TextPrompts
from pypromptr.registry import (
    AsyncKeyedPromptSource,
    AsyncPromptSource,
    InMemoryPrompts,
    KeyedPromptSource,
    PromptLike,
    PromptRegistry,
    PromptSource,
    asource_keys,
    source_keys,
)
from pypromptr.cache import CachedPromptSource
from pypromptr._default_registry import _registry


def register_prompt(key: str, prompt: PromptLike) -> None:
    """Register a single prompt in the default registry. Overrides any source for the same key."""
    _registry.register_prompt(key, prompt)


def register_prompt_source(source: PromptSource) -> None:
    """Register a prompt source in the default registry. Last registered has highest priority."""
    _registry.register_prompt_source(source)


def get_prompt(key: str) -> PromptLike:
    """Return the prompt for key from the default registry. Raises KeyError if not found."""
    return _registry.get_prompt(key)


def get(key: str, **kwargs: object) -> RenderedPrompt:
    """Return the prompt for key rendered with the given template variables."""
    return _registry.get(key, **kwargs)


async def aget_prompt(key: str) -> PromptLike:
    """Async version of get_prompt; awaits native async sources, runs sync ones in a thread pool."""
    return await _registry.aget_prompt(key)


async def aget(key: str, **kwargs: object) -> RenderedPrompt:
    """Async version of get; awaits native async sources, runs sync ones in a thread pool."""
    return await _registry.aget(key, **kwargs)


def clear() -> None:
    """Remove all prompts and sources from the default registry. Useful in tests."""
    _registry.clear()


__all__ = [
    "AsyncKeyedPromptSource",
    "AsyncPromptSource",
    "CachedPromptSource",
    "CallablePromptSource",
    "FilePromptMetadata",
    "FilePrompts",
    "InMemoryPrompts",
    "InMemoryTextPrompts",
    "KeyedPromptSource",
    "Message",
    "MessagesPrompt",
    "PromptLike",
    "PromptMetadata",
    "PromptRegistry",
    "PromptSource",
    "RenderedPrompt",
    "SimplePrompt",
    "TextPrompts",
    "asource_keys",
    "source_keys",
    # default registry
    "aget",
    "aget_prompt",
    "clear",
    "get",
    "get_prompt",
    "register_prompt",
    "register_prompt_source",
]
