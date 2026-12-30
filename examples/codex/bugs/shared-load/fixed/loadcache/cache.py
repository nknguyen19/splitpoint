import threading
import time
from collections.abc import Callable, Hashable
from concurrent.futures import Future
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
        self._loads: dict[Hashable, Future] = {}

    def get(self, key: Hashable) -> Any:
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and entry.fresh(self._clock()):
                return entry.value
            load = self._loads.get(key)
            mine = load is None
            if load is None:
                load = self._loads[key] = Future()
        if not mine:
            return load.result()
        try:
            value = self._loader(key)
        except BaseException as exc:
            with self._lock:
                self._current(key, load)
            load.set_exception(exc)
            raise
        with self._lock:
            if self._current(key, load):
                self._entries[key] = Entry(value, self._clock() + self._ttl_s)
        load.set_result(value)
        return value

    def _current(self, key: Hashable, load: Future) -> bool:
        """Ends the load. False when the key was dropped since the load started."""
        if self._loads.get(key) is not load:
            return False
        del self._loads[key]
        return True

    def invalidate(self, key: Hashable) -> None:
        with self._lock:
            self._entries.pop(key, None)
            self._loads.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._loads.clear()
