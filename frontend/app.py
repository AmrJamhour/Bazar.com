import os
import logging
import requests

from flask import Flask, jsonify

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)

CATALOG_URL = os.environ.get(
    "CATALOG_URL", "http://127.0.0.1:5001"
).rstrip("/")

ORDER_URL = os.environ.get(
    "ORDER_URL", "http://127.0.0.1:5002"
).rstrip("/")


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

    return forward_request(
        CATALOG_URL,
        f"/info/{item_id}"
    )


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
