"""CachedPromptSource: TTL and stale-while-revalidate caching wrapper for any PromptSource."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Literal

from pypromptr.registry import PromptLike, PromptSource, afetch, asource_keys, source_keys

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _CacheEntry[T]:
    value: T
    fetched_at: float


@dataclass(frozen=True)
class _Flight:
    """One fetch of one key; every caller that misses while it runs waits on its future."""

    future: Future[PromptLike]
    loop: asyncio.AbstractEventLoop | None  # loop running the fetch; None for a thread


@dataclass(frozen=True)
class _Plan:
    """What one get_prompt/aget_prompt call does, decided under the lock."""

    hit: PromptLike | None = None  # serve this now (fresh, or stale under swr)
    flight: _Flight | None = None  # the fetch to run (lead) or wait on
    lead: bool = False  # this caller starts the fetch


def _running_loop() -> asyncio.AbstractEventLoop | None:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


class CachedPromptSource:
    """Caching wrapper that sits in front of any PromptSource.

    Two strategies
    --------------
    ``"ttl"`` (default)
        Serve cached value within TTL; block caller on first fetch and on
        every expiry. Simple and predictable.

    ``"swr"`` (stale-while-revalidate)
        Always return cached value immediately after the first fetch.
        When the TTL expires, serve the stale value *and* start a
        background refresh (a thread for get_prompt, a task for
        aget_prompt) so a later caller gets a fresh value. Prefer this for
        remote sources (HTTP, S3, LangSmith) where a blocking miss on
        expiry would be expensive.

    One fetch per key
    -----------------
    get_prompt and aget_prompt follow the same rules. At most one fetch per
    key runs at a time: callers that miss while it runs, sync or async,
    wait for it and get its result or its error. A blocking get_prompt
    called on an event loop thread never waits on a fetch running on that
    same loop; it fetches on its own instead. ``invalidate()`` and
    ``clear()`` detach fetches in flight: their callers still get the
    result, but it is not cached.

    Keys caching
    ------------
    The result of ``keys()`` is cached with the same TTL (never served
    stale). If the wrapped source does not implement ``keys()``, an empty
    list is returned.

    Error handling
    --------------
    Errors are never cached. ``KeyError`` from a fetch evicts the key, so a
    prompt deleted at the source stops being served. Any other error keeps
    the existing entry; under ``"swr"`` a failed background refresh is
    logged on the ``pypromptr.cache`` logger and retried on the next call
    after expiry.

    Example::

        from pypromptr.cache import CachedPromptSource
        from pypromptr.sources.s3 import S3Prompts

        source = CachedPromptSource(S3Prompts(...), ttl=300, strategy="swr")
        registry = PromptRegistry(source)
    """

    def __init__(
        self,
        source: PromptSource,
        ttl: float | None = 300,
        strategy: Literal["ttl", "swr"] = "ttl",
    ) -> None:
        if strategy not in ("ttl", "swr"):
            raise ValueError(f"strategy must be 'ttl' or 'swr', got {strategy!r}")
        self._source = source
        self._ttl = ttl
        self._strategy = strategy
        self._lock = threading.Lock()
        self._cache: dict[str, _CacheEntry[PromptLike]] = {}
        self._flights: dict[str, _Flight] = {}
        self._keys: _CacheEntry[list[str]] | None = None
        # The loop keeps only weak references to tasks; hold them until done.
        self._tasks: set[asyncio.Task[None]] = set()

    def _is_fresh(self, entry: _CacheEntry[object]) -> bool:
        return self._ttl is None or time.monotonic() - entry.fetched_at < self._ttl

    # ------------------------------------------------------------------
    # keys()
    # ------------------------------------------------------------------

    def keys(self) -> list[str]:
        """Return keys from the wrapped source, cached with the same TTL."""
        with self._lock:
            entry = self._keys
        if entry is None or not self._is_fresh(entry):
            entry = _CacheEntry(source_keys(self._source), time.monotonic())
            with self._lock:
                self._keys = entry
        return list(entry.value)

    async def akeys(self) -> list[str]:
        """Async keys(): lists through the wrapped source's akeys() when it has one; shares keys()'s cache."""
        with self._lock:
            entry = self._keys
        if entry is None or not self._is_fresh(entry):
            entry = _CacheEntry(await asource_keys(self._source), time.monotonic())
            with self._lock:
                self._keys = entry
        return list(entry.value)

    # ------------------------------------------------------------------
    # Decisions shared by the sync and async paths
    # ------------------------------------------------------------------

    def _plan(self, key: str, loop: asyncio.AbstractEventLoop | None) -> _Plan:
        """Decide how to serve key. loop is the async caller's loop, None for a sync caller."""
        with self._lock:
            entry = self._cache.get(key)
            if entry is not None and self._is_fresh(entry):
                return _Plan(hit=entry.value)
            stale = entry.value if entry is not None and self._strategy == "swr" else None
            flight = self._flights.get(key)
            if flight is not None:
                if stale is not None:
                    return _Plan(hit=stale)  # its refresh is already running
                if loop is not None or flight.loop is None or flight.loop is not _running_loop():
                    return _Plan(flight=flight)
                # A sync caller on the loop that runs this fetch would block it forever.
            future: Future[PromptLike] = Future()
            future.set_running_or_notify_cancel()  # waiters cannot cancel a shared fetch
            flight = _Flight(future, loop)
            self._flights[key] = flight
            return _Plan(hit=stale, flight=flight, lead=True)

    def _settle(
        self,
        key: str,
        flight: _Flight,
        prompt: PromptLike | None = None,
        error: BaseException | None = None,
    ) -> None:
        """Record a finished fetch in the cache and hand its outcome to every waiter."""
        with self._lock:
            if self._flights.get(key) is flight:  # not detached by invalidate/clear
                del self._flights[key]
                if error is None:
                    self._cache[key] = _CacheEntry(prompt, time.monotonic())
                elif isinstance(error, KeyError):
                    self._cache.pop(key, None)
                elif self._strategy == "swr" and key in self._cache:
                    logger.warning(
                        "background refresh for %r failed; serving the stale entry "
                        "until a later refresh succeeds",
                        key,
                        exc_info=error,
                    )
        if error is None:
            flight.future.set_result(prompt)  # type: ignore[arg-type]
        else:
            flight.future.set_exception(error)

    # ------------------------------------------------------------------
    # I/O shells: the only difference between sync and async
    # ------------------------------------------------------------------

    def _fetch_sync(self, key: str, flight: _Flight) -> None:
        try:
            prompt = self._source.get_prompt(key)
        except BaseException as error:
            self._settle(key, flight, error=error)
            if not isinstance(error, Exception):
                raise
        else:
            self._settle(key, flight, prompt)

    async def _fetch_async(self, key: str, flight: _Flight) -> None:
        try:
            prompt = await afetch(self._source, key)
        except BaseException as error:
            self._settle(key, flight, error=error)
            if not isinstance(error, Exception):
                raise
        else:
            self._settle(key, flight, prompt)

    def get_prompt(self, key: str) -> PromptLike:
        """Return the prompt for key, fetching from source only on a cache miss or TTL expiry."""
        plan = self._plan(key, loop=None)
        if plan.flight is None:
            return plan.hit  # type: ignore[return-value]
        if plan.lead and plan.hit is not None:
            threading.Thread(target=self._fetch_sync, args=(key, plan.flight), daemon=True).start()
            return plan.hit
        if plan.lead:
            self._fetch_sync(key, plan.flight)
        return plan.flight.future.result()

    async def aget_prompt(self, key: str) -> PromptLike:
        """Async version of get_prompt; respects the same TTL / SWR strategy."""
        loop = asyncio.get_running_loop()
        plan = self._plan(key, loop)
        if plan.flight is None:
            return plan.hit  # type: ignore[return-value]
        if plan.lead:
            task = loop.create_task(self._fetch_async(key, plan.flight))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
            if plan.hit is not None:
                return plan.hit
        return await asyncio.wrap_future(plan.flight.future)

    # ------------------------------------------------------------------
    # Invalidation
    # ------------------------------------------------------------------

    def invalidate(self, key: str) -> None:
        """Evict a single key; a fetch of it already running will not be cached."""
        with self._lock:
            self._cache.pop(key, None)
            self._flights.pop(key, None)

    def clear(self) -> None:
        """Evict all cached prompts and the cached key list; running fetches will not be cached."""
        with self._lock:
            self._cache.clear()
            self._flights.clear()
            self._keys = None
