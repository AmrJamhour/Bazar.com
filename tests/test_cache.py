"""Tests the LRU cache alone, without Docker or a network."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "frontend"))

from cache import LRUCache

cache = LRUCache(capacity=2)

assert cache.get(1) is None, "an empty cache must miss"

cache.put(1, "book 1", version=1)
cache.put(2, "book 2", version=1)
assert cache.get(1) == "book 1", "a saved book must hit"

# Book 1 was just used, so book 2 is now the least recently used
assert cache.put(3, "book 3", version=1) == (True, 2), "book 2 must be evicted"
assert cache.get(2) is None
assert cache.get(1) == "book 1"

stats = cache.stats()
assert stats["cached_books"] == [3, 1]
assert (stats["hits"], stats["misses"], stats["evictions"]) == (2, 2, 1)

print("LRU CACHE TEST PASSED")

# A slow reader fetched version 1, then a write moved book 1 to version 2
cache.invalidate(1, new_version=2)
assert cache.get(1) is None, "an invalidated book must miss"
assert cache.put(1, "old", version=1) == (False, None), "old data refused"
assert cache.get(1) is None
assert cache.put(1, "new", version=2)[0], "new data accepted"
assert cache.get(1) == "new"

print("INVALIDATION TEST PASSED")
