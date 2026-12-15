import os
import logging
import requests

from flask import Flask, jsonify
from cache import LRUCache

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)

CATALOG_URL = os.environ.get(
    "CATALOG_URL", "http://127.0.0.1:5001"
).rstrip("/")

ORDER_URL = os.environ.get(
    "ORDER_URL", "http://127.0.0.1:5002"
).rstrip("/")

CACHE_ENABLED = os.environ.get("CACHE_ENABLED", "true").lower() == "true"
cache = LRUCache(int(os.environ.get("CACHE_CAPACITY", "5")))

def forward_request(service_url, path, method="GET"):
    try:
        response = requests.request(
            method,
            f"{service_url}{path}",
            timeout=10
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

    if CACHE_ENABLED:
        book = cache.get(item_id)

        if book is not None:
            app.logger.info("Cache HIT: book %s", item_id)
            return jsonify(book), 200

        app.logger.info("Cache MISS: book %s", item_id)

    response, status = forward_request(
        CATALOG_URL,
        f"/info/{item_id}"
    )

    if CACHE_ENABLED and status == 200:
        evicted = cache.put(item_id, response.get_json())
        app.logger.info("Cache INSERT: book %s", item_id)

        if evicted is not None:
            app.logger.info("Cache EVICT: book %s", evicted)

    return response, status


@app.route("/cache/stats", methods=["GET"])
def cache_stats():
    return jsonify({"enabled": CACHE_ENABLED, **cache.stats()}), 200


@app.route("/purchase/<int:item_id>", methods=["POST"])
def purchase(item_id):
    app.logger.info("Purchase requested: %s", item_id)

    return forward_request(
        ORDER_URL,
        f"/purchase/{item_id}",
        method="POST"
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
