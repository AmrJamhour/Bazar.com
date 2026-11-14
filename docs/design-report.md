# Bazar.com — Distributed Online Book Store
## Lab 1: System Design Report

**Course:** Distributed and Operating Systems
**Project:** Bazar.com — Multi-tier Online Book Store
**Deployment:** Docker Compose with three Linux containers

### 1. Introduction

Bazar.com is a distributed online bookstore implemented using a two-tier web architecture with three independent microservices. The system allows clients to search for books by topic, retrieve information about a specific book, and purchase available books through REST APIs.

The main objective is to demonstrate communication between independently running services, persistent storage, and basic concurrent request handling.

The application consists of three services: Frontend, Catalog, and Order. Each service runs in its own Linux container managed by Docker Compose.

### 2. System Architecture

The architecture separates client-facing operations, book inventory management, and purchase processing.

```text
              HTTP Client
                   |
                   v
          +----------------+
          | Frontend       |
          | Port 5000      |
          +----------------+
             |          |
       HTTP REST     HTTP REST
             |          |
             v          v
      +-----------+  +-----------+
      | Catalog   |  | Order     |
      | Port 5001 |  | Port 5002 |
      +-----------+  +-----------+
             ^          |
             |          |
             +----------+
               HTTP REST

      Catalog SQLite   Order SQLite
       Persistent       Persistent
         Volume           Volume
```

**Frontend Service:** Acts as the entry point for external clients. It exposes search, book information, and purchase endpoints, forwarding requests to the appropriate backend services.

**Catalog Service:** Maintains book metadata, including identifiers, titles, topics, prices, and available quantities. It supports searching, retrieving book information, and updating prices or inventory.

**Order Service:** Processes purchase requests. It communicates with the Catalog service to verify availability and decrease stock, then records successful purchases in its own database.

The services communicate through HTTP REST interfaces using Docker Compose service names for internal networking.

### 3. REST API Design

| Service | Method | Endpoint | Purpose |
|---|---|---|---|
| Catalog | GET | `/search/<topic>` | Find books by topic |
| Catalog | GET | `/info/<item_id>` | Retrieve book details |
| Catalog | PUT | `/update/<item_id>` | Update price or inventory |
| Order | POST | `/purchase/<item_id>` | Purchase a book |
| Frontend | GET | `/search/<topic>` | Forward catalog search |
| Frontend | GET | `/info/<item_id>` | Forward book information |
| Frontend | POST | `/purchase/<item_id>` | Forward purchase request |

JSON is used for request and response bodies.

The API returns HTTP status codes to indicate success or failure. For example, successful operations return `200`, missing books return `404`, and purchases of unavailable books return `409`.

### 4. Database and Persistence Design

The system uses SQLite for lightweight persistent storage.

The Catalog database stores book identifiers, titles, topics, prices, and quantities. The Order database stores order identifiers, purchased book information, order status, and creation timestamps.

The two databases are maintained separately to preserve service responsibilities.

Docker named volumes store the database files outside the containers' writable layers. This allows the application data to survive container deletion and recreation.

Persistence was verified in the latest audit using `docker compose restart`: Book #1 retained a quantity of 9 and the Order database retained four completed records. An earlier container-recreation test is documented in `docs/sample-output.txt`.

### 5. Concurrency and Consistency

Multiple requests can be processed concurrently using Gunicorn workers.

Inventory modifications in the Catalog service use SQLite transactions, including `BEGIN IMMEDIATE`, to serialize competing database writes. Stock validation prevents updates that would produce a negative quantity.

A concurrency test was performed with one remaining copy of Book #4 and two approximately simultaneous purchase requests.

The observed results were:

- One purchase succeeded with HTTP `200`.
- One purchase was rejected with HTTP `409`.
- Final inventory became zero.
- Exactly one additional completed order was recorded.

This test demonstrates correct stock handling for the tested scenario, without claiming comprehensive concurrency correctness under all workloads.

### 6. Deployment and Execution

Docker Compose manages the application's three services and their internal network.

Each service has a separate Dockerfile and Python dependencies. Flask implements the REST endpoints, while Gunicorn serves the applications inside the containers.

Only the Frontend service is published to the host on port `5000`. The Catalog and Order services communicate internally using Docker networking.

To start the system:

```bash
docker compose up -d --build
```

To check the containers:

```bash
docker compose ps
```

To test a catalog request:

```bash
curl http://127.0.0.1:5000/info/2
```

To stop the system without removing persistent data:

```bash
docker compose down
```

Removing the named volumes will remove the persisted databases, so volume deletion should be avoided when data preservation is required.

### 7. Design Decisions and Trade-offs

**Service separation:** Dividing the application into Frontend, Catalog, and Order improves modularity and makes individual responsibilities easier to understand and maintain. However, it introduces network communication overhead and additional failure scenarios.

**REST communication:** HTTP and JSON provide a straightforward integration mechanism. The disadvantage is that synchronous communication makes dependent services sensitive to network delays and unavailability.

**SQLite:** SQLite is lightweight, easy to deploy, and sufficient for this laboratory prototype. However, it has limitations under high write contention and is not the preferred database for a large distributed production environment.

**Docker Compose:** Compose simplifies repeatable local deployment. It does not provide the advanced orchestration and automatic scaling capabilities of a production cluster.

### 8. Known Limitations

The current system is an educational prototype rather than a production-ready e-commerce platform.

Catalog stock decrement and Order database insertion are separate operations, not one distributed transaction. If a failure occurs between them, inventory and order records may become inconsistent.

The application also does not currently provide user authentication, payment processing, or a full administrative interface.

The recorded concurrency test covers one two-request scenario. Additional stress testing, failure injection, and repeated concurrent workloads are required to evaluate behavior under heavier loads.

### 9. Future Improvements

Potential improvements include introducing PostgreSQL for higher concurrent write workloads, adding request identifiers to avoid duplicate purchases during retries, and implementing compensation or reconciliation mechanisms for failures across services.

Additional improvements include automated integration tests, health checks, structured centralized logging, monitoring, and container orchestration for scaling beyond a single Docker Compose deployment.

### 10. Conclusion

Bazar.com demonstrates a functional three-service distributed bookstore with REST-based communication, persistent SQLite storage, and basic concurrency protection.

The implementation successfully ran inside three Docker containers, preserved data across container restarts, and handled the tested competing-purchase scenario without overselling.

The design also illustrates important distributed-systems trade-offs involving service isolation, database consistency, synchronous communication, and failure handling.
