# Performance results

Created by `tests/benchmark.py` on 2026-12-15 at 23:33.
All times are in milliseconds and were measured by the client, except the
invalidation message, which was measured inside the `catalog-1` container.

## Conditions

- Computer: 12 CPU threads, Linux-6.6.114.1-microsoft-standard-WSL2-x86_64-with-glibc2.43
- Docker 29.10.2, client Python 3.14.4
- Five containers on one computer, so there is almost no network delay
- One client sending one request at a time, with a new connection each time
- Cache capacity: 5 of 7 books, replacement policy LRU
- Both modes use the same list of 1000 book queries, 3 rounds each,
  and start with an empty cache after 100 warm-up requests

## 1. Does caching help?

| Operation | Requests | Total (s) | Average | Median | 95% were under |
|---|---|---|---|---|---|
| Query without cache | 3000 | 13.37 | **4.46** | 4.21 | 6.37 |
| Query with cache | 3000 | 6.21 | **2.07** | 1.41 | 4.82 |
| Purchase without cache | 300 | 13.29 | **44.29** | 42.18 | 57.58 |
| Purchase with cache | 300 | 13.42 | **44.74** | 43.06 | 53.34 |

**Improvement for queries: 53.5%**
= (4.46 - 2.07) / 4.46 x 100

Cache hits: 2385. Cache misses: 615.
Hit rate: 79.5%.

![Average query time](performance-queries.svg)

Purchases are writes, so they are never answered from the cache.

Results of each round, to show how much they vary:

| Round | Without cache | With cache | Improvement |
|---|---|---|---|
| 1 | 4.36 | 2.13 | 51.2% |
| 2 | 4.55 | 1.99 | 56.3% |
| 3 | 4.45 | 2.09 | 53.0% |

## 2. What does cache consistency cost?

Each of the 300 sequences was: read (hit), update, read again (miss).
Every read after an update was checked, and none returned old data.
Invalidations received: 301.

| Operation | Requests | Total (s) | Average | Median | 95% were under |
|---|---|---|---|---|---|
| Cache hit | 300 | 0.43 | **1.44** | 1.38 | 1.93 |
| Miss after invalidation | 300 | 1.33 | **4.43** | 4.32 | 5.51 |
| Invalidation message | 300 | 0.64 | **2.14** | 2.11 | 2.67 |
| Catalog update (complete) | 300 | 7.52 | **25.08** | 24.29 | 30.42 |

- **Overhead of invalidation:** 2.14 ms for each write. For comparison,
  a complete update takes 25.08 ms, so the message is about
  9% of it.
- **Cost for the next reader:** a miss takes 4.43 ms
  and a hit 1.44 ms, so the first read after a write is
  2.99 ms slower.

![Average time of each operation](performance-operations.svg)

## 3. Measured and expected

Everything above was measured. This section compares it with theory:

    expected = hit rate x hit time + miss rate x miss time

- Expected average with cache: 2.05 ms (calculated)
- Actual average with cache: 2.07 ms (measured)

Every measurement is in [performance-raw.csv](performance-raw.csv).
