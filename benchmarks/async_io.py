"""Measure what async I/O buys PromptRegistry.aget against a slow HTTP prompt server.

Run from project root:
  uv run --group benchmark python benchmarks/async_io.py

A stdlib asyncio HTTP server runs in a subprocess and answers each request after
--latency-ms, so the numbers reflect waiting on I/O, not server CPU. N coroutines
each call registry.aget(key) in a loop. Variants:

  to_thread       today's HttpPrompts; aget runs its blocking read in the default thread pool
  to_thread_wide  same, with the default executor widened to N threads (the tuned thread pool)
  native_httpx    a hand-written source whose aget_prompt awaits httpx.AsyncClient
  native_aiohttp  the same over aiohttp: the asyncio ceiling without httpcore's connection pool
  native_http     the shipped HttpPrompts(async_client=httpx.AsyncClient(...)); skipped on a
                  checkout whose HttpPrompts has no async_client
  cached_hit      CachedPromptSource over HttpPrompts, warmed, so every call is a cache hit

A ticker coroutine sleeps 1 ms in a loop and records how late it wakes: that is the
event-loop lag a co-running request handler would see. See docs/BENCHMARKS.md.
"""

from __future__ import annotations

import argparse
import asyncio
import concurrent.futures
import json
import os
import platform
import resource
import statistics
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path

_root = Path(__file__).resolve().parent.parent
if str(_root / "src") not in sys.path:
    sys.path.insert(0, str(_root / "src"))

import aiohttp  # noqa: E402
import httpx  # noqa: E402

from pypromptr import PromptRegistry  # noqa: E402
from pypromptr._parsing import parse_prompt_text  # noqa: E402
from pypromptr.cache import CachedPromptSource  # noqa: E402
from pypromptr.sources.http import HttpPrompt, HttpPrompts  # noqa: E402

N_KEYS = 64
TICK_S = 0.001
MIN_CALLS = 100  # per run, so low concurrency still yields a usable p99
MIN_ROUNDS = 5  # calls per coroutine


def _raise_fd_limit() -> None:
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    want = 8192 if hard == resource.RLIM_INFINITY else min(8192, hard)
    if soft < want:
        resource.setrlimit(resource.RLIMIT_NOFILE, (want, hard))


# ---------------------------------------------------------------------------
# Server (runs in a subprocess: python async_io.py --serve LATENCY_MS)
# ---------------------------------------------------------------------------


def serve(latency_ms: float) -> None:
    _raise_fd_limit()
    stats = {"requests": 0, "connections": 0}
    latency = latency_ms / 1000

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        stats["connections"] += 1
        try:
            while True:
                request_line = await reader.readline()
                if not request_line:
                    return
                while (await reader.readline()) not in (b"\r\n", b"\n", b""):
                    pass
                path = request_line.split()[1].decode()
                if path == "/_stats":
                    body = json.dumps({**stats, "cpu_s": time.process_time()})
                else:
                    stats["requests"] += 1
                    await asyncio.sleep(latency)
                    if path == "/index":
                        body = "\n".join(f"k{i}" for i in range(N_KEYS))
                    else:
                        body = f"prompt {path.rsplit('/', 1)[-1]}"
                data = body.encode()
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n"
                    + f"Content-Length: {len(data)}\r\n\r\n".encode()
                    + data
                )
                await writer.drain()
        except (ConnectionError, IndexError):
            pass
        finally:
            writer.close()

    async def main() -> None:
        server = await asyncio.start_server(handle, "127.0.0.1", 0, backlog=4096)
        print(server.sockets[0].getsockname()[1], flush=True)
        await server.serve_forever()

    asyncio.run(main())


class Server:
    def __init__(self, latency_ms: float) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, __file__, "--serve", str(latency_ms)], stdout=subprocess.PIPE, text=True
        )
        self.base = f"http://127.0.0.1:{self.proc.stdout.readline().strip()}"  # type: ignore[union-attr]

    def stats(self) -> dict[str, float]:
        return httpx.get(f"{self.base}/_stats").json()

    def close(self) -> None:
        self.proc.terminate()
        self.proc.wait()


# ---------------------------------------------------------------------------
# Variants: each builds a registry for one run and returns (registry, cleanup)
# ---------------------------------------------------------------------------


HTTPX_LIMITS = {
    # No cap: the pool never makes a request wait for a connection.
    "unlimited": httpx.Limits(max_connections=None, max_keepalive_connections=None),
    # What httpx.Client() and httpx.AsyncClient() use when you pass nothing.
    "default": httpx.Limits(max_connections=100, max_keepalive_connections=20),
}
LIMITS = "unlimited"


