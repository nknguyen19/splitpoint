import copy
from typing import Any

from delta.paths import join


def diff(old: Any, new: Any, path: str = "") -> list[dict]:
    operations = []
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(old.keys() | new.keys()):
            if key not in new:
                operations.append({"op": "remove", "path": join(path, key)})
            elif key not in old:
                operations.append(_set(join(path, key), new[key]))
            else:
                operations += diff(old[key], new[key], join(path, key))
    elif isinstance(old, list) and isinstance(new, list):
        for i, item in enumerate(new):
            if i < len(old):
                operations += diff(old[i], item, join(path, i))
            else:
                operations.append(_set(join(path, i), item))
        for i in reversed(range(len(new), len(old))):
            operations.append({"op": "remove", "path": join(path, i)})
    elif type(old) is not type(new) or old != new:
        operations.append(_set(path, new))
    return operations


def _set(path: str, value: Any) -> dict:
    return {"op": "set", "path": path, "value": copy.deepcopy(value)}
