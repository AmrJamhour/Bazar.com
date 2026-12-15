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
        self.invalidations = 0
        self.min_versions = {}      # oldest version we may save, per book

    def get(self, key):
        with self.lock:
            if key not in self.items:
                self.misses += 1
                return None

            # This item was just used, so it becomes the newest
            self.items.move_to_end(key)
            self.hits += 1
            return self.items[key]

    def put(self, key, value, version):
        """Save an item. Returns (was it saved?, evicted key or None)."""
        with self.lock:
            # This answer was read before a write, so it is already old
            if version < self.min_versions.get(key, 0):
                return False, None

            self.items[key] = value
            self.items.move_to_end(key)

            if len(self.items) > self.capacity:
                # The first item is the least recently used
                old_key, _ = self.items.popitem(last=False)
                self.evictions += 1
                return True, old_key

            return True, None

    def min_version(self, key):
        """Oldest version that is still correct (0 if never changed)."""
        with self.lock:
            return self.min_versions.get(key, 0)

    def invalidate(self, key, new_version):
        """Remove an item and refuse any version older than new_version."""
        with self.lock:
            self.items.pop(key, None)
            self.min_versions[key] = max(
                new_version, self.min_versions.get(key, 0)
            )
            self.invalidations += 1

    def stats(self):
        with self.lock:
            return {
                "capacity": self.capacity,
                "cached_books": list(self.items),
                "hits": self.hits,
                "misses": self.misses,
                "evictions": self.evictions,
                "invalidations": self.invalidations
            }
