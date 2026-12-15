"""
Measures the performance of Bazar.com on a real Docker deployment.

    python3 tests/benchmark.py

Like test_system.py, it uses a SEPARATE copy of the system (project
"bazar-bench", port 5050) and deletes only that copy at the end.

It writes these files. Every number in them comes from this run:
    docs/performance.md               tables, conditions and explanation
    docs/performance-raw.csv          every single measurement
    docs/performance-queries.svg      graph: queries without and with cache
    docs/performance-operations.svg   graph: cost of each operation

Only the Python standard library is needed.
"""
import csv
import json
import os
import platform
import random
import statistics
import subprocess
import time
from datetime import datetime
from pathlib import Path

import test_system as system
from test_system import buy, call, change, compose, info, set_stock, stats

system.PROJECT = "bazar-bench"

DOCS = Path(__file__).resolve().parent.parent / "docs"

ROUNDS = 3              # each round measures both modes
QUERIES = 1000          # queries per mode and round
PURCHASES = 100         # purchases per mode and round
UPDATES = 300           # hit -> update -> miss sequences

# The same list of books is used in every mode and round. Some books are
# more popular than others, as in a real shop. The fixed seed (42) means
# that every run of this program uses the same list too.
WORKLOAD = random.Random(42).choices(
    [1, 2, 3, 4, 5, 6, 7], weights=[30, 20, 15, 12, 10, 8, 5], k=QUERIES
)

raw = []        # rows for the CSV: experiment, round, number, server, ms


def timed(experiment, round_number, number, action):
    """Run one request, save how long it took, and return (data, server)."""
    start = time.perf_counter()
    status, data, server = action()
    ms = (time.perf_counter() - start) * 1000

    if status != 200:
        raise RuntimeError(f"{experiment}: HTTP {status} {data}")

    raw.append((experiment, round_number, number, server, round(ms, 4)))
    return data, server


def times(experiment, round_number=None):
    return [
        row[4] for row in raw if row[0] == experiment
        and (round_number is None or row[1] == round_number)
    ]


def restart_frontend(cache_enabled):
    """Start a new frontend, so every measurement begins with no cache."""
    os.environ["CACHE_ENABLED"] = "true" if cache_enabled else "false"
    compose("up", "-d", "--wait", "--no-deps", "--force-recreate", "frontend")

    if stats()["enabled"] != cache_enabled:
        raise RuntimeError("the cache setting was not applied")

    # Warm up connections and Python. Searches never use the cache.
    for _ in range(100):
        call("GET", "/search/x")


# ------------------------------------------------------------ experiments

def measure_queries_and_purchases():
    """Experiments 1-3: the same work without and with the cache."""
    counters = {"hits": 0, "misses": 0}

    for round_number in range(1, ROUNDS + 1):
        # Swap the order each round, so neither mode always runs first
        modes = [False, True] if round_number % 2 else [True, False]

        for cache_enabled in modes:
            mode = "with cache" if cache_enabled else "without cache"
            print(f"Round {round_number}, {mode}...", flush=True)
            restart_frontend(cache_enabled)

            for number, book in enumerate(WORKLOAD):
                timed(f"query {mode}", round_number, number,
                      lambda: info(book))

            if cache_enabled:
                result = stats()
                counters["hits"] += result["hits"]
                counters["misses"] += result["misses"]

            set_stock(3, 1000)
            for number in range(PURCHASES):
                timed(f"purchase {mode}", round_number, number,
                      lambda: buy(3))

    return counters


