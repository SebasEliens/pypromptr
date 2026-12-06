"""Module-level default registry: register_prompt, register_prompt_source, get_prompt, get, aget_prompt, aget, clear."""

import threading

from pypromptr.prompts import RenderedPrompt
from pypromptr.registry import InMemoryPrompts, PromptLike, PromptSource, aresolve, resolve


class _DefaultRegistry:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sources: list[PromptSource] = []  # index 0 = highest priority
        self._overrides: dict[str, PromptLike] = {}

    def register_prompt(self, key: str, prompt: PromptLike) -> None:
        with self._lock:
            self._overrides[key] = prompt

    def register_prompt_source(self, source: PromptSource) -> None:
        # Prepend so last-registered has highest priority. Never calls source.keys() — stays lazy.
        with self._lock:
            self._sources.insert(0, source)

    def _snapshot(self) -> list[PromptSource]:
        # Copy under the lock, resolve outside it: never hold the lock during source I/O.
        with self._lock:
            return [InMemoryPrompts(self._overrides), *self._sources]

    def get_prompt(self, key: str) -> PromptLike:
        return resolve(self._snapshot(), key)

    def get(self, key: str, **kwargs: object) -> RenderedPrompt:
        return self.get_prompt(key).render(**kwargs)

    async def aget_prompt(self, key: str) -> PromptLike:
        return await aresolve(self._snapshot(), key)

    async def aget(self, key: str, **kwargs: object) -> RenderedPrompt:
        return (await self.aget_prompt(key)).render(**kwargs)

    def clear(self) -> None:
        with self._lock:
            self._sources.clear()
            self._overrides.clear()


_registry = _DefaultRegistry()
