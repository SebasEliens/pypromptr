# Benchmarks and profiling

This document describes how to measure the overhead of `PromptRegistry.get_prompt` using pytest-benchmark (latency/throughput) and cProfile (where time is spent). It also covers [what async I/O buys `aget`](#async-io-thread-pool-vs-native-async-benchmarksasync_iopy) under concurrency.

## Benchmarks (pytest-benchmark)

Benchmarks live in **tests/benchmark_registry.py**. They are not run by default when you execute `pytest` (the benchmark module is not named `test_*.py`, and benchmark tests are marked with `@pytest.mark.benchmark` and excluded via `addopts`).

### How to run

From the project root:

```bash
just benchmark
```

Or directly:

```bash
uv run pytest tests/benchmark_registry.py -m benchmark --benchmark-only -v
```

Or with a shorter run (fewer rounds):

```bash
uv run pytest tests/benchmark_registry.py -m benchmark --benchmark-only --benchmark-min-rounds=3
```

### What each benchmark measures

| Benchmark | Setup | What it measures |
|-----------|--------|------------------|
| **test_get_prompt_in_memory** | `PromptRegistry(InMemoryPrompts({...}))` with one key | Baseline: dict lookup + registry try/return. |
| **test_get_prompt_with_fallback_hit** | `PromptRegistry(source_a, source_b)`; key in first source | Overhead of try/source.get_prompt (no KeyError). |
| **test_get_prompt_with_fallback_miss** | Same; key only in second source | Overhead of try → KeyError → next source's get_prompt. |
| **test_get_prompt_combined_registry** | `first + second`; key in first | Overhead of chained registry (source is another registry). |
| **test_get_prompt_file_prompts** | `PromptRegistry(FilePrompts(tmp_path))` with one file | FilePrompts: lazy load on get_prompt (includes disk I/O and parsing). |

Use the reported mean time and OPS (operations per second) to compare overhead across these scenarios.

## Profiling (cProfile)

To see **where** time is spent inside `get_prompt` and the source, use the profile script and cProfile.

### How to run

From the project root:

```bash
just profile
```

Or directly:

```bash
uv run python -m cProfile -o profile_get_prompt.stats benchmarks/profile_get_prompt.py
```

This runs many `get_prompt` calls (default 100_000) and writes statistics to **profile_get_prompt.stats** in the current directory. Then run `just profile-open` to inspect interactively with pstats.

### How to inspect results

**With pstats (stdlib):**

```bash
python -m pstats profile_get_prompt.stats
```

Then at the `%` prompt you can use:

- `sort cumtime` — sort by cumulative time
- `stats` — print top 20
- `callers get_prompt` — show callers of `get_prompt`
- `callees get_prompt` — show what `get_prompt` calls

**With snakeviz (optional, for a flame graph):**

```bash
pip install snakeviz
snakeviz profile_get_prompt.stats
```

This opens a browser with an interactive flame graph of where time was spent.

### What the profile script does

**benchmarks/profile_get_prompt.py** builds a registry from `InMemoryPrompts` with two keys and calls `registry.get_prompt("a")` and `registry.get_prompt("b")` in a loop (100_000 iterations total). Profiling this run shows the cost of the registry path and dict lookup without external I/O.

## Async I/O: thread pool vs native async (benchmarks/async_io.py)

This benchmark measures what `PromptRegistry.aget` gets from a native async source compared with running a blocking source in `asyncio.to_thread`. It also measures how long the event loop stalls while that happens.

### How to run

```bash
uv run --group benchmark python benchmarks/async_io.py
```

Options: `--latency-ms` (default 20), `--concurrency 1,10,50,100,500`, `--repeats 5`, `--variants`, `--no-keys`, `--json out.json`. A full run takes about 10 minutes.

### Method

- A stdlib asyncio HTTP/1.1 server runs in a subprocess. It holds each request for `--latency-ms` before answering, so the numbers measure time spent waiting on I/O, not server CPU. Server CPU is reported and stays at or below 0.51 cores.
- N coroutines each call `registry.aget(key)` in a loop, max(5, ceil(100/N)) times. A warm-up round outside the timed region opens connections and starts pool threads. Each run gets a fresh event loop.
- Within each repeat the variants run interleaved. The table gives the median of 5 repeats, with the req/s range in brackets.
- A ticker coroutine sleeps 1 ms in a loop and records how late it wakes. That delay is **loop lag**, the delay any other coroutine on that loop would see. With nothing else running, lag is p99 0.3 ms and max 0.4 ms.
- Checks on every call: the rendered content must match the key (`err`), and the server's request count must equal the number of calls. `conns` is the number of TCP connections the server accepted during the timed region.
- `ideal` = N / latency, the throughput if the client cost nothing.

| Variant | What runs |
|---|---|
| `to_thread` | `HttpPrompts(client=httpx.Client())`. `aget` runs the blocking read in the default thread pool, which is the baseline every sync source gets. The client's connection pool is uncapped, so the thread pool is the limit. |
| `to_thread_wide` | Same, with the default executor widened to N threads. This is the tuned version of the thread pool. |
| `native_http` | `HttpPrompts(async_client=aiohttp.ClientSession())`, the shipped native async path with aiohttp's defaults. |
| `native_http_nolimit` | Same, with `aiohttp.TCPConnector(limit=0)`, so the session has no connection limit. |
| `cached_hit` | `CachedPromptSource(HttpPrompts(...))`, warmed so that every call is a cache hit. |

### Results

Machine: Apple M3 Pro (11 cores), macOS 15.8, CPython 3.13.5, httpx 0.28.1, aiohttp 3.14.5. Default thread pool: **15 workers** (`min(32, cores + 4)`). Load average was about 3.6 from other work, so the variants were interleaved. Latency 20 ms, 5 repeats, 0 errors, and every call reached the server.

Rows for N = 1 and 10 are omitted. Every variant falls between 43 and 45 req/s at N = 1 and between 414 and 453 req/s at N = 10, which is latency-bound. `native_http_nolimit` matches `native_http` within its range at N = 50 and 100 (2119 and 4217 req/s), so only its N = 500 row is shown.

```
variant                 N  calls    req/s median [range]  ideal  p50 ms  p99 ms  lag p99  lag max  cli cpu  srv cpu  conns  err
to_thread              50    250           653 [637-669]   2500    70.7    92.9      0.4      1.8     0.35     0.05      1    0
to_thread             100    500           667 [629-672]   5000   146.2   160.3      0.5      3.5     0.34     0.06      1    0
to_thread             500   2500           673 [645-679]  25000   729.2   762.7      0.6     13.5     0.32     0.06      1    0
to_thread_wide         50    250           117 [100-122]   2500   231.6  1687.0      0.2      3.1     0.48     0.01      1    0
to_thread_wide        100    500           103 [102-107]   5000   693.1  2505.8      0.3      6.6     0.57     0.01      1    0
to_thread_wide        500   2500             99 [94-116]  25000  3576.8 13868.3      0.3     28.3     0.64     0.01    713    0
native_http            50    250        2091 [2060-2144]   2500    21.8    26.6      0.3      2.5     0.22     0.10      1    0
native_http           100    500        4165 [3841-4316]   5000    21.5    26.2      0.6      4.8     0.38     0.16      1    0
native_http           500   2500        4584 [4216-4627]  25000    21.2   446.3      3.1     12.3     0.42     0.20      1    0
native_http_nolimit   500   2500     15466 [13516-15597]  25000    29.1    32.7     22.0     22.0     0.94     0.51      1    0
cached_hit            100    500  155280 [105580-316256]      -     0.0     0.0      2.7      2.7     0.99        -      1    0
cached_hit            500   2500  171701 [128532-289789]      -     0.0     0.0     14.2     14.2     1.00        -      1    0
```

First `keys()` from a coroutine, for a source whose `keys()` makes one blocking 20 ms list call (as S3, Git, SQL and Mongo do): `registry.keys()` stalls the loop for **22.0 ms**. With `await registry.akeys()`, the longest stall is **0.40 ms**, because `akeys()` runs the sync `keys()` in a thread.

### What limits each number

- **Thread pool (`to_thread`) saturates at 15 concurrent calls.** Its throughput levels off at 653 to 673 req/s from N = 50 up. That equals 15 workers / 22.3 ms per call (20 ms server latency plus about 2.3 ms of client and localhost overhead). Above that, p50 grows linearly with N. At N = 500 the queue predicts 500 / 673 = 743 ms, and the measured p50 is 729 ms. Loop lag stays under 1 ms at p99 because the loop only waits on futures. The cost is queueing, not a blocked loop.
- **A wider thread pool is slower, not faster.** `to_thread_wide` serves 99 to 117 req/s from N = 50 up, while client CPU rises to 0.48 to 0.64 cores and the server sits idle. All N threads share one `httpx.Client` connection pool, whose bookkeeping scans every waiting request (see [Why aiohttp, not httpx](#why-aiohttp-not-httpx)). The shared-pool cause is inferred from that code path and the CPU numbers. It was not profiled for this variant.
- **Native async (`native_http`) runs at 83% of ideal up to N = 100.** At N = 50 it serves 2091 req/s against 2500 ideal, 3.2x the thread pool. At N = 100 it serves 4165 req/s, 6.2x. p50 stays at the 20 ms server latency plus 1.5 to 1.8 ms. The gap to ideal is client and localhost overhead per request, as in the thread pool.
- **At N = 500, aiohttp's default 100-connection limit is the bound.** 100 connections / 21.8 ms per call = 4590 req/s, and `native_http` measures 4584. That is 6.8x the thread pool. Removing the limit (`native_http_nolimit`) gives 15.5k req/s, which confirms the connector limit as the bound. p50 stays at 21 ms while p99 is 446 ms, so a few coroutines wait many rounds for a connection while most get one at once. That unfairness is inferred from the latency spread, not traced. Loop lag stays at p99 3.1 ms and max 12.3 ms, within the thread pool's 13.5 ms max at the same N.
- **Without the limit, one client core is the bound.** `native_http_nolimit` at N = 500 uses 0.94 cores and reaches 62% of ideal. Its 22 ms of lag is the loop parsing responses for the whole 0.16 s run, so the ticker gets few turns. That is the cost of 15k responses per second on one thread, not a stall inside the source.
- **Cache hits never touch the source or the thread pool.** They run at 99k to 172k hits/s, all on the loop thread (1.0 core). A hit returns without suspending, so the `gather` of N coroutines never yields. At N = 500 the ticker waits for the whole batch: 2500 hits / 172k per s = 14.5 ms, against 14.2 ms of lag measured. Runs take under 25 ms, so the req/s range is wide.

### Why aiohttp, not httpx

`HttpPrompts` takes an `aiohttp.ClientSession` for native async and rejects `httpx.AsyncClient`. The decision rests on the run that the previous version of this benchmark made at commit `d5803a6`, on the same machine and server. That run used hand-written async sources over `httpx.AsyncClient` (httpx 0.28.1, httpcore 1.0.9) and over aiohttp, plus `HttpPrompts(async_client=httpx.AsyncClient())`. At N = 500:

| Client | req/s | p50 ms | loop lag p99 | loop lag max | new connections |
|---|---|---|---|---|---|
| Thread pool, sync `httpx.Client` | 669 | 731 | 0.7 ms | 15.6 ms | 1 |
| `httpx.AsyncClient`, uncapped pool | 148 to 175 | 1362 to 1794 | 47 to 75 ms | 2728 to 2742 ms | 53 to 107 |
| `httpx.AsyncClient()`, default limits | 283 | 1035 | 282 ms | 336 ms | 2481 of 2500 |
| aiohttp, no connection limit | 15583 | 29 | 22 ms | 22 ms | 1 |

- **httpcore's pool bookkeeping runs on the loop thread.** A cProfile of the httpx async source at N = 50 spent 2.2 s of a 2.4 s run in httpcore's `ConnectionPool._assign_requests_to_connections`. That function runs on every request state change. It checks every queued request against every connection, and it calls `select.poll` on the socket of each idle connection. The result is about 8.8 ms of client CPU per request, on the loop thread. That caps throughput at roughly 110 to 210 req/s and explains the multi-second stalls.
- **httpx's default limits trade the stall for new connections.** With at most 20 idle connections there is less to scan, so `httpx.AsyncClient()` beat the thread pool 2x at N = 50 and 100 (1337 and 1627 req/s). It opened a new TCP connection for 92 to 99% of requests to get there. At N = 500, 400 requests waited on 100 connections, the scan cost came back, and loop lag reached 282 ms at p99.
- **The sync `httpx.Client` is fine.** In the default thread pool the same bookkeeping runs on 15 worker threads, off the loop. The `to_thread` rows above use it, with loop lag under 1 ms at p99.

### What this means

- `aget` never blocks the event loop. A sync source runs in the thread pool and serves at most `pool size / latency` calls per second, 673 req/s here. A first `keys()` stalls the loop for the full list call, and `akeys()` brings that stall under 0.5 ms.
- `HttpPrompts` with an `aiohttp.ClientSession` serves 3.2x the thread pool at N = 50, 6.2x at N = 100 and 6.8x at N = 500, with p50 latency within 2 ms of the server's. Its loop stalls stay within those of the thread pool.
- Above 100 concurrent fetches, give the session a higher limit with `aiohttp.TCPConnector(limit=...)`, where `0` means no limit. Here no limit took N = 500 from 4.6k to 15.5k req/s.