def measure_consistency():
    """Experiments 4-5: the cost of invalidation and of the next miss."""
    print("Cache consistency...", flush=True)
    restart_frontend(True)
    info(2)
    before = stats()["invalidations"]

    for number in range(UPDATES):
        _, server = timed("cache hit", 1, number, lambda: info(2))
        assert server == "cache", "expected a hit before the update"

        new, _ = timed("update", 1, number,
                       lambda: change(2, quantity_change=1))

        book, server = timed("miss after invalidation", 1, number,
                             lambda: info(2))
        assert server.startswith("catalog"), "expected a miss after it"
        assert book["quantity"] == new["quantity"], "the book was stale"

    invalidations = stats()["invalidations"] - before

    # The invalidation message alone, sent from the primary's container in
    # the same way as the Catalog does. Version 0 blocks nothing.
    code = (
        "import json, os, requests, time\n"
        "url = os.environ['FRONTEND_URL'] + '/cache/invalidate/2'\n"
        "result = []\n"
        f"for _ in range({UPDATES}):\n"
        "    start = time.perf_counter()\n"
        "    requests.post(url, json={'version': 0}, timeout=1)"
        ".raise_for_status()\n"
        "    result.append((time.perf_counter() - start) * 1000)\n"
        "print(json.dumps(result))"
    )
    output = compose("exec", "-T", "catalog-1", "python", "-c", code)
    for number, ms in enumerate(json.loads(output)):
        raw.append(("invalidation message", 1, number, "frontend",
                    round(ms, 4)))

    return invalidations


# ---------------------------------------------------------------- results

def bar_chart(path, title, subtitle, bars):
    """Draw a simple horizontal bar chart as an SVG image."""
    label_width, plot_width, row = 210, 400, 44
    height = 84 + row * len(bars) + 16
    largest = max(value for _, value in bars)
    font = "font-family='system-ui, Segoe UI, Arial, sans-serif'"

    svg = [
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 720 {height}'"
        f" width='720' height='{height}' role='img' aria-label='{title}'>",
        f"<rect width='720' height='{height}' fill='#ffffff'/>",
        f"<text x='20' y='32' {font} font-size='17' font-weight='600' "
        f"fill='#191919'>{title}</text>",
        f"<text x='20' y='54' {font} font-size='13' "
        f"fill='#666666'>{subtitle}</text>"
    ]

    for index, (label, value) in enumerate(bars):
        middle = 84 + row * index + row / 2
        width = max(value / largest * plot_width, 4)
        x, top, bottom = label_width, middle - 11, middle + 11
        svg += [
            f"<text x='{x - 12}' y='{middle + 5}' text-anchor='end' {font} "
            f"font-size='14' fill='#191919'>{label}</text>",
            # Square at the start line, rounded at the end of the bar
            f"<path d='M{x},{top} H{x + width - 4:.1f} q4,0 4,4 "
            f"V{bottom - 4} q0,4 -4,4 H{x} Z' fill='#257de0'/>",
            f"<text x='{x + width + 8:.1f}' y='{middle + 5}' {font} "
            f"font-size='14' fill='#191919'>{value:.2f} ms</text>"
        ]

    svg += [
        f"<line x1='{label_width}' x2='{label_width}' y1='84' "
        f"y2='{84 + row * len(bars)}' stroke='#bdbdbd'/>",
        "</svg>"
    ]
    path.write_text("\n".join(svg) + "\n")


def table_row(name, experiment):
    values = times(experiment)
    return (
        f"| {name} | {len(values)} | {sum(values) / 1000:.2f} | "
        f"**{statistics.mean(values):.2f}** | "
        f"{statistics.median(values):.2f} | "
        f"{statistics.quantiles(values, n=20)[-1]:.2f} |"
    )


def improvement(without, with_cache):
    return (without - with_cache) / without * 100


def docker_version():
    result = subprocess.run(
        ["docker", "version", "--format", "{{.Server.Version}}"],
        capture_output=True, text=True
    )
    return result.stdout.strip() or "unknown"


