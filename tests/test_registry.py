"""Tests for PromptRegistry and InMemoryPrompts. User-perspective: get prompts by key."""

import asyncio
import time

import pytest
from pydantic import BaseModel

from pypromptr import (
    InMemoryPrompts,
    PromptLike,
    PromptRegistry,
    RenderedPrompt,
    SimplePrompt,
    TextPrompts,
)


class MinimalMetadata(BaseModel):
    pass


def test_registry_keys_returns_union_of_all_sources():
    """I can list all keys from a registry without loading prompt bodies; keys from all sources are combined."""
    source_a = InMemoryPrompts({
        "a": SimplePrompt(metadata=MinimalMetadata(), content=""),
        "b": SimplePrompt(metadata=MinimalMetadata(), content=""),
    })
    source_b = InMemoryPrompts({
        "c": SimplePrompt(metadata=MinimalMetadata(), content=""),
    })
    registry = PromptRegistry(source_a, source_b)
    assert set(registry.keys()) == {"a", "b", "c"}


def test_registry_from_in_memory_returns_prompt_by_key():
    """I build a registry from an in-memory mapping; when I ask for a key, I get that prompt."""
    welcome = SimplePrompt(metadata=MinimalMetadata(), content="Hello")
    source = InMemoryPrompts({"welcome": welcome})
    registry = PromptRegistry(source)
    prompt = registry.get_prompt("welcome")
    assert prompt is welcome
    assert prompt.content == "Hello"


def test_registry_get_renders_prompt_with_variables():
    """I ask the registry for a key with template variables; I get the rendered prompt."""
    greeting = SimplePrompt(
        metadata=MinimalMetadata(), content="Hello, {{name}}!"
    )
    registry = PromptRegistry(InMemoryPrompts({"greeting": greeting}))
    rendered = registry.get("greeting", name="Alice")
    assert isinstance(rendered, RenderedPrompt)
    assert rendered.content == "Hello, Alice!"


def test_registry_falls_through_to_next_source_when_key_missing():
    """When a key is missing in the first source, the next source is tried."""
    only_in_first = SimplePrompt(metadata=MinimalMetadata(), content="From first")
    only_in_second = SimplePrompt(metadata=MinimalMetadata(), content="From second")
    first = InMemoryPrompts({"a": only_in_first})
    second = InMemoryPrompts({"b": only_in_second})
    registry = PromptRegistry(first, second)
    assert registry.get_prompt("a") is only_in_first
    assert registry.get_prompt("b") is only_in_second


def test_registry_raises_key_error_when_key_missing_in_all_sources():
    """When a key is in none of the sources, KeyError is raised."""
    source_a = InMemoryPrompts({"a": SimplePrompt(metadata=MinimalMetadata(), content="")})
    source_b = InMemoryPrompts({"b": SimplePrompt(metadata=MinimalMetadata(), content="")})
    registry = PromptRegistry(source_a, source_b)
    with pytest.raises(KeyError, match="c"):
        registry.get_prompt("c")


def test_combined_registry_resolves_first_then_second():
    """I combine two registries with +; keys resolve from the first, then the second (first-wins)."""
    prompt_a = SimplePrompt(metadata=MinimalMetadata(), content="From first")
    prompt_b = SimplePrompt(metadata=MinimalMetadata(), content="From second")
    first = PromptRegistry(InMemoryPrompts({"a": prompt_a}))
    second = PromptRegistry(InMemoryPrompts({"b": prompt_b}))
    combined = first + second
    assert combined.get_prompt("a") is prompt_a
    assert combined.get_prompt("b") is prompt_b


def test_combined_registry_first_wins_on_overlapping_key():
    """When both registries have the same key, the first registry wins."""
    prompt_first = SimplePrompt(metadata=MinimalMetadata(), content="First wins")
    prompt_second = SimplePrompt(metadata=MinimalMetadata(), content="Second")
    first = PromptRegistry(InMemoryPrompts({"shared": prompt_first}))
    second = PromptRegistry(InMemoryPrompts({"shared": prompt_second}))
    combined = first + second
    assert combined.get_prompt("shared") is prompt_first


