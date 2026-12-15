import os
import logging
from threading import BoundedSemaphore
from uuid import uuid4

import requests
from flask import Flask, jsonify, request

from balancer import RoundRobin, replica_name
from cache import LRUCache

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)

# Each service has its own balancer, so their turns are independent
catalogs = RoundRobin(
    os.environ.get("CATALOG_URLS", "http://127.0.0.1:5001")
)
orders = RoundRobin(
    os.environ.get("ORDER_URLS", "http://127.0.0.1:5002")
)

# The cache can be turned off to measure performance without it
CACHE_ENABLED = os.environ.get("CACHE_ENABLED", "true").lower() == "true"
cache = LRUCache(int(os.environ.get("CACHE_CAPACITY", "5")))

# At most 48 of the 64 threads may wait for a backend. The rest stay
# free, so an invalidation can always be answered (no deadlock).
backend_slots = BoundedSemaphore(48)


# Send a request to one replica. If it gives no answer, try the next one.
# This is safe for writes too, because every write carries a unique ID and
# the backends ignore an ID they have already completed.
def forward_request(balancer, path, method="GET", body=None,
                    headers=None, timeout=5, min_version=0):
    if not backend_slots.acquire(blocking=False):
        return jsonify({"error": "Server busy, try again"}), 503

    old_answer = None

    try:
        for url in balancer.choose():
            name = replica_name(url)

            try:
                result = requests.request(
                    method, f"{url}{path}",
                    json=body, headers=headers, timeout=timeout
                )
                data = result.json()

            except (requests.RequestException, ValueError) as error:
                app.logger.warning(
                    "FAILOVER: no answer from %s for %s %s (%s)",
                    name, method, path, type(error).__name__
                )

                if isinstance(error, requests.ConnectionError):
                    balancer.mark(url, False)
                continue

            balancer.count(url)
            app.logger.info("%s %s handled by %s", method, path, name)

            response = jsonify(data)
            response.headers["X-Served-By"] = name
            answer = (response, result.status_code)

            # This replica has not received the latest write yet
            if result.ok and min_version and data["version"] < min_version:
                app.logger.info("Old version from %s, trying another", name)
                old_answer = answer
                continue

            return answer

        # Nobody had the latest version: the write is still in progress, or
        # the replica that has it is down. An old answer beats no answer.
        if old_answer is not None:
            return old_answer

        return jsonify({"error": "Backend service unavailable"}), 503

    finally:
        backend_slots.release()


@app.route("/search/<topic>", methods=["GET"])
def search(topic):
    app.logger.info("Search requested: %s", topic)

    return forward_request(
        catalogs,
        f"/search/{requests.utils.quote(topic, safe='')}"
    )


@app.route("/info/<int:item_id>", methods=["GET"])
def info(item_id):
    app.logger.info("Book info requested: %s", item_id)

    # Step 1: Look in the cache first
    if CACHE_ENABLED:
        book = cache.get(item_id)

        if book is not None:
            app.logger.info("Cache HIT: book %s", item_id)
            response = jsonify(book)
            response.headers["X-Served-By"] = "cache"
            return response, 200

        app.logger.info("Cache MISS: book %s", item_id)

    # Step 2: Not cached, so ask the Catalog
    response, status = forward_request(
        catalogs,
        f"/info/{item_id}",
        min_version=cache.min_version(item_id)
    )

    # Step 3: Save only successful answers that are not already old
    if CACHE_ENABLED and status == 200:
        book = response.get_json()
        saved, evicted = cache.put(item_id, book, book["version"])

        if saved:
            app.logger.info("Cache INSERT: book %s", item_id)
        else:
            app.logger.info("Cache REFUSED old data: book %s", item_id)

        if evicted is not None:
            app.logger.info("Cache EVICT: book %s", evicted)

    return response, status


# Called by the Catalog before it changes a book
@app.route("/cache/invalidate/<int:item_id>", methods=["POST"])
def invalidate(item_id):
    data = request.get_json(silent=True)
    version = data.get("version") if isinstance(data, dict) else None

    if type(version) is not int:
        return jsonify({"error": "An integer version is required"}), 400

    cache.invalidate(item_id, version)
    app.logger.info("Cache INVALIDATE: book %s, version %s", item_id, version)

    return jsonify({"invalidated": item_id}), 200


# Change price or stock. This is a write, so it never uses the cache.
@app.route("/update/<int:item_id>", methods=["PUT"])
def update(item_id):
    app.logger.info("Update requested: %s", item_id)
    body = request.get_json(silent=True)

    # A unique ID makes the update safe to retry on the other replica
    if body and isinstance(body, dict):
        body.setdefault("operation_id", str(uuid4()))

    return forward_request(
        catalogs,
        f"/update/{item_id}",
        method="PUT",
        body=body,
        timeout=20
    )


# Used by Docker to check that the frontend can serve requests
@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"}), 200


# Show which replicas are up and how many requests each one handled
@app.route("/replicas", methods=["GET"])
def replicas():
    return jsonify({
        "catalog": catalogs.status(),
        "order": orders.status()
    }), 200


# Show what is in the cache, for testing and measurements
@app.route("/cache/stats", methods=["GET"])
def cache_stats():
    return jsonify({"enabled": CACHE_ENABLED, **cache.stats()}), 200


@app.route("/purchase/<int:item_id>", methods=["POST"])
def purchase(item_id):
    # The same key always means the same purchase, so a retry is safe
    key = request.headers.get("Idempotency-Key") or str(uuid4())
    app.logger.info("Purchase requested: %s (key %s)", item_id, key)

    return forward_request(
        orders,
        f"/purchase/{item_id}",
        method="POST",
        headers={"Idempotency-Key": key},
        timeout=20
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