def write_results(counters, invalidations):
    DOCS.mkdir(exist_ok=True)

    with open(DOCS / "performance-raw.csv", "w", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(
            ["experiment", "round", "number", "answered_by", "milliseconds"]
        )
        writer.writerows(raw)

    mean = {
        name: statistics.mean(times(name)) for name in {row[0] for row in raw}
    }
    without, with_cache = mean["query without cache"], mean["query with cache"]
    hit_rate = counters["hits"] / (counters["hits"] + counters["misses"])
    saved = improvement(without, with_cache)
    message, update = mean["invalidation message"], mean["update"]

    bar_chart(
        DOCS / "performance-queries.svg",
        "Average response time of a book query",
        f"{ROUNDS * QUERIES} queries per bar, same workload, "
        "shorter is faster",
        [("Without cache", without), ("With cache", with_cache)]
    )
    bar_chart(
        DOCS / "performance-operations.svg",
        "Average time of each operation",
        "Cache enabled, one client, shorter is faster",
        [("Cache hit", mean["cache hit"]),
         ("Miss after invalidation", mean["miss after invalidation"]),
         ("Invalidation message", message),
         ("Catalog update", update),
         ("Purchase", mean["purchase with cache"])]
    )

    rounds = []
    for number in range(1, ROUNDS + 1):
        a = statistics.mean(times("query without cache", number))
        b = statistics.mean(times("query with cache", number))
        rounds.append(
            f"| {number} | {a:.2f} | {b:.2f} | {improvement(a, b):.1f}% |"
        )

    expected = (
        hit_rate * mean["cache hit"]
        + (1 - hit_rate) * mean["miss after invalidation"]
    )

    report = f"""# Performance results

Created by `tests/benchmark.py` on {datetime.now():%Y-%m-%d at %H:%M}.
All times are in milliseconds and were measured by the client, except the
invalidation message, which was measured inside the `catalog-1` container.

## Conditions

- Computer: {os.cpu_count()} CPU threads, {platform.platform()}
- Docker {docker_version()}, client Python {platform.python_version()}
- Five containers on one computer, so there is almost no network delay
- One client sending one request at a time, with a new connection each time
- Cache capacity: 5 of 7 books, replacement policy LRU
- Both modes use the same list of {QUERIES} book queries, {ROUNDS} rounds each,
  and start with an empty cache after {100} warm-up requests

## 1. Does caching help?

| Operation | Requests | Total (s) | Average | Median | 95% were under |
|---|---|---|---|---|---|
{table_row("Query without cache", "query without cache")}
{table_row("Query with cache", "query with cache")}
{table_row("Purchase without cache", "purchase without cache")}
{table_row("Purchase with cache", "purchase with cache")}

**Improvement for queries: {saved:.1f}%**
= ({without:.2f} - {with_cache:.2f}) / {without:.2f} x 100

Cache hits: {counters["hits"]}. Cache misses: {counters["misses"]}.
Hit rate: {hit_rate:.1%}.

![Average query time](performance-queries.svg)

Purchases are writes, so they are never answered from the cache.

Results of each round, to show how much they vary:

| Round | Without cache | With cache | Improvement |
|---|---|---|---|
{chr(10).join(rounds)}

## 2. What does cache consistency cost?

Each of the {UPDATES} sequences was: read (hit), update, read again (miss).
Every read after an update was checked, and none returned old data.
Invalidations received: {invalidations}.

| Operation | Requests | Total (s) | Average | Median | 95% were under |
|---|---|---|---|---|---|
{table_row("Cache hit", "cache hit")}
{table_row("Miss after invalidation", "miss after invalidation")}
{table_row("Invalidation message", "invalidation message")}
{table_row("Catalog update (complete)", "update")}

- **Overhead of invalidation:** {message:.2f} ms for each write. For comparison,
  a complete update takes {update:.2f} ms, so the message is about
  {message / update:.0%} of it.
- **Cost for the next reader:** a miss takes {mean["miss after invalidation"]:.2f} ms
  and a hit {mean["cache hit"]:.2f} ms, so the first read after a write is
  {mean["miss after invalidation"] - mean["cache hit"]:.2f} ms slower.

![Average time of each operation](performance-operations.svg)

## 3. Measured and expected

Everything above was measured. This section compares it with theory:

    expected = hit rate x hit time + miss rate x miss time

- Expected average with cache: {expected:.2f} ms (calculated)
- Actual average with cache: {with_cache:.2f} ms (measured)

Every measurement is in [performance-raw.csv](performance-raw.csv).
"""
    (DOCS / "performance.md").write_text(report)
    print(report)


def main():
    # Start from empty databases, even if an earlier run was interrupted
    compose("down", "-v")

    try:
        print("Building and starting the benchmark system...", flush=True)
        compose("up", "-d", "--build", "--wait")
        counters = measure_queries_and_purchases()
        invalidations = measure_consistency()
        write_results(counters, invalidations)

    finally:
        # Deletes only the "bazar-bench" containers, volumes and images
        compose("down", "-v", "--rmi", "local")


if __name__ == "__main__":
    main()
