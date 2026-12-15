import os
import logging
from threading import BoundedSemaphore
from uuid import uuid4

import requests
from flask import Flask, jsonify, request

from cache import LRUCache

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)

CATALOG_URL = os.environ.get(
    "CATALOG_URL", "http://127.0.0.1:5001"
).rstrip("/")

ORDER_URL = os.environ.get(
    "ORDER_URL", "http://127.0.0.1:5002"
).rstrip("/")

# The cache can be turned off to measure performance without it
CACHE_ENABLED = os.environ.get("CACHE_ENABLED", "true").lower() == "true"
cache = LRUCache(int(os.environ.get("CACHE_CAPACITY", "5")))

# At most 48 of the 64 threads may wait for a backend. The rest stay
# free, so an invalidation can always be answered (no deadlock).
backend_slots = BoundedSemaphore(48)


def forward_request(service_url, path, method="GET", body=None,
                    headers=None):
    if not backend_slots.acquire(blocking=False):
        return jsonify({"error": "Server busy, try again"}), 503

    try:
        response = requests.request(
            method,
            f"{service_url}{path}",
            json=body,
            headers=headers,
            timeout=20
        )

        data = response.json()

        return jsonify(data), response.status_code

    except requests.RequestException:
        app.logger.exception("Backend service unavailable")
        return jsonify({
            "error": "Backend service unavailable"
        }), 503

    except ValueError:
        app.logger.exception("Invalid backend response")
        return jsonify({
            "error": "Invalid backend response"
        }), 502

    finally:
        backend_slots.release()


@app.route("/search/<topic>", methods=["GET"])
def search(topic):
    app.logger.info("Search requested: %s", topic)

    return forward_request(
        CATALOG_URL,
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
            return jsonify(book), 200

        app.logger.info("Cache MISS: book %s", item_id)

    # Step 2: Not cached, so ask the Catalog
    response, status = forward_request(
        CATALOG_URL,
        f"/info/{item_id}"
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

    return forward_request(
        CATALOG_URL,
        f"/update/{item_id}",
        method="PUT",
        body=request.get_json(silent=True)
    )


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
        ORDER_URL,
        f"/purchase/{item_id}",
        method="POST",
        headers={"Idempotency-Key": key}
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
