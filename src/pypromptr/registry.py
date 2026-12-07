"""PromptRegistry and PromptSource: registry API and InMemoryPrompts."""
from __future__ import annotations
import asyncio
from collections.abc import Iterable
from typing import Protocol, runtime_checkable

from pypromptr.prompts import MessagesPrompt, RenderedPrompt, SimplePrompt

PromptLike = SimplePrompt | MessagesPrompt


class PromptSource(Protocol):
    """Protocol for prompt backends. Only get_prompt is required.

    get_prompt must raise ``KeyError(key)`` when the key does not exist in
    this source. The registry catches KeyError to fall through to the next
    source in the chain. Raising any other exception for a missing key
    (e.g. FileNotFoundError, ValueError) will break the chain and propagate
    to the caller, so convert those to KeyError inside your implementation.
    Other errors (network failures, parse errors, etc.) may propagate freely.

    A source can also implement the optional capabilities ``KeyedPromptSource``
    (``keys()``), ``AsyncKeyedPromptSource`` (``akeys()``) and
    ``AsyncPromptSource`` (``aget_prompt()``).
    """

    def get_prompt(self, key: str) -> PromptLike: ...


@runtime_checkable
class KeyedPromptSource(Protocol):
    """Optional capability: enumerate keys without loading prompt bodies.

    Sources without keys() still resolve; they contribute nothing to
    ``PromptRegistry.keys()``. Read keys through ``source_keys()``.
    """

    def keys(self) -> list[str]: ...


@runtime_checkable
class AsyncPromptSource(Protocol):
    """Optional capability: native async fetch (aiohttp, asyncpg, ...).

    When present, async resolution awaits it instead of running get_prompt in
    a thread. The same KeyError contract applies.
    """

    async def aget_prompt(self, key: str) -> PromptLike: ...


@runtime_checkable
class AsyncKeyedPromptSource(Protocol):
    """Optional capability: enumerate keys with native async I/O.

    When present, async key listing awaits it instead of running keys() in a
    thread. Read keys through ``asource_keys()``.
    """

    async def akeys(self) -> list[str]: ...


def source_keys(source: PromptSource) -> list[str]:
    """Return source's keys, or [] when it cannot enumerate them."""
    return list(source.keys()) if isinstance(source, KeyedPromptSource) else []


async def asource_keys(source: PromptSource) -> list[str]:
    """Async source_keys: await native akeys(), else run keys() in a thread, else []."""
    if isinstance(source, AsyncKeyedPromptSource):
        return list(await source.akeys())
    if isinstance(source, KeyedPromptSource):
        return await asyncio.to_thread(source_keys, source)
    return []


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
    if isinstance(source, AsyncPromptSource):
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
        self._sources = list(sources)
        self._keys: list[str] | None = None
        if validate_at_init:
            for key in self.keys():
                self.get_prompt(key)

    def keys(self) -> list[str]:
        """Return the sorted union of keys across all sources.

        Sources are asked on the first call only; the result is cached for the
        registry's lifetime.
        """
        if self._keys is None:
            self._keys = sorted(set().union(*(source_keys(s) for s in self._sources)))
        return list(self._keys)

    async def akeys(self) -> list[str]:
        """Async keys(): lists sources concurrently without blocking the event loop.

        Shares keys()'s cache: whichever runs first fills it.
        """
        if self._keys is None:
            per_source = await asyncio.gather(*(asource_keys(s) for s in self._sources))
            self._keys = sorted(set().union(*per_source))
        return list(self._keys)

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
