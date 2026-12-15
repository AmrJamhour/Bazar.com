from collections import OrderedDict
from threading import Lock


class LRUCache:
    """In-memory cache that removes the Least Recently Used item when full."""

    def __init__(self, capacity):
        self.capacity = capacity
        self.items = OrderedDict()  # oldest first, newest last
        self.lock = Lock()          # one thread at a time
        self.hits = 0
        self.misses = 0
        self.evictions = 0

    def get(self, key):
        with self.lock:
            if key not in self.items:
                self.misses += 1
                return None

            # This item was just used, so it becomes the newest
            self.items.move_to_end(key)
            self.hits += 1
            return self.items[key]

    def put(self, key, value):
        """Save an item. Returns the removed key, or None."""
        with self.lock:
            self.items[key] = value
            self.items.move_to_end(key)

            if len(self.items) > self.capacity:
                # The first item is the least recently used
                old_key, _ = self.items.popitem(last=False)
                self.evictions += 1
                return old_key

            return None

    def stats(self):
        with self.lock:
            return {
                "capacity": self.capacity,
                "cached_books": list(self.items),
                "hits": self.hits,
                "misses": self.misses,
                "evictions": self.evictions
            }
