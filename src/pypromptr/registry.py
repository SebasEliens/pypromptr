"""PromptRegistry and PromptSource: registry API and InMemoryPrompts."""
from __future__ import annotations
import asyncio
from collections.abc import Iterable
from typing import Protocol

from pypromptr.prompts import MessagesPrompt, RenderedPrompt, SimplePrompt

PromptLike = SimplePrompt | MessagesPrompt


class PromptSource(Protocol):
    """Protocol for prompt backends. Only get_prompt is required.

    KeyError contract
    -----------------
    get_prompt must raise ``KeyError(key)`` when the key does not exist in
    this source. The registry catches KeyError to fall through to the next
    source in the chain. Raising any other exception for a missing key
    (e.g. FileNotFoundError, ValueError) will break the chain and propagate
    to the caller — convert those to KeyError inside your implementation.
    Other errors (network failures, parse errors, etc.) may propagate freely.

    Optional: keys() -> list[str]
    ------------------------------
    Implement keys() to support key enumeration. When present, PromptRegistry
    uses it to build the known key set at init and to support validate_at_init.
    Sources without keys() are skipped for enumeration but still participate
    fully in resolution.

    Optional: aget_prompt(key: str) -> PromptLike  (async)
    -------------------------------------------------------
    Implement aget_prompt for native async I/O (aiohttp, asyncpg, etc.).
    When present, PromptRegistry.aget_prompt awaits it directly instead of
    wrapping get_prompt in a thread pool. The same KeyError contract applies.
    """

    def get_prompt(self, key: str) -> PromptLike: ...


class InMemoryPrompts:
    """PromptSource that holds a dict of key -> prompt; no I/O."""

    def __init__(self, mapping: dict[str, PromptLike]) -> None:
        self._prompts = dict(mapping)

    def keys(self) -> list[str]:
        return list(self._prompts.keys())

    def get_prompt(self, key: str) -> PromptLike:
        if key not in self._prompts:
            raise KeyError(key)
        return self._prompts[key]


async def afetch(source: PromptSource, key: str) -> PromptLike:
    """Fetch key from one source: await its native aget_prompt, else run get_prompt in a thread."""
    if hasattr(source, "aget_prompt"):
        return await source.aget_prompt(key)
    return await asyncio.to_thread(source.get_prompt, key)


def resolve(sources: Iterable[PromptSource], key: str) -> PromptLike:
    """Return key from the first source that has it. Raises KeyError if none does."""
    for source in sources:
        try:
            return source.get_prompt(key)
        except KeyError:
            continue
    raise KeyError(key)


async def aresolve(sources: Iterable[PromptSource], key: str) -> PromptLike:
    """Async resolve; uses each source's native aget_prompt when it has one."""
    for source in sources:
        try:
            return await afetch(source, key)
        except KeyError:
            continue
    raise KeyError(key)


class PromptRegistry:
    """Registry that resolves prompts from one or more sources tried in order (first wins)."""

    def __init__(
        self,
        *sources: PromptSource,
        validate_at_init: bool = False,
    ) -> None:
        # Note: __init__ calls source.keys() synchronously for each source. For remote sources
        # (e.g. LangFuse) inside an async context, construct via:
        #   registry = await asyncio.to_thread(PromptRegistry, source)
        self._sources = list(sources)
        self._key_set = sorted(
            set().union(*(set(s.keys()) for s in sources if hasattr(s, "keys")))
        )
        if validate_at_init:
            for key in self._key_set:
                self.get_prompt(key)

    def keys(self) -> list[str]:
        """Return the union of keys across all sources (built at init)."""
        return self._key_set

    def __add__(self, other: PromptRegistry) -> PromptRegistry:
        """Combine two registries; sources are merged and tried in order (self first)."""
        return PromptRegistry(*self._sources, *other._sources)

    def get_prompt(self, key: str) -> PromptLike:
        return resolve(self._sources, key)

    def get(self, key: str, **kwargs: object) -> RenderedPrompt:
        """Return the prompt for key, rendered with the given template variables."""
        return self.get_prompt(key).render(**kwargs)

    async def aget_prompt(self, key: str) -> PromptLike:
        """Resolve key across sources using native async where available.

        Sources that implement aget_prompt are awaited directly. Sources
        without it have their get_prompt run in a thread pool.
        """
        return await aresolve(self._sources, key)

    async def aget(self, key: str, **kwargs: object) -> RenderedPrompt:
        """Async version of get."""
        return (await self.aget_prompt(key)).render(**kwargs)
