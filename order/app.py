import os
import sqlite3
import logging
import time
from threading import Thread
from uuid import uuid4

import requests
from flask import Flask, jsonify, request

from database import (
    DB_PATH, add_missing_orders, find_order, init_db, read_orders, save_order
)

app = Flask(__name__)

logging.basicConfig(level=logging.INFO)

CATALOG_URL = os.environ.get(
    "CATALOG_URL",
    "http://127.0.0.1:5001"
).rstrip("/")

# Address of the other order replica (empty means there is none)
PEER_URL = os.environ.get("PEER_URL", "").rstrip("/")

SYNC_SECONDS = 5

# False while the peer is down, so purchases do not wait for a dead replica
peer_is_up = True

init_db()


# Copy a saved order to the other replica
def replicate(order):
    global peer_is_up

    if not PEER_URL or not peer_is_up:
        return

    try:
        requests.post(
            f"{PEER_URL}/replicate", json=[order], timeout=1
        ).raise_for_status()

        app.logger.info("Replicated: order %s", order["id"])

    except requests.RequestException as error:
        # The order stays valid here. The peer catches up in sync_with_peer.
        peer_is_up = False
        app.logger.warning(
            "Replication failed: order %s (%s)",
            order["id"], type(error).__name__
        )


# Fetch orders this replica missed while it was down or unreachable
def sync_with_peer():
    global peer_is_up

    try:
        response = requests.get(f"{PEER_URL}/orders", timeout=2)
        response.raise_for_status()
        added = add_missing_orders(response.json())
        peer_is_up = True

        if added:
            app.logger.info("Caught up with peer: %s orders added", added)

    except (requests.RequestException, ValueError, sqlite3.Error) as error:
        peer_is_up = False
        app.logger.warning("Peer sync failed (%s)", type(error).__name__)


# Runs in the background. If startup waited for the peer instead, two
# replicas starting together would wait for each other (deadlock).
def sync_forever():
    while True:
        sync_with_peer()

        # Check a missing peer more often, so copying resumes quickly
        time.sleep(SYNC_SECONDS if peer_is_up else 1)


if PEER_URL:
    Thread(target=sync_forever, daemon=True).start()


# Used by the frontend to check that this replica can serve requests
@app.route("/health", methods=["GET"])
def health():
    with sqlite3.connect(DB_PATH, timeout=2) as conn:
        conn.execute("SELECT 1 FROM orders LIMIT 1")

    return jsonify({"status": "ok"}), 200


# List all orders. The other replica also uses this to catch up.
@app.route("/orders", methods=["GET"])
def list_orders():
    return jsonify(read_orders()), 200


# Internal: save orders sent by the other replica.
# This only saves locally and never sends anything on, so no loops.
@app.route("/replicate", methods=["POST"])
def receive_orders():
    added = add_missing_orders(request.get_json())
    app.logger.info("Replica orders received: %s added", added)

    return jsonify({"added": added}), 200


@app.route("/purchase/<int:item_id>", methods=["POST"])
def purchase_book(item_id):

    # The key identifies this purchase and becomes the order ID
    order_id = request.headers.get("Idempotency-Key") or str(uuid4())

    if len(order_id) > 64:
        return jsonify({"error": "Idempotency-Key is too long"}), 400

    # Step 1: Was this purchase already completed? Then do not buy again.
    order = find_order(order_id)

    if order is not None:
        if order["book_id"] != item_id:
            return jsonify({
                "error": "Idempotency-Key was used for another book"
            }), 400

        app.logger.info("Repeated purchase ignored: order %s", order_id)
        return jsonify({
            "message": f"bought book {order['book_title']}",
            "order_id": order_id,
            "book_id": item_id,
            "price": order["price"],
            "already_completed": True
        }), 200

    # Step 2: Ask Catalog for book information
    try:
        response = requests.get(
            f"{CATALOG_URL}/info/{item_id}",
            timeout=5
        )

        if response.status_code == 404:
            return jsonify({"error": "Book not found"}), 404

        response.raise_for_status()
        book = response.json()

    except (requests.RequestException, ValueError):
        app.logger.exception("Failed to query Catalog")
        return jsonify({
            "error": "Catalog service unavailable"
        }), 503

    # Step 3: Check stock. Even at zero we ask the Catalog, because an
    # earlier try of this same purchase may have taken the last copy.
    if book["quantity"] <= 0:
        app.logger.info("Stock of book %s is zero, confirming", item_id)

    # Step 4: Atomically check and decrement stock in Catalog.
    # The operation ID stops a retry from decrementing twice.
    try:
        update_response = requests.put(
            f"{CATALOG_URL}/update/{item_id}",
            json={"quantity_change": -1, "operation_id": order_id},
            timeout=8
        )

        if update_response.status_code == 409:
            return jsonify({"error": "Book out of stock"}), 409

        if update_response.status_code == 404:
            return jsonify({"error": "Book not found"}), 404

        # 503 means the Catalog changed nothing, so a retry is safe
        if update_response.status_code == 503:
            return jsonify({
                "error": "Purchase not completed, please try again"
            }), 503

        update_response.raise_for_status()
        updated_book = update_response.json()

    except (requests.RequestException, ValueError):
        app.logger.exception(
            "Catalog stock update failed or result is uncertain"
        )
        return jsonify({
            "error": "Purchase outcome uncertain; "
                     "retry with the same Idempotency-Key",
            "idempotency_key": order_id
        }), 503

    # Step 5: Save the order on disk, with the price at the time of sale
    try:
        save_order(
            order_id, item_id, updated_book["title"], updated_book["price"]
        )
        order = find_order(order_id)

    except sqlite3.Error:
        app.logger.exception(
            "Order logging failed after stock decrement"
        )
        return jsonify({
            "error": "Order could not be recorded; "
                     "retry with the same Idempotency-Key",
            "idempotency_key": order_id
        }), 500

    app.logger.info(
        "bought book %s (order %s)",
        order["book_title"],
        order_id
    )

    # Step 6: Copy the order to the other replica, then answer
    replicate(order)

    return jsonify({
        "message": f"bought book {order['book_title']}",
        "order_id": order_id,
        "book_id": item_id,
        "price": order["price"],
        "remaining_quantity": updated_book["quantity"]
    }), 200


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5002)
