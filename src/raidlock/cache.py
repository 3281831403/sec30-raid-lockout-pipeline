"""Bounded store for assembled answer lists.

Keys are the full triple a caller asks with.  When a new key arrives at a full
store the least recently used resident leaves.  A store with capacity zero
keeps nothing at all.

A stored list is never handed out by reference, neither on store nor on fetch:
a caller that edits its result cannot poison the next answer, and the store
never keeps the very list a caller still owns.
"""

from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy


class Cache:
    """A small key/value store with a resident cap."""

    def __init__(self, capacity=8):
        self.capacity = max(0, int(capacity))
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0

    def fetch(self, key):
        """Return a private copy of the stored answer, or ``None`` on a miss."""
        if key in self._data:
            self.hits += 1
            self._data.move_to_end(key)
            return deepcopy(self._data[key])
        self.misses += 1
        return None

    def store(self, key, hits):
        """Keep a private copy of the answer; nothing is kept at capacity 0."""
        if self.capacity == 0:
            return
        if key not in self._data and len(self._data) >= self.capacity:
            self._data.popitem(last=False)
        self._data[key] = deepcopy(hits)

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return list(self._data)
