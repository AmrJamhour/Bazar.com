
import json
import logging
import os
import sqlite3
import time
from threading import Thread

import requests
from flask import Flask, jsonify, request
from urllib3.exceptions import NewConnectionError

from database import DB_PATH, apply_newer_books, init_db, read_all_books

app = Flask(__name__)

# Configure application logging
logging.basicConfig(level=logging.INFO)

FRONTEND_URL = os.environ.get(
    "FRONTEND_URL", "http://127.0.0.1:5000"
).rstrip("/")

# The primary decides the order of all writes. The backup forwards writes to it.
IS_PRIMARY = os.environ.get("CATALOG_ROLE", "primary") == "primary"

# Address of the other catalog replica (empty means there is none)
PEER_URL = os.environ.get("PEER_URL", "").rstrip("/")

SYNC_SECONDS = 5

# False while the peer is down, so writes do not wait for a dead replica
peer_is_up = True

# Initialize the catalog database
init_db()


# Tell the frontend to forget a book. Returns True only if it confirms.
def invalidate_cache(item_id, new_version):
    try:
        response = requests.post(
            f"{FRONTEND_URL}/cache/invalidate/{item_id}",
            json={"version": new_version},
            timeout=1
        )
        return response.status_code == 200

    except requests.RequestException:
        app.logger.exception("Cache invalidation failed: book %s", item_id)
        return False


# Copy a finished write to the other replica
def replicate(book):
    global peer_is_up

    if not PEER_URL or not peer_is_up:
        return

    try:
        requests.post(
            f"{PEER_URL}/replicate", json=[book], timeout=1
        ).raise_for_status()

        app.logger.info(
            "Replicated: book=%s, version=%s", book["id"], book["version"]
        )

    except requests.RequestException as error:
        # The write stays valid here. The peer catches up in sync_with_peer.
        peer_is_up = False
        app.logger.warning(
            "Replication failed: book=%s, version=%s (%s)",
            book["id"], book["version"], type(error).__name__
        )


# Fetch anything this replica missed while it was down or unreachable
def sync_with_peer():
    global peer_is_up

    try:
        response = requests.get(f"{PEER_URL}/replicate", timeout=2)
        response.raise_for_status()
        peer_is_up = True

        # Same rule as every write: no confirmed invalidation, no change.
        # Skipped books are tried again at the next check.
        ours = {book["id"]: book["version"] for book in read_all_books()}
        newer = [
            book for book in response.json()
            if book["version"] > ours.get(book["id"], 0)
            and invalidate_cache(book["id"], book["version"])
        ]
        changed = apply_newer_books(newer)

        if changed:
            app.logger.info("Caught up with peer: %s books changed", changed)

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


# The backup sends every write to the primary and returns its answer
def forward_to_primary(item_id, data):
    app.logger.info("Forwarding update to primary: book %s", item_id)

    try:
        response = requests.put(
            f"{PEER_URL}/update/{item_id}", json=data, timeout=7
        )
        return jsonify(response.json()), response.status_code

    except (requests.RequestException, ValueError) as error:
        app.logger.exception("Primary catalog unavailable")

        # If we never connected, the primary cannot have changed anything
        cause = getattr(error.args[0], "reason", None) if error.args else None

        if isinstance(error, requests.ConnectTimeout) or isinstance(
            cause, NewConnectionError
        ):
            return jsonify({
                "error": "Primary catalog unavailable, nothing changed"
            }), 503

        return jsonify({"error": "Update outcome unknown"}), 504


# Internal: the other replica reads our data (GET) or sends a write (POST).
# This only saves locally and never sends anything on, so no loops.
@app.route("/replicate", methods=["GET"])
def send_all_books():
    return jsonify(read_all_books()), 200


@app.route("/replicate", methods=["POST"])
def receive_books():
    changed = apply_newer_books(request.get_json())
    app.logger.info("Replica write received: %s books changed", changed)

    return jsonify({"changed": changed}), 200


# Used by the frontend to check that this replica can serve requests
@app.route("/health", methods=["GET"])
def health():
    with sqlite3.connect(DB_PATH, timeout=2) as conn:
        conn.execute("SELECT 1 FROM books LIMIT 1")

    return jsonify({"status": "ok"}), 200


# Search for books by topic
@app.route("/search/<topic>", methods=["GET"])
def search_books(topic):
    app.logger.info("Catalog search requested: %s", topic)

    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row

        books = conn.execute(
            """
            SELECT id, title
            FROM books
            WHERE LOWER(topic) = LOWER(?)
            ORDER BY id
            """,
            (topic,)
        ).fetchall()

    app.logger.info(
        "Catalog search completed: topic=%s, results=%s",
        topic, len(books)
    )

    return jsonify([dict(book) for book in books]), 200


