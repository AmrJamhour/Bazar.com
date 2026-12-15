import os
import sqlite3
from pathlib import Path

DB_PATH = Path(
    os.environ.get(
        "ORDER_DB_PATH",
        str(Path(__file__).resolve().parent / "orders.db")
    )
)


def init_db():
    with sqlite3.connect(DB_PATH, timeout=10) as conn:
        # Two workers start together, so let only one set up at a time
        conn.execute("BEGIN IMMEDIATE")

        # Before Step 6, IDs were numbers (1, 2, 3...). Two replicas would
        # both create order 1, so IDs are now unique text.
        columns = conn.execute("PRAGMA table_info(orders)").fetchall()
        has_number_ids = any(
            row[1] == "id" and row[2] == "INTEGER" for row in columns
        )

        if has_number_ids:
            conn.execute("ALTER TABLE orders RENAME TO old_orders")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY,
                book_id INTEGER NOT NULL,
                book_title TEXT NOT NULL,
                price REAL NOT NULL CHECK(price >= 0),
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
                    DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Keep the earlier orders, with IDs such as "old-1"
        if has_number_ids:
            conn.execute("""
                INSERT INTO orders
                SELECT 'old-' || id, book_id, book_title, price,
                       status, created_at
                FROM old_orders
            """)
            conn.execute("DROP TABLE old_orders")

        conn.commit()

    print("Order database initialized successfully!")


def read_orders():
    with sqlite3.connect(DB_PATH, timeout=2) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute(
            "SELECT * FROM orders ORDER BY created_at, id"
        )]


def find_order(order_id):
    with sqlite3.connect(DB_PATH, timeout=2) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM orders WHERE id = ?", (order_id,)
        ).fetchone()
        return dict(row) if row else None


# Save a new order. An order that is already saved is left unchanged.
def save_order(order_id, book_id, title, price):
    with sqlite3.connect(DB_PATH, timeout=2) as conn:
        conn.execute("""
            INSERT OR IGNORE INTO orders
                (id, book_id, book_title, price, status)
            VALUES (?, ?, ?, ?, 'completed')
        """, (order_id, book_id, title, price))


# Save orders sent by the other replica, skipping those we already have
def add_missing_orders(orders):
    with sqlite3.connect(DB_PATH, timeout=2) as conn:
        conn.executemany("""
            INSERT INTO orders
                (id, book_id, book_title, price, status, created_at)
            VALUES
                (:id, :book_id, :book_title, :price, :status, :created_at)
            ON CONFLICT(id) DO NOTHING
        """, orders)

        return conn.total_changes


if __name__ == "__main__":
    init_db()
