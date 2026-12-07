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
uv run --group benchmark python benchmarks/async_io.py                        # httpx pool uncapped
uv run --group benchmark python benchmarks/async_io.py --httpx-limits default  # httpx's own defaults
```

Options: `--latency-ms` (default 20), `--concurrency 1,10,50,100,500`, `--repeats 5`, `--variants`, `--no-keys`, `--json out.json`. A full run takes about 10 minutes.

### Method

- A stdlib asyncio HTTP/1.1 server runs in a subprocess. It holds each request for `--latency-ms` before answering, so the numbers measure time spent waiting on I/O, not server CPU. Server CPU is reported and stays at or below 0.5 core.
- N coroutines each call `registry.aget(key)` in a loop, max(5, ceil(100/N)) times. A warm-up round outside the timed region opens connections and starts pool threads. Each run gets a fresh event loop.
- Within each repeat the variants run interleaved. The tables give the median of 5 repeats, with the req/s range in brackets.
- A ticker coroutine sleeps 1 ms in a loop and records how late it wakes. That delay is **loop lag**, the delay any other coroutine on that loop would see. With nothing else running, lag is p99 0.3 ms and max 0.7 ms.
- Checks on every call: the rendered content must match the key (`err`), and the server's request count must equal the number of calls. `conns` is the number of TCP connections the server accepted during the timed region.
- `ideal` = N / latency, the throughput if the client cost nothing.

| Variant | What runs |
|---|---|
| `to_thread` | `HttpPrompts(client=httpx.Client())`. `aget` runs the blocking read in the default thread pool, which is the baseline every sync source gets. |
| `to_thread_wide` | Same, with the default executor widened to N threads. This is the tuned version of the thread pool. |
| `native_httpx` | A source written by hand whose `aget_prompt` awaits `httpx.AsyncClient`. |
| `native_aiohttp` | The same source over `aiohttp`. This is the asyncio ceiling without httpx's connection pool. |
| `native_http` | The shipped `HttpPrompts(async_client=httpx.AsyncClient())`. The benchmark skips it on a checkout where that argument does not exist. |
| `cached_hit` | `CachedPromptSource(HttpPrompts(...))`, warmed so that every call is a cache hit. |

### Results

Machine: Apple M3 Pro (11 cores), macOS 15.8, CPython 3.13.5, httpx 0.28.1 / httpcore 1.0.9, aiohttp 3.14.5. Default thread pool: **15 workers** (`min(32, cores + 4)`). Load average was about 4 from other work, so the variants were interleaved. Latency 20 ms, 5 repeats, 0 errors, and every call reached the server.

httpx pool uncapped (`--httpx-limits unlimited`). Rows for N = 1 and 10 are omitted: every variant falls between 42 and 45 and between 405 and 450 req/s respectively, which is latency-bound.

```
variant            N  calls    req/s median [range]  ideal  p50 ms  p99 ms  lag p99  lag max  cli cpu  srv cpu  conns  err
to_thread         50    250           646 [595-666]   2500    72.0    90.8      0.6      3.1     0.34     0.05      1    0
to_thread        100    500           660 [649-666]   5000   147.4   167.5      0.5      4.0     0.35     0.06      1    0
to_thread        500   2500           669 [605-681]  25000   730.7   769.3      0.7     15.6     0.35     0.06      1    0
to_thread_wide    50    250           122 [108-131]   2500   274.3  1503.4      0.2      2.5     0.47     0.01      1    0
to_thread_wide   100    500            102 [97-116]   5000   709.0  2939.1      0.2      5.0     0.56     0.01     12    0
to_thread_wide   500   2500             97 [90-106]  25000  3734.9 13433.3      0.3     26.0     0.64     0.01    751    0
native_httpx      50    250           215 [182-218]   2500    96.3   934.9     14.5     35.8     0.55     0.01      1    0
native_httpx     100    500              99 [87-99]   5000   584.7  3780.6     65.0    161.3     0.60     0.01     13    0
native_httpx     500   2500           148 [122-160]  25000  1793.7 11422.4     74.7   2742.2     0.61     0.01    107    0
native_aiohttp    50    250        2118 [2085-2166]   2500    21.5    26.5      0.2      3.0     0.22     0.10      1    0
native_aiohttp   100    500        4140 [3900-4278]   5000    21.0    28.1      0.6      4.7     0.34     0.17      1    0
native_aiohttp   500   2500     15583 [14334-16076]  25000    28.8    30.2     22.0     22.0     0.95     0.51      1    0
native_http       50    250           210 [203-217]   2500   100.8   880.1     15.3     36.6     0.54     0.01      1    0
native_http      100    500              99 [97-99]   5000   549.3  3954.4     63.2    162.5     0.60     0.01     21    0
native_http      500   2500           175 [116-232]  25000  1362.2  9205.3     47.0   2728.0     0.61     0.01     53    0
cached_hit       100    500  124905 [115810-134155]      -     0.0     0.0      3.5      3.5     0.99        -      1    0
cached_hit       500   2500  166792 [148129-175071]      -     0.0     0.0     14.7     14.7     1.00        -      1    0
```

httpx default limits (`--httpx-limits default`: 100 connections, 20 kept alive), which is what `httpx.AsyncClient()` gives you. `native_httpx` matches `native_http` within its range.

```
variant            N  calls    req/s median [range]  ideal  p50 ms  p99 ms  lag p99  lag max  cli cpu  srv cpu  conns  err
to_thread         50    250           658 [641-665]   2500    68.9    89.6      0.4      2.3     0.33     0.05      1    0
to_thread        100    500           671 [603-676]   5000   145.5   161.3      0.6      3.4     0.34     0.06      1    0
to_thread        500   2500           677 [666-683]  25000   729.3   751.4      0.5     12.8     0.36     0.06      1    0
native_http       50    250        1337 [1320-1391]   2500    29.6    70.6      2.9     15.7     0.67     0.15    231    0
native_http      100    500        1627 [1572-1636]   5000    50.7    90.0     12.8     28.9     0.78     0.18    481    0
native_http      500   2500           283 [274-330]  25000  1034.5  7330.0    281.5    336.4     0.97     0.04   2481    0
native_aiohttp   500   2500     15669 [15379-16032]  25000    27.9    34.2     21.0     21.0     0.94     0.50      1    0
```

First `keys()` from a coroutine, for a source whose `keys()` makes one blocking 20 ms list call (as S3, Git, SQL and Mongo do): `registry.keys()` stalls the loop for **22.8 ms**. With `await registry.akeys()`, the longest stall is **0.46 ms**, because `akeys()` runs the sync `keys()` in a thread.

### What limits each number

- **Thread pool (`to_thread`) saturates at 15 concurrent calls.** Its throughput levels off at 646 to 677 req/s from N = 50 up. That equals 15 workers / 22.7 ms per call (20 ms server latency plus about 2.7 ms of client and localhost overhead). Above that, p50 grows linearly with N/660 s: at N = 500 that predicts 757 ms, and the measured p50 is 730 ms. Loop lag stays under 1 ms at p99 because the loop only waits on futures. The cost is queueing, not a blocked loop.
- **httpx's pool limits every httpx variant from about N = 50.** A cProfile of `native_httpx` at N = 50 spent 2.2 s of a 2.4 s run in httpcore's `ConnectionPool._assign_requests_to_connections`. That function runs on every request state change. It checks every queued request against every connection, and for each idle connection it calls `select.poll` on the socket. The result is about 8.8 ms of client CPU per request, which caps throughput at roughly 110 to 210 req/s and runs on the loop thread. That explains loop lag p99 of 15 to 65 ms and a 2.7 s stall at N = 500. Widening the thread pool (`to_thread_wide`) runs into the same pool code across N threads. It ends up slower than 15 threads (97 to 122 req/s). This is inferred from the shared code path and from 0.5 to 0.64 cores of client CPU while the server is idle, not profiled.
- **With httpx's default limits, native async is 2x the thread pool at N = 50 to 100, and 2.4x slower at N = 500.** With at most 20 idle connections there is less to scan, so `native_http` reaches 1337 and 1627 req/s. The price is a new TCP connection for 92 to 99% of requests (`conns` 231 of 250 and 481 of 500), with client CPU at 0.67 to 0.78 cores. At N = 500, 400 requests wait on 100 connections, the scan cost comes back, and the client sits at 0.97 cores. The result is 283 req/s with loop stalls of 336 ms (inferred from the same profile shape and full client CPU).
- **The async ceiling (`native_aiohttp`) is about 23x the thread pool at N = 500**: 15.6k vs 669 req/s, with a p50 of 28 ms vs 730 ms. Up to N = 100 it runs at 83 to 90% of ideal. At N = 500 it is bound by one client core (0.95 cores) at 62% of ideal. Its 21 to 22 ms of lag is the loop parsing responses for the whole 0.16 s run.
- **Cache hits never touch the source or the thread pool.** They run at 120k to 170k hits/s, all on the loop thread (1.0 core). A hit returns without suspending, so the `gather` of N coroutines never yields. At N = 500 the ticker waits for the whole batch: 2500 hits / 167k per s = 15 ms, against 14.7 ms of lag measured. Runs are under 5 ms, so the req/s range is wide.
- **Not explained:** the uncapped pool opens new connections at N ≥ 100 (12 to 751 per run) even though keep-alive is unlimited and no call errors. This does not change the conclusions above, which rest on the CPU profile.

### What this means

- Today `aget` never blocks the loop for HTTP, but it serves at most `pool size / latency` calls per second (660 req/s here). For keys, `akeys()` brings the loop stall from the full list latency down to under 0.5 ms.
- Native async over httpx beats the thread pool only in a band (about 2x at N = 50 to 100, default limits). Above that it is slower and stalls the loop, because httpcore's pool bookkeeping is quadratic. The asyncio ceiling is more than 20x higher, so the transport limits it, not async.
