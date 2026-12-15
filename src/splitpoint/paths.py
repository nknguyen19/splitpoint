"""Reads a field path such as `actions[*].effect` from a parsed JSON answer."""

from __future__ import annotations

from typing import Any

MISSING = object()


def read_path(value: Any, path: str, *, strict: bool = True) -> Any:
    """The value at `path`, or MISSING if any key on the way is absent.

    `a[*].b` reads `b` in every item of list `a` and returns the results as one flat list.
    With strict=False, items that lack a key are skipped instead (used by grounding).
    """
    current: list[Any] = [value]
    fanned = False
    for part in path.split("."):
        star = part.endswith("[*]")
        key = part.removesuffix("[*]")
        nxt: list[Any] = []
        for v in current:
            if not isinstance(v, dict) or key not in v:
                if strict:
                    return MISSING
                continue
            v = v[key]
            if star:
                if not isinstance(v, list):
                    if strict:
                        return MISSING
                    continue
                nxt.extend(v)
            else:
                nxt.append(v)
        current = nxt
        fanned = fanned or star
    if not fanned:
        return current[0] if current else MISSING
    return _flatten(current)


def items(value: Any) -> list[Any]:
    """A path's value as a list of items: a single value counts as a one-item list."""
    return value if isinstance(value, list) else [value]


def _flatten(values: list[Any]) -> list[Any]:
    out: list[Any] = []
    for v in values:
        out.extend(_flatten(v) if isinstance(v, list) else [v])
    return out