def test_registry_three_sources_tried_in_order():
    """With three sources, resolution falls through each in order until found."""
    prompt_c = SimplePrompt(metadata=MinimalMetadata(), content="From third")
    registry = PromptRegistry(
        InMemoryPrompts({"a": SimplePrompt(metadata=MinimalMetadata(), content="")}),
        InMemoryPrompts({"b": SimplePrompt(metadata=MinimalMetadata(), content="")}),
        InMemoryPrompts({"c": prompt_c}),
    )
    assert registry.get_prompt("c") is prompt_c


def test_registry_source_without_keys_still_resolves():
    """A source without keys() participates in resolution but contributes nothing to registry.keys()."""
    prompt = SimplePrompt(metadata=MinimalMetadata(), content="From keyless")

    class KeylessSource:
        def get_prompt(self, key: str) -> PromptLike:
            if key == "x":
                return prompt
            raise KeyError(key)

    registry = PromptRegistry(KeylessSource())
    assert registry.get_prompt("x") is prompt
    assert registry.keys() == []


def test_registry_mixed_enumerable_and_keyless_sources():
    """Keys from enumerable sources are listed; keyless sources still resolve."""
    prompt_a = SimplePrompt(metadata=MinimalMetadata(), content="A")
    prompt_b = SimplePrompt(metadata=MinimalMetadata(), content="B")

    class KeylessSource:
        def get_prompt(self, key: str) -> PromptLike:
            if key == "b":
                return prompt_b
            raise KeyError(key)

    registry = PromptRegistry(InMemoryPrompts({"a": prompt_a}), KeylessSource())
    assert registry.keys() == ["a"]  # only enumerable source contributes
    assert registry.get_prompt("a") is prompt_a
    assert registry.get_prompt("b") is prompt_b


def test_registry_validate_at_init_fetches_each_key():
    """With validate_at_init=True, the registry validates that each key is fetchable at construction."""
    source = InMemoryPrompts({
        "a": SimplePrompt(metadata=MinimalMetadata(), content=""),
    })
    registry = PromptRegistry(source, validate_at_init=True)
    assert registry.keys() == ["a"]
    assert registry.get_prompt("a").content == ""


def test_registry_validate_at_init_raises_when_key_not_fetchable():
    """With validate_at_init=True, if a key is not fetchable, construction raises."""
    class BrokenSource:
        def keys(self):
            return ["missing"]

        def get_prompt(self, key):
            raise KeyError(key)

    with pytest.raises(KeyError, match="missing"):
        PromptRegistry(BrokenSource(), validate_at_init=True)


def test_listing_keys_does_not_load_prompt_bodies():
    """I can list all keys without loading any prompt content; only key discovery runs (e.g. for lazy/file sources)."""
    fetched: list[str] = []

    class TrackingSource:
        """Source that records which keys were requested via get_prompt."""

        def __init__(self, mapping):
            self._prompts = dict(mapping)

        def keys(self):
            return list(self._prompts.keys())

        def get_prompt(self, key):
            fetched.append(key)
            if key not in self._prompts:
                raise KeyError(key)
            return self._prompts[key]

    prompt_a = SimplePrompt(metadata=MinimalMetadata(), content="A")
    prompt_b = SimplePrompt(metadata=MinimalMetadata(), content="B")
    source = TrackingSource({"a": prompt_a, "b": prompt_b})
    registry = PromptRegistry(source)
    assert registry.keys() == ["a", "b"]
    assert fetched == [], "keys() must not call get_prompt; no prompt bodies loaded"


