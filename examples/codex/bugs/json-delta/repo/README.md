# delta

The difference between two JSON documents, as Python values.

- `diff(old, new)` returns a list of operations.
- `apply(doc, operations)` returns the changed document.

An operation is `{"op": "set", "path": P, "value": V}` or `{"op": "remove", "path": P}`.

1. `apply(old, diff(old, new))` is `new`, for any two documents, with every type kept: `true` is
   not `1`, `1` is not `1.0`, and `null` is a value, not a missing one.
2. A path is `/` before each key or list index: `/a/0/b`. The whole document is the empty path.
   In a key, `~` is written `~0` and `/` is written `~1`. A key can be any string, also empty.
3. `diff` goes into objects and lists and names only what changed. What is the same gives no
   operation. Lists are compared index by index. A longer list gets its new items set at the end,
   a shorter one gets its last items removed.
4. Neither function changes its arguments, and the result of `apply` shares no list or object
   with them.
5. `apply` raises `DeltaError` for a path that does not exist. A `set` may add a new key to an
   object, or the next index to a list.

`delta/paths.py` handles paths, `delta/diffing.py` and `delta/applying.py` the rest. Run the
tests with `pytest`.