# Get information about a specific book
@app.route("/info/<int:item_id>", methods=["GET"])
def book_info(item_id):
    app.logger.info("Catalog book info requested: %s", item_id)

    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row

        book = conn.execute(
            """
            SELECT id, title, topic, price, quantity, version
            FROM books
            WHERE id = ?
            """,
            (item_id,)
        ).fetchone()

    if book is None:
        app.logger.warning("Book not found: %s", item_id)
        return jsonify({"error": "Book not found"}), 404

    return jsonify(dict(book)), 200


# Update book price or stock quantity
@app.route("/update/<int:item_id>", methods=["PUT"])
def update_book(item_id):
    app.logger.info("Catalog update requested for book: %s", item_id)

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        app.logger.warning("Invalid JSON for book update: %s", item_id)
        return jsonify({"error": "A JSON object is required"}), 400

    allowed_fields = {"price", "quantity_change", "operation_id"}

    if not data or set(data) - allowed_fields:
        app.logger.warning("Invalid update fields for book: %s", item_id)
        return jsonify({"error": "Invalid update fields"}), 400

    price = data.get("price")
    quantity_change = data.get("quantity_change", 0)

    if "price" in data:
        if (
            isinstance(price, bool)
            or not isinstance(price, (int, float))
            or not (0 <= price < float("inf"))
        ):
            app.logger.warning("Invalid price for book: %s", item_id)
            return jsonify({"error": "Invalid price"}), 400

    if (
        isinstance(quantity_change, bool)
        or not isinstance(quantity_change, int)
    ):
        app.logger.warning("Invalid quantity change for book: %s", item_id)
        return jsonify(
            {"error": "Quantity change must be an integer"}
        ), 400

    if abs(quantity_change) > 1_000_000:
        return jsonify({"error": "Quantity change is too large"}), 400

    # Optional ID that makes this update safe to repeat
    operation_id = data.get("operation_id")

    if operation_id is not None and not isinstance(operation_id, str):
        return jsonify({"error": "Operation ID must be text"}), 400

    if not IS_PRIMARY:
        return forward_to_primary(item_id, data)

    with sqlite3.connect(DB_PATH, timeout=2) as conn:
        conn.row_factory = sqlite3.Row

        # Lock the write transaction before checking stock
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            app.logger.warning("Database busy, book %s not changed", item_id)
            return jsonify({"error": "Catalog busy, nothing changed"}), 503

        # Already done? Return the first result and change nothing.
        done = conn.execute(
            "SELECT book_id, result FROM operations WHERE id = ?",
            (operation_id,)
        ).fetchone()

        if done is not None:
            if done["book_id"] != item_id:
                return jsonify({
                    "error": "Operation ID was used for another book"
                }), 400

            app.logger.info("Repeated operation ignored: %s", operation_id)
            return jsonify(json.loads(done["result"])), 200

        book = conn.execute(
            "SELECT * FROM books WHERE id = ?",
            (item_id,)
        ).fetchone()

        if book is None:
            app.logger.warning(
                "Update failed, book not found: %s",
                item_id
            )
            return jsonify({"error": "Book not found"}), 404

        new_price = price if "price" in data else book["price"]
        new_quantity = book["quantity"] + quantity_change

        if new_quantity < 0:
            app.logger.warning(
                "Insufficient stock for book %s: current=%s, change=%s",
                item_id, book["quantity"], quantity_change
            )
            return jsonify({"error": "Insufficient stock"}), 409

        # Invalidate BEFORE writing. No confirmation means no write.
        new_version = book["version"] + 1

        if not invalidate_cache(item_id, new_version):
            return jsonify({
                "error": "Cache not invalidated, nothing changed"
            }), 503

        app.logger.info(
            "Invalidation confirmed: book=%s, version=%s",
            item_id, new_version
        )

        conn.execute(
            """
            UPDATE books
            SET price = ?, quantity = ?, version = ?
            WHERE id = ?
            """,
            (new_price, new_quantity, new_version, item_id)
        )

        updated_book = conn.execute(
            "SELECT * FROM books WHERE id = ?",
            (item_id,)
        ).fetchone()

        # Same transaction as the stock change: both are saved or neither
        if operation_id is not None:
            conn.execute(
                "INSERT INTO operations (id, book_id, result) VALUES (?, ?, ?)",
                (operation_id, item_id, json.dumps(dict(updated_book)))
            )

        conn.commit()

    app.logger.info(
        "Catalog book updated: id=%s, price=%s, quantity=%s, version=%s",
        item_id, updated_book["price"], updated_book["quantity"],
        updated_book["version"]
    )

    # Saved here and unlocked, so now copy it to the backup, then answer
    replicate(dict(updated_book))

    return jsonify(dict(updated_book)), 200


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001)
