import threading
import time
from collections.abc import Callable, Hashable
from typing import Any

from loadcache.entry import Entry


class Cache:
    def __init__(
        self,
        loader: Callable[[Hashable], Any],
        ttl_s: float,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._loader = loader
        self._ttl_s = ttl_s
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: dict[Hashable, Entry] = {}

    def get(self, key: Hashable) -> Any:
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and entry.fresh(self._clock()):
                return entry.value
        value = self._loader(key)
        with self._lock:
            self._entries[key] = Entry(value, self._clock() + self._ttl_s)
        return value

    def invalidate(self, key: Hashable) -> None:
        with self._lock:
            self._entries.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
