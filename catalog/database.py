import os
import sqlite3
from pathlib import Path

DB_PATH = Path(
    os.environ.get(
        "CATALOG_DB_PATH",
        str(Path(__file__).resolve().parent / "books.db")
    )
)

BOOKS = [
    (1, "How to get a good grade in DOS in 40 minutes a day",
     "distributed systems", 50, 10),

    (2, "RPCs for Noobs",
     "distributed systems", 50, 5),

    (3, "Xen and the Art of Surviving Undergraduate School",
     "undergraduate school", 40, 8),

    (4, "Cooking for the Impatient Undergrad",
     "undergraduate school", 30, 12),

    (5, "How to finish Project 3 on time",
     "distributed systems", 45, 10),

    (6, "Why theory classes are so hard.",
     "undergraduate school", 35, 10),

    (7, "Spring in the Pioneer Valley",
     "undergraduate school", 25, 10)
]


def init_db():
    with sqlite3.connect(DB_PATH, timeout=10) as conn:
        # Two workers start together, so let only one set up at a time
        conn.execute("BEGIN IMMEDIATE")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS books (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                topic TEXT NOT NULL,
                price REAL NOT NULL CHECK(price >= 0),
                quantity INTEGER NOT NULL CHECK(quantity >= 0)
            )
        """)

        # Databases created before Step 4 have no version column, so add it
        columns = [row[1] for row in conn.execute("PRAGMA table_info(books)")]

        if "version" not in columns:
            conn.execute(
                "ALTER TABLE books ADD COLUMN version INTEGER NOT NULL DEFAULT 1"
            )

        conn.executemany("""
            INSERT OR IGNORE INTO books
            (id, title, topic, price, quantity)
            VALUES (?, ?, ?, ?, ?)
        """, BOOKS)

        # Updates already done, so a repeated request is not applied twice
        conn.execute("""
            CREATE TABLE IF NOT EXISTS operations (
                id TEXT PRIMARY KEY,
                book_id INTEGER NOT NULL,
                result TEXT NOT NULL
            )
        """)

        conn.commit()

    print("Catalog database initialized successfully!")


# Every row of this replica, used by the other replica to catch up
def read_all_books():
    with sqlite3.connect(DB_PATH, timeout=2) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute("SELECT * FROM books")]


# Save rows sent by the other replica, but only if they are newer than ours.
# Duplicates and late messages have an old version, so they change nothing.
def apply_newer_books(books):
    with sqlite3.connect(DB_PATH, timeout=2) as conn:
        conn.executemany("""
            INSERT INTO books (id, title, topic, price, quantity, version)
            VALUES (:id, :title, :topic, :price, :quantity, :version)
            ON CONFLICT(id) DO UPDATE SET
                title = excluded.title,
                topic = excluded.topic,
                price = excluded.price,
                quantity = excluded.quantity,
                version = excluded.version
            WHERE excluded.version > books.version
        """, books)

        return conn.total_changes


if __name__ == "__main__":
    init_db()