def _limits() -> httpx.Limits:
    return HTTPX_LIMITS[LIMITS]


def _mapping(base: str) -> dict[str, HttpPrompt]:
    return {f"k{i}": HttpPrompt(url=f"{base}/p/k{i}") for i in range(N_KEYS)}


class NativeHttpxPrompts:
    """What a source with a native aget_prompt over httpx.AsyncClient gets."""

    def __init__(self, mapping: dict[str, HttpPrompt], client: httpx.AsyncClient) -> None:
        self._mapping = mapping
        self._client = client

    def get_prompt(self, key: str):
        raise NotImplementedError("async only")

    async def aget_prompt(self, key: str):
        endpoint = self._mapping[key]
        response = await self._client.request(
            endpoint.method, endpoint.url, headers=endpoint.headers, timeout=endpoint.timeout
        )
        if response.status_code == 404:
            raise KeyError(key)
        response.raise_for_status()
        return parse_prompt_text(response.text, None)


class NativeAiohttpPrompts:
    """The same source over aiohttp, to show what httpx itself costs."""

    def __init__(self, mapping: dict[str, HttpPrompt], session: aiohttp.ClientSession) -> None:
        self._mapping = mapping
        self._session = session

    def get_prompt(self, key: str):
        raise NotImplementedError("async only")

    async def aget_prompt(self, key: str):
        endpoint = self._mapping[key]
        async with self._session.request(
            endpoint.method,
            endpoint.url,
            headers=endpoint.headers,
            timeout=aiohttp.ClientTimeout(total=endpoint.timeout),
        ) as response:
            if response.status == 404:
                raise KeyError(key)
            response.raise_for_status()
            return parse_prompt_text(await response.text(), None)


Setup = Callable[[str, int], Awaitable[tuple[PromptRegistry, Callable[[], Awaitable[None]]]]]


async def setup_to_thread(base: str, n: int):
    client = httpx.Client(limits=_limits())

    async def cleanup() -> None:
        client.close()

    return PromptRegistry(HttpPrompts(_mapping(base), client=client)), cleanup


async def setup_to_thread_wide(base: str, n: int):
    # Each run gets a fresh event loop (see main()), so this never leaks into another variant.
    asyncio.get_running_loop().set_default_executor(concurrent.futures.ThreadPoolExecutor(max_workers=n))
    return await setup_to_thread(base, n)


async def setup_native_httpx(base: str, n: int):
    client = httpx.AsyncClient(limits=_limits())
    return PromptRegistry(NativeHttpxPrompts(_mapping(base), client)), client.aclose


async def setup_native_aiohttp(base: str, n: int):
    session = aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=0))
    return PromptRegistry(NativeAiohttpPrompts(_mapping(base), session)), session.close


async def setup_native_http(base: str, n: int):
    client = httpx.AsyncClient(limits=_limits())
    return PromptRegistry(HttpPrompts(_mapping(base), async_client=client)), client.aclose


async def setup_cached_hit(base: str, n: int):
    client = httpx.Client(limits=_limits())

    async def cleanup() -> None:
        client.close()

    cached = PromptRegistry(CachedPromptSource(HttpPrompts(_mapping(base), client=client), ttl=None))
    for i in range(N_KEYS):
        await cached.aget(f"k{i}")
    return cached, cleanup


VARIANTS: dict[str, Setup] = {
    "to_thread": setup_to_thread,
    "to_thread_wide": setup_to_thread_wide,
    "native_httpx": setup_native_httpx,
    "native_aiohttp": setup_native_aiohttp,
    "native_http": setup_native_http,
    "cached_hit": setup_cached_hit,
}


async def probe_native_http(base: str) -> str | None:
    """Return why native_http cannot run on this checkout, or None when it can."""
    try:
        registry, cleanup = await setup_native_http(base, 1)
        try:
            result = await registry.aget("k0")
        finally:
            await cleanup()
    except Exception as e:  # noqa: BLE001 - any failure means the API is not there yet
        return f"{type(e).__name__}: {e}"
    return None if result.content == "prompt k0" else f"wrong content {result.content!r}"


# ---------------------------------------------------------------------------
# One run
# ---------------------------------------------------------------------------


