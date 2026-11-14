# Bazar.com

**Distributed and Operating Systems — Fall 2026**
**Lab 1: Multi-tier Online Book Store**

Bazar.com is a distributed online bookstore using a two-tier architecture with three independent REST-based microservices: one Frontend service and two backend services, Catalog and Order. The project demonstrates service-to-service communication, persistent data storage, Docker-based deployment, and basic concurrency handling.

## 1. System Architecture

The application consists of three services:

| Service | Port | Responsibility |
|---|---|---|
| Frontend | 5000 | Entry point for client requests |
| Catalog | 5001 | Book information, search, prices, and stock |
| Order | 5002 | Purchase processing and order records |

The Frontend communicates with the Catalog and Order services using HTTP REST APIs. The Order service communicates with Catalog to retrieve book information and update stock.

The Catalog and Order services each maintain their own SQLite database, stored in persistent Docker named volumes.

Only the Frontend service is exposed to the host.

## 2. Technologies

- Python 3.14
- Flask
- Gunicorn
- SQLite
- Docker and Docker Compose
- HTTP REST APIs and JSON
- Git and GitHub

## 3. Project Structure

```text
Bazar.com/
├── catalog/
│   ├── app.py
│   ├── database.py
│   ├── Dockerfile
│   └── requirements.txt
├── order/
│   ├── app.py
│   ├── database.py
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/
│   ├── app.py
│   ├── Dockerfile
│   └── requirements.txt
├── tests/
│   └── test_concurrency.py
├── docs/
│   ├── design-report.md
│   └── sample-output.txt
├── compose.yaml
├── .gitignore
└── README.md
```

## 4. Requirements

Install Docker Engine with the Docker Compose plugin, or Docker Desktop with Linux container support.

Make sure Docker is running before starting the application.

A local Python virtual environment is optional for running the client-side concurrency test.

## 5. Running the Application

From the project directory, build and start the three services:

```bash
docker compose up -d --build
```

Verify that all services are running:

```bash
docker compose ps
```

The Frontend API is available at:

`http://127.0.0.1:5000`

View service logs:

```bash
docker compose logs --tail=50
```

Stop the application without deleting database data:

```bash
docker compose down
```

**Important:** Do not use `docker compose down -v` if you want to preserve the databases.

## 6. REST API Endpoints

### Search for Books

```http
GET /search/<topic>
```

Example:

```bash
curl "http://127.0.0.1:5000/search/distributed%20systems"
```

Returns books matching the requested topic.

### Retrieve Book Information

```http
GET /info/<item_id>
```

Example:

```bash
curl http://127.0.0.1:5000/info/2
```

Returns information including book ID, title, topic, price, and available quantity.

### Purchase a Book

```http
POST /purchase/<item_id>
```

Example:

```bash
curl -X POST http://127.0.0.1:5000/purchase/2
```

A successful purchase decreases the available quantity by one and creates an order record.

**Note:** Purchase requests modify persistent data.

### Update Catalog Information

The internal Catalog service provides:

```http
PUT /update/<item_id>
```

Example JSON request body:

```json
{
  "quantity_change": 5
}
```

The endpoint also supports updating a book's `price`.

Catalog is accessible to other containers through the internal Docker network, rather than directly through a published host port.

## 7. HTTP Status Codes

| Status | Meaning |
|---|---|
| 200 | Successful request |
| 400 | Invalid request data |
| 404 | Book not found |
| 409 | Insufficient stock or conflicting inventory update |

Other errors may occur if a dependent service is unavailable.

## 8. Running the Concurrency Test

The project includes:

`tests/test_concurrency.py`

The test sends two approximately simultaneous purchase requests for Book #4.

**Safety requirement:** The test runs only when Book #4 has exactly one available copy.

Install client test dependencies in a local Python environment if needed:

```bash
python -m pip install requests
```

Run the test:

```bash
python tests/test_concurrency.py
```

The expected result is one successful purchase, one rejected purchase, and final stock of zero.

The test modifies the inventory and order database. It should therefore be run against disposable test data or a controlled test environment, not against production data.

## 9. Persistence

The Catalog and Order SQLite databases are stored using Docker named volumes.

The application was tested by deleting and recreating the three containers without deleting their volumes. Existing book quantities and order records were preserved.

## 10. Test Results

The recorded two-request concurrency test produced:

- One successful purchase (`HTTP 200`)
- One rejected purchase (`HTTP 409`)
- Final inventory of zero for the tested book
- One additional completed order in the Order database

This demonstrates correct behavior for that test case; it does not establish correctness under every possible concurrent workload.

Additional execution examples are documented in:

`docs/sample-output.txt`

## 11. Design Documentation

The system architecture, implementation choices, persistence strategy, concurrency handling, trade-offs, limitations, and possible future improvements are described in:

`docs/design-report.md`

## 12. Known Limitations

Bazar.com is an educational prototype.

- Catalog stock updates and Order database inserts are not part of one distributed transaction.
- A failure between stock modification and order recording may cause inconsistent data.
- Purchase requests do not currently use idempotency keys.
- SQLite may become a bottleneck for workloads with many concurrent writes.
- Authentication, payment integration, and production-grade monitoring are outside the current implementation.

## 13. Future Improvements

Potential improvements include automated integration and failure tests, improved recovery from partial transactions, request idempotency, database scalability, health checks, and centralized logging.

## 14. Project Status

Lab 1 core functionality, Docker deployment, persistence verification, and a controlled concurrency test have been implemented.

Core REST operations, Docker deployment, database persistence, and controlled purchase concurrency have been verified. Execution evidence is provided in `docs/sample-output.txt`, with the final design report in `docs/design-report.pdf`.
