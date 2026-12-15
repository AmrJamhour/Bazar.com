import os
import sqlite3
import logging

import requests
from flask import Flask, jsonify

from database import DB_PATH, init_db

app = Flask(__name__)

logging.basicConfig(level=logging.INFO)

CATALOG_URL = os.environ.get(
    "CATALOG_URL",
    "http://127.0.0.1:5001"
).rstrip("/")

init_db()


@app.route("/purchase/<int:item_id>", methods=["POST"])
def purchase_book(item_id):

    # Step 1: Ask Catalog for book information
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

    # Step 2: Check stock
    if book["quantity"] <= 0:
        return jsonify({"error": "Book out of stock"}), 409

    # Step 3: Atomically decrement stock in Catalog
    try:
        update_response = requests.put(
            f"{CATALOG_URL}/update/{item_id}",
            json={"quantity_change": -1},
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
            "error": "Purchase outcome uncertain; check logs"
        }), 503

    # Step 4: Save the order on disk
    try:
        with sqlite3.connect(DB_PATH, timeout=10) as conn:
            cursor = conn.execute(
                """
                INSERT INTO orders
                    (book_id, book_title, price, status)
                VALUES (?, ?, ?, ?)
                """,
                (
                    item_id,
                    book["title"],
                    book["price"],
                    "completed"
                )
            )

            order_id = cursor.lastrowid
            conn.commit()

    except sqlite3.Error:
        app.logger.exception(
            "Order logging failed after stock decrement"
        )
        return jsonify({
            "error": "Order could not be recorded",
            "warning": "Stock may already have been reduced"
        }), 500

    app.logger.info(
        "bought book %s (order %s)",
        book["title"],
        order_id
    )

    return jsonify({
        "message": f"bought book {book['title']}",
        "order_id": order_id,
        "book_id": item_id,
        "price": book["price"],
        "remaining_quantity": updated_book["quantity"]
    }), 200


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5002)