def test_get_prompt_loads_only_the_requested_key():
    """When I ask for one prompt by key, only that key is loaded (e.g. one file or one API call), not all prompts."""
    fetched: list[str] = []

    class TrackingSource:
        def __init__(self, mapping):
            self._prompts = dict(mapping)

        def keys(self):
            return list(self._prompts.keys())

        def get_prompt(self, key):
            fetched.append(key)
            if key not in self._prompts:
                raise KeyError(key)
            return self._prompts[key]

    source = TrackingSource({
        "a": SimplePrompt(metadata=MinimalMetadata(), content="A"),
        "b": SimplePrompt(metadata=MinimalMetadata(), content="B"),
    })
    registry = PromptRegistry(source)
    _ = registry.get_prompt("a")
    assert fetched == ["a"]
    _ = registry.get_prompt("b")
    assert fetched == ["a", "b"], "each get_prompt(key) loads only that key"


# --- async ---

def test_registry_aget_prompt_returns_same_result_as_get_prompt():
    """aget_prompt returns the same prompt object as the sync get_prompt."""
    prompt = SimplePrompt(metadata=MinimalMetadata(), content="Hello")
    registry = PromptRegistry(InMemoryPrompts({"key": prompt}))
    result = asyncio.run(registry.aget_prompt("key"))
    assert result is prompt


def test_registry_aget_renders_prompt_with_template_variables():
    """aget() returns a rendered prompt with variables substituted."""
    registry = PromptRegistry(InMemoryPrompts({
        "greeting": SimplePrompt(metadata=MinimalMetadata(), content="Hello, {{name}}!"),
    }))
    rendered = asyncio.run(registry.aget("greeting", name="Alice"))
    assert isinstance(rendered, RenderedPrompt)
    assert rendered.content == "Hello, Alice!"


def test_registry_aget_prompt_raises_key_error_for_missing_key():
    """aget_prompt raises KeyError when the key is in none of the sources."""
    registry = PromptRegistry(InMemoryPrompts({"a": SimplePrompt(metadata=MinimalMetadata(), content="")}))
    with pytest.raises(KeyError, match="missing"):
        asyncio.run(registry.aget_prompt("missing"))


def test_registry_aget_prompt_falls_through_to_next_source():
    """aget_prompt falls through to the next source when the key is missing in the first."""
    fallback_prompt = SimplePrompt(metadata=MinimalMetadata(), content="From second")
    first = InMemoryPrompts({"a": SimplePrompt(metadata=MinimalMetadata(), content="")})
    second = InMemoryPrompts({"b": fallback_prompt})
    registry = PromptRegistry(first, second)
    result = asyncio.run(registry.aget_prompt("b"))
    assert result is fallback_prompt


def test_registry_aget_prompt_with_file_source(tmp_path):
    """aget_prompt works with FilePrompts, running blocking file I/O in a thread pool."""
    from pypromptr import FilePrompts
    (tmp_path / "hello.md").write_text("Hello from file")
    registry = PromptRegistry(FilePrompts(tmp_path))
    result = asyncio.run(registry.aget_prompt("hello"))
    assert result.content == "Hello from file"


# --- source contract and lazy keys ---


class _CountingKeysSource:
    def __init__(self, keys: list[str]) -> None:
        self._keys = keys
        self.keys_calls = 0

    def keys(self) -> list[str]:
        self.keys_calls += 1
        return list(self._keys)

    def get_prompt(self, key: str) -> PromptLike:
        if key not in self._keys:
            raise KeyError(key)
        return SimplePrompt(metadata=MinimalMetadata(), content=key)


def test_registry_construction_does_not_enumerate_sources():
    """Building a registry over a remote source does no key listing until keys() is asked for."""
    source = _CountingKeysSource(["a"])
    registry = PromptRegistry(source)
    assert source.keys_calls == 0
    assert registry.get_prompt("a").content == "a"
    assert source.keys_calls == 0


def test_registry_keys_enumerates_sources_once():
    source = _CountingKeysSource(["b", "a"])
    registry = PromptRegistry(source)
    assert registry.keys() == ["a", "b"]
    assert registry.keys() == ["a", "b"]
    assert source.keys_calls == 1


def test_registry_keys_result_cannot_corrupt_the_registry():
    registry = PromptRegistry(_CountingKeysSource(["a"]))
    registry.keys().append("bogus")
    assert registry.keys() == ["a"]


