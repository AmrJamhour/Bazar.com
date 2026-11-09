from flask import Flask, jsonify, request
import sqlite3

from database import DB_PATH, init_db

app = Flask(__name__)

# Initialize the catalog database
init_db()


# Search for books by topic
@app.route("/search/<topic>", methods=["GET"])
def search_books(topic):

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

    return jsonify([dict(book) for book in books]), 200


# Get information about a specific book
@app.route("/info/<int:item_id>", methods=["GET"])
def book_info(item_id):

    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row

        book = conn.execute(
            """
            SELECT id, title, topic, price, quantity
            FROM books
            WHERE id = ?
            """,
            (item_id,)
        ).fetchone()

    if book is None:
        return jsonify({"error": "Book not found"}), 404

    return jsonify(dict(book)), 200


# Update book price or stock quantity
@app.route("/update/<int:item_id>", methods=["PUT"])
def update_book(item_id):

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({"error": "A JSON object is required"}), 400

    allowed_fields = {"price", "quantity_change"}

    if not data or set(data) - allowed_fields:
        return jsonify({"error": "Invalid update fields"}), 400

    price = data.get("price")
    quantity_change = data.get("quantity_change", 0)

    if "price" in data:
        if (isinstance(price, bool)
                or not isinstance(price, (int, float))
                or not (0 <= price < float("inf"))):
            return jsonify({"error": "Invalid price"}), 400

    if (isinstance(quantity_change, bool)
            or not isinstance(quantity_change, int)):
        return jsonify({"error": "Quantity change must be an integer"}), 400

    with sqlite3.connect(DB_PATH, timeout=10) as conn:
        conn.row_factory = sqlite3.Row

        # Lock the write transaction before checking stock
        conn.execute("BEGIN IMMEDIATE")

        book = conn.execute(
            "SELECT * FROM books WHERE id = ?",
            (item_id,)
        ).fetchone()

        if book is None:
            return jsonify({"error": "Book not found"}), 404

        new_price = price if "price" in data else book["price"]
        new_quantity = book["quantity"] + quantity_change

        if new_quantity < 0:
            return jsonify({"error": "Insufficient stock"}), 409

        conn.execute(
            """
            UPDATE books
            SET price = ?, quantity = ?
            WHERE id = ?
            """,
            (new_price, new_quantity, item_id)
        )

        updated_book = conn.execute(
            "SELECT * FROM books WHERE id = ?",
            (item_id,)
        ).fetchone()

        conn.commit()

    return jsonify(dict(updated_book)), 200
if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001)
