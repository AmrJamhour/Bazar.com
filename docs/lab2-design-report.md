# Bazar.com Lab 2: Replication, Caching and Consistency

**Course:** Distributed and Operating Systems, Fall 2026. **Author:** Amr Jamhour

## 1. Overall design

Lab 2 extends the Lab 1 store with a cache, two replicas of each backend service, and load balancing. It keeps Python, Flask, SQLite and REST, and runs as five Docker containers. It also adds the three new books.

![Architecture](architecture.svg)

The **frontend** runs as one process with 64 threads, so there is exactly one cache. With two processes, as in Lab 1, each would have its own cache and an invalidation would reach only one of them.

## 2. How it works

**Reading a book.** The frontend looks in its cache first. On a hit it answers at once. On a miss it asks a catalog replica, saves the answer and returns it. The cache holds 5 books, and when it is full it removes the least recently used one (LRU). Searches and errors are not cached.

**Load balancing.** Catalog and order each have their own round robin counter, so requests alternate between replica 1 and replica 2. A health check every 2 seconds removes a failed replica. If a replica gives no answer, the frontend tries the other one.

**Changing a book.** Every stock or price change is performed by the primary, `catalog-1`:

1. Lock the database and check the stock, so it can never become negative.
2. Tell the frontend to invalidate the book, and wait. **No confirmation means no write.**
3. Save the change and increase the book's version number by 1.
4. Copy the book to `catalog-2`, then answer the client.

If `catalog-2` receives a change, it forwards it to the primary. Copies are never sent on, which prevents loops, and a copy is saved only if its version is newer, so duplicates and late messages do nothing.

**Why versions are needed.** A slow reader can fetch the old value just before a write and try to cache it just after the invalidation. The invalidation therefore includes the new version, and the cache refuses anything older.

**Buying a book.** Either order server accepts a purchase. It checks the book, asks the primary to lower the stock by one, saves the order and copies it to the other order server. Each purchase has an idempotency key, which is also the order ID. The primary saves this key in the same transaction as the stock change, so repeating a purchase never sells a second copy. This also makes failover safe for purchases.

**Recovery.** Each replica asks its peer for missing data at startup and every 5 seconds.

## 3. Design tradeoffs

| Decision | Benefit | Cost |
|---|---|---|
| One primary catalog | The last copy cannot be sold twice | No writes while the primary is down |
| No automatic new primary | No "split brain" with two primaries | A person must restart the primary |
| Invalidate before writing | The cache cannot keep an old value | No writes while the frontend is down |
| A write succeeds even if copying fails | The store works with one replica down | The backup can be behind for a few seconds |
| Cache inside the frontend | Fast, with no extra network call | It is lost when the frontend restarts |

**Consistency.** In normal operation both catalogs have a write before the client gets its answer, and the cache never keeps the old value. This is not complete strong consistency. If copying fails, `catalog-2` is behind until it catches up. The frontend notices old versions and tries the other replica, but if the primary is down it returns the older answer without caching it.

## 4. Results

All 14 system tests pass on Docker (`docs/test-results.txt`). They read each replica's own database, not only the HTTP answers. For example, 30 simultaneous customers bought exactly 10 of 10 copies, and no purchase was lost or repeated when an order server was killed.

| Measurement (details in `docs/performance.md`) | Average |
|---|---|
| Query without cache / with cache | 4.46 ms / 2.07 ms |
| Purchase without cache / with cache | 44.29 ms / 44.74 ms |
| Invalidation message, sent once per write | 2.14 ms |
| Complete catalog update | 25.08 ms |
| Cache hit / miss after an invalidation | 1.44 ms / 4.43 ms |

Caching made queries **53.5% faster**, with a hit rate of 79.5%. It does not help purchases, because they are writes. Consistency costs about 2 ms per write, plus about 3 ms for the next reader of that book. All containers ran on one computer, so results on separate machines would differ.

The benchmark counted 301 invalidations for 300 updates. The most likely reason is that `catalog-2` was catching up at the moment of a write and invalidated the same version again. This is harmless: it can only cause one extra cache miss.

## 5. Known limitations

- Stock and orders do not share one transaction. If an order server crashes after the stock was lowered and the client never retries, the stock stays reduced without an order.
- Completed purchase keys are stored only on `catalog-1`, so they are lost if its disk is lost.
- The frontend is a single point of failure, as the assignment requires.
- The frontend sends at most 48 requests to the backends at once and answers 503 to the rest. This keeps threads free for invalidations.
- The first request after a container stops can take about 4 seconds, while its name lookup fails.
- There is no login, so any client can change prices or stock.

## 6. Possible improvements

- **Automatic failover of the primary:** use three catalogs and a majority vote, as in the Raft algorithm.
- **No unfinished purchases:** save the order as "pending" first, and let a background job finish or cancel it.
- **Faster catch-up:** send only the changes since the last known one instead of the whole list.
- **Security:** require a login for updates and a shared secret between services.

## 7. How to run it

Docker with Compose is required. In the project folder:

```bash
docker compose up -d --build --wait                    # start the store
curl http://127.0.0.1:5000/info/2                      # read a book
curl -X POST http://127.0.0.1:5000/purchase/2          # buy a book
python3 tests/test_system.py                           # run the 14 tests
python3 tests/benchmark.py                             # repeat the measurements
docker compose down                                    # stop, and keep the data
```

The tests and the benchmark use their own temporary containers and databases. The `README.md` describes every endpoint.
