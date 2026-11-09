from flask import Flask, jsonify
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


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001)