@dataclass
class Run:
    variant: str
    concurrency: int
    calls: int
    wall_s: float
    rps: float
    p50_ms: float
    p99_ms: float
    lag_p50_ms: float
    lag_p99_ms: float
    lag_max_ms: float
    client_cpu: float  # CPU seconds per wall second, all client threads
    server_cpu: float  # same, server process
    server_requests: int
    new_connections: int  # TCP connections the server accepted during the timed region
    errors: int


def _pct(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


async def _ticker(lags: list[float], stop: asyncio.Event) -> None:
    while not stop.is_set():
        start = time.perf_counter()
        await asyncio.sleep(TICK_S)
        lags.append(time.perf_counter() - start - TICK_S)


async def run_one(variant: str, n: int, server: Server) -> Run:
    registry, cleanup = await VARIANTS[variant](server.base, n)
    rounds = max(MIN_ROUNDS, -(-MIN_CALLS // n))
    latencies: list[float] = []
    errors = 0

    async def worker(w: int, rounds: int, record: bool) -> None:
        nonlocal errors
        for r in range(rounds):
            key = f"k{(w * rounds + r) % N_KEYS}"
            start = time.perf_counter()
            try:
                result = await registry.aget(key)
                ok = result.content == f"prompt {key}"
            except Exception:  # noqa: BLE001 - counted, not hidden
                ok = False
            if record:
                latencies.append(time.perf_counter() - start)
                errors += not ok

    try:
        # Warm-up: open connections and spawn pool threads outside the timed region.
        await asyncio.gather(*(worker(w, 1, False) for w in range(n)))
        before = server.stats()
        lags: list[float] = []
        stop = asyncio.Event()
        ticker = asyncio.create_task(_ticker(lags, stop))
        await asyncio.sleep(0.05)  # ticker baseline before load starts
        cpu0, t0 = time.process_time(), time.perf_counter()
        await asyncio.gather(*(worker(w, rounds, True) for w in range(n)))
        wall = time.perf_counter() - t0
        cpu = time.process_time() - cpu0
        stop.set()
        await ticker
        after = server.stats()
    finally:
        await cleanup()
    return Run(
        variant=variant,
        concurrency=n,
        calls=len(latencies),
        wall_s=wall,
        rps=len(latencies) / wall,
        p50_ms=_pct(latencies, 0.50) * 1e3,
        p99_ms=_pct(latencies, 0.99) * 1e3,
        lag_p50_ms=_pct(lags, 0.50) * 1e3,
        lag_p99_ms=_pct(lags, 0.99) * 1e3,
        lag_max_ms=max(lags) * 1e3,
        client_cpu=cpu / wall,
        server_cpu=(after["cpu_s"] - before["cpu_s"]) / wall,
        server_requests=int(after["requests"] - before["requests"]),
        new_connections=int(after["connections"] - before["connections"]),
        errors=errors,
    )


async def idle_lag() -> tuple[float, float]:
    """Ticker lag with nothing else running: the floor every lag number sits on."""
    lags: list[float] = []
    stop = asyncio.Event()
    task = asyncio.create_task(_ticker(lags, stop))
    await asyncio.sleep(1.0)
    stop.set()
    await task
    return _pct(lags, 0.99) * 1e3, max(lags) * 1e3


async def keys_lag(server: Server) -> dict[str, float]:
    """Loop lag while the first registry.keys() runs on the loop, for a source whose
    keys() does one blocking list call (as S3, Git, SQL and Mongo do)."""

    class ListingSource:
        def __init__(self) -> None:
            self._client = httpx.Client()

        def keys(self) -> list[str]:
            return self._client.get(f"{server.base}/index").text.splitlines()

        def get_prompt(self, key: str):
            raise KeyError(key)

    out: dict[str, float] = {}
    calls: dict[str, Callable[[PromptRegistry], Awaitable[list[str]]]] = {"keys": _sync_keys}
    if hasattr(PromptRegistry, "akeys"):
        calls["akeys"] = lambda reg: reg.akeys()  # type: ignore[attr-defined]
    for name, call in calls.items():
        registry = PromptRegistry(ListingSource())
        lags: list[float] = []
        stop = asyncio.Event()
        task = asyncio.create_task(_ticker(lags, stop))
        await asyncio.sleep(0.05)
        keys = await call(registry)
        await asyncio.sleep(0.01)
        stop.set()
        await task
        assert len(keys) == N_KEYS, keys
        out[name] = max(lags) * 1e3
    return out


async def _sync_keys(registry: PromptRegistry) -> list[str]:
    return registry.keys()


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def machine() -> dict[str, object]:
    def sysctl(name: str) -> str:
        try:
            return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True).stdout.strip()
        except OSError:
            return ""

    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpu": sysctl("machdep.cpu.brand_string") or platform.processor(),
        "cores": os.cpu_count(),
        "default_thread_pool": concurrent.futures.ThreadPoolExecutor()._max_workers,
        "httpx": httpx.__version__,
        "aiohttp": aiohttp.__version__,
        "load_avg": [round(x, 2) for x in os.getloadavg()],
    }


def summarize(runs: list[Run], variants: list[str], concurrency: list[int]) -> str:
    head = (
        f"{'variant':<15}{'N':>5}{'calls':>7}{'req/s median [range]':>24}{'ideal':>7}"
        f"{'p50 ms':>8}{'p99 ms':>8}{'lag p99':>9}{'lag max':>9}{'cli cpu':>9}{'srv cpu':>9}"
        f"{'conns':>7}{'err':>5}"
    )
    lines = [head, "-" * len(head)]
    for variant in variants:
        for n in concurrency:
            rs = [r for r in runs if r.variant == variant and r.concurrency == n]
            if not rs:
                continue
            med = lambda f: statistics.median(getattr(r, f) for r in rs)  # noqa: E731
            rps = sorted(r.rps for r in rs)
            ideal = "-" if variant == "cached_hit" else f"{n / LATENCY_S:.0f}"
            rps_cell = f"{med('rps'):.0f} [{rps[0]:.0f}-{rps[-1]:.0f}]"
            srv_cpu = "-" if variant == "cached_hit" else f"{med('server_cpu'):.2f}"
            lines.append(
                f"{variant:<15}{n:>5}{rs[0].calls:>7}"
                f"{rps_cell:>24}{ideal:>7}"
                f"{med('p50_ms'):>8.1f}{med('p99_ms'):>8.1f}{med('lag_p99_ms'):>9.1f}{med('lag_max_ms'):>9.1f}"
                f"{med('client_cpu'):>9.2f}{srv_cpu:>9}{med('new_connections'):>7.0f}{sum(r.errors for r in rs):>5}"
            )
            missing = sum(r.calls - r.server_requests for r in rs if variant != "cached_hit")
            if missing:
                lines.append(f"  !! {missing} calls never reached the server")
        lines.append("")
    return "\n".join(lines)


LATENCY_S = 0.02


def main(args: argparse.Namespace) -> None:
    global LATENCY_S
    global LIMITS
    LATENCY_S = args.latency_ms / 1000
    LIMITS = args.httpx_limits
    _raise_fd_limit()
    server = Server(args.latency_ms)
    try:
        variants = list(args.variants)
        if "native_http" in variants:
            reason = asyncio.run(probe_native_http(server.base))
            if reason:
                print(f"skipping native_http: this HttpPrompts has no async_client ({reason})")
                variants.remove("native_http")
        info = machine()
        info["idle_lag_p99_ms"], info["idle_lag_max_ms"] = asyncio.run(idle_lag())
        info["latency_ms"] = args.latency_ms
        info["httpx_limits"] = LIMITS
        print(json.dumps(info))
        runs: list[Run] = []
        # Interleave variants inside each repeat so drift and noise hit all of them alike.
        for rep in range(args.repeats):
            for n in args.concurrency:
                for variant in variants:
                    # A fresh loop per run: its own default executor, no state carried over.
                    runs.append(asyncio.run(run_one(variant, n, server)))
            print(f"repeat {rep + 1}/{args.repeats} done", file=sys.stderr)
        print()
        print(summarize(runs, variants, args.concurrency))
        if args.keys:
            print("max loop lag during first keys() (one blocking list call):", asyncio.run(keys_lag(server)))
        if args.json:
            Path(args.json).write_text(json.dumps({"machine": info, "runs": [asdict(r) for r in runs]}, indent=1))
    finally:
        server.close()


def _ints(text: str) -> list[int]:
    return [int(x) for x in text.split(",")]


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--serve":
        serve(float(sys.argv[2]))
        sys.exit()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--latency-ms", type=float, default=20.0)
    parser.add_argument("--concurrency", type=_ints, default=[1, 10, 50, 100, 500])
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--variants", type=lambda s: s.split(","), default=list(VARIANTS))
    parser.add_argument("--no-keys", dest="keys", action="store_false", help="skip the keys() loop-lag probe")
    parser.add_argument("--httpx-limits", choices=list(HTTPX_LIMITS), default="unlimited")
    parser.add_argument("--json", help="also write every run to this file")
    main(parser.parse_args())