def test_source_keys_reads_keyed_sources_and_skips_keyless_ones():
    from pypromptr import KeyedPromptSource, source_keys

    class KeylessSource:
        def get_prompt(self, key: str) -> PromptLike:
            raise KeyError(key)

    keyed = InMemoryPrompts({"a": SimplePrompt(metadata=MinimalMetadata(), content="")})
    assert isinstance(keyed, KeyedPromptSource)
    assert source_keys(keyed) == ["a"]
    assert not isinstance(KeylessSource(), KeyedPromptSource)
    assert source_keys(KeylessSource()) == []


def test_async_prompt_source_marks_native_async_sources():
    from pypromptr import AsyncPromptSource

    class NativeAsync:
        def get_prompt(self, key: str) -> PromptLike:
            raise AssertionError("sync path must not run")

        async def aget_prompt(self, key: str) -> PromptLike:
            return SimplePrompt(metadata=MinimalMetadata(), content="async")

    assert isinstance(NativeAsync(), AsyncPromptSource)
    assert not isinstance(InMemoryPrompts({}), AsyncPromptSource)
    assert asyncio.run(PromptRegistry(NativeAsync()).aget_prompt("k")).content == "async"


# --- async key listing and the event loop ---


class SlowSource:
    """Sync source whose keys() and get_prompt() block like remote I/O."""

    def keys(self) -> list[str]:
        time.sleep(0.2)
        return ["slow"]

    def get_prompt(self, key: str) -> PromptLike:
        time.sleep(0.2)
        return SimplePrompt(metadata=MinimalMetadata(), content="slow")


class SlowText(TextPrompts):
    """TextPrompts whose keys() and read() block like remote I/O."""

    def keys(self) -> list[str]:
        time.sleep(0.2)
        return ["slow"]

    def read(self, key: str) -> str:
        time.sleep(0.2)
        return "slow"


async def ticks_while(awaitable):
    """Await awaitable while a ticker runs on the same loop; return its result and the tick count."""
    ticks = 0
    done = asyncio.Event()

    async def ticker():
        nonlocal ticks
        while not done.is_set():
            await asyncio.sleep(0.005)
            ticks += 1

    task = asyncio.create_task(ticker())
    result = await awaitable
    done.set()
    await task
    return result, ticks


@pytest.mark.parametrize("source", [SlowSource(), SlowText()], ids=["plain", "text"])
async def test_async_calls_do_not_block_the_loop_on_sync_sources(source):
    """Blocking keys()/get_prompt() run off the loop: a concurrent coroutine keeps ticking."""
    keys, ticks = await ticks_while(PromptRegistry(source).akeys())
    assert keys == ["slow"]
    assert ticks >= 10
    prompt, ticks = await ticks_while(PromptRegistry(source).aget_prompt("slow"))
    assert prompt.content == "slow"
    assert ticks >= 10


async def test_akeys_awaits_native_akeys():
    from pypromptr import AsyncKeyedPromptSource

    class NativeKeys:
        def keys(self) -> list[str]:
            raise AssertionError("sync keys must not run")

        async def akeys(self) -> list[str]:
            return ["b", "a"]

        def get_prompt(self, key: str) -> PromptLike:
            raise KeyError(key)

    assert isinstance(NativeKeys(), AsyncKeyedPromptSource)
    other = InMemoryPrompts({"c": SimplePrompt(metadata=MinimalMetadata(), content="")})
    assert await PromptRegistry(NativeKeys(), other).akeys() == ["a", "b", "c"]


async def test_akeys_skips_keyless_sources():
    class Keyless:
        def get_prompt(self, key: str) -> PromptLike:
            raise KeyError(key)

    assert await PromptRegistry(Keyless()).akeys() == []


async def test_akeys_and_keys_share_one_cache():
    source = _CountingKeysSource(["a"])
    registry = PromptRegistry(source)
    assert await registry.akeys() == ["a"]
    assert registry.keys() == ["a"]
    assert await registry.akeys() == ["a"]
    assert source.keys_calls == 1
