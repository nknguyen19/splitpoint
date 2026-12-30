# loadcache

A cache in front of a slow loader, for programs with many threads.

1. `get(key)` returns the cached value. If there is none, it calls `loader(key)` and keeps the
   value for `ttl_s` seconds, counted from the end of the load.
2. Threads that ask for the same missing key at the same time share one load.
3. A slow load of one key never makes a `get` of another key wait.
4. When a load fails, every thread waiting for it gets the error. Errors are not kept: the next
   `get` loads again.
5. After `invalidate(key)` or `clear()` returns, no later `get` returns a value whose load
   started before it, even if that load is still running.
6. A loader may call `get` for other keys.

`loadcache/cache.py` is the cache, `loadcache/entry.py` is one stored value. Run the tests with
`pytest`.
