from typing import Any

from delta.paths import join


def diff(old: Any, new: Any, path: str = "") -> list[dict]:
    if old == new:
        return []
    if isinstance(old, dict) and isinstance(new, dict):
        operations = []
        for key in sorted(old.keys() | new.keys()):
            if new.get(key) is None:
                operations.append({"op": "remove", "path": join(path, key)})
            else:
                operations += diff(old.get(key), new[key], join(path, key))
        return operations
    if isinstance(old, list) and isinstance(new, list):
        operations = []
        for i in range(max(len(old), len(new))):
            if i >= len(new):
                operations.append({"op": "remove", "path": join(path, i)})
            else:
                operations += diff(old[i] if i < len(old) else None, new[i], join(path, i))
        return operations
    return [{"op": "set", "path": path, "value": new}]
