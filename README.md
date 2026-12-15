# Bazar.com

**Distributed and Operating Systems, Fall 2026**
**Lab 2: Replication, Caching and Consistency**

Bazar.com is a small online bookstore built from REST microservices. Lab 1 created the store with three services. Lab 2 adds an in-memory cache, two replicas of each backend service, load balancing and cache consistency.

![Architecture](docs/architecture.svg)

| Service | Port | Responsibility |
|---|---|---|
| `frontend` | 5000 | Receives all requests. Contains the LRU cache and the load balancer |
| `catalog-1` (primary), `catalog-2` (backup) | 5001 | Books, prices and stock |
| `order-1`, `order-2` | 5002 | Purchases and the order list |

Each replica has its own SQLite database in its own Docker volume. Only the frontend can be reached from outside Docker.

## Run it

You need Docker with the Compose plugin.

```bash
docker compose up -d --build --wait
docker compose ps
```

All five containers should be `healthy`. The store is at `http://127.0.0.1:5000`.

```bash
docker compose logs --tail=50     # see what the services are doing
docker compose down               # stop, and keep all data
```

**Do not use `docker compose down -v`** unless you want to delete all books and orders.

## REST API

| Method and path | Purpose |
|---|---|
| `GET /search/<topic>` | Books of a topic |
| `GET /info/<id>` | Title, price, stock and version of a book |
| `POST /purchase/<id>` | Buy one copy |
| `PUT /update/<id>` | Change price or stock |
| `GET /cache/stats` | Cache contents, hits, misses and invalidations |
| `GET /replicas` | Which replicas are up, and how many requests each handled |

Examples:

```bash
curl "http://127.0.0.1:5000/search/distributed%20systems"
curl http://127.0.0.1:5000/info/2
curl -X POST -H "Idempotency-Key: my-order-1" http://127.0.0.1:5000/purchase/2
curl -X PUT -H "Content-Type: application/json" \
     -d '{"price": 45, "quantity_change": 5}' http://127.0.0.1:5000/update/2
```

The `Idempotency-Key` is optional. Sending a purchase again with the same key never buys a second copy. The `X-Served-By` response header shows who answered: `cache` or the name of a replica.

| Status | Meaning |
|---|---|
| 200 | Success |
| 400 | Invalid request |
| 404 | Book not found |
| 409 | Not enough stock |
| 503 | A service is unavailable or busy |
| 504 | The result of an update is unknown |

Services also use these internal paths: `/replicate`, `/orders`, `/health` and `/cache/invalidate/<id>`.

## Tests

```bash
python3 tests/test_cache.py       # the LRU cache alone, without Docker
python3 tests/test_system.py      # 14 tests on real containers
python3 tests/benchmark.py        # performance measurements
bash tests/demo.sh                # short demonstration on the running store
```

The system tests and the benchmark start their own temporary copy of the store on port 5050, so they never change your data. They need only Python's standard library.

`tests/test_concurrency.py` is the original Lab 1 test. It needs the `requests` package and exactly one copy of book 4 in stock.

## Documentation

| File | Content |
|---|---|
| [docs/lab2-design-report.pdf](docs/lab2-design-report.pdf) ([source](docs/lab2-design-report.md)) | Design, tradeoffs, limitations and improvements |
| [docs/performance.md](docs/performance.md) | Measurements, tables and graphs |
| [docs/test-results.txt](docs/test-results.txt) | Output of the 14 tests |
| [docs/lab2-sample-output.txt](docs/lab2-sample-output.txt) | Output of the running program |
| [docs/design-report.pdf](docs/design-report.pdf), [docs/sample-output.txt](docs/sample-output.txt) | Lab 1 report and output |

## Project structure

```text
Bazar.com/
├── frontend/       app.py, cache.py (LRU), balancer.py (round robin)
├── catalog/        app.py, database.py
├── order/          app.py, database.py
├── tests/          tests, benchmark and demonstration
├── docs/           reports and results
└── compose.yaml    the five services
```
