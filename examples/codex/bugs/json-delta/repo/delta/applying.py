import copy
from typing import Any

from delta.paths import parts


class DeltaError(ValueError):
    pass


def apply(doc: Any, operations: list[dict]) -> Any:
    doc = copy.deepcopy(doc)
    for operation in operations:
        path = parts(operation["path"])
        if not path:
            doc = operation["value"]
            continue
        holder = doc
        try:
            for key in path[:-1]:
                holder = holder[int(key) if isinstance(holder, list) else key]
            _change(holder, path[-1], operation)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise DeltaError(f"no such path: {operation['path']}") from exc
    return doc


def _change(holder: Any, key: str, operation: dict) -> None:
    where = int(key) if isinstance(holder, list) else key
    if operation["op"] == "remove":
        del holder[where]
    elif isinstance(holder, list) and where == len(holder):
        holder.append(operation["value"])
    else:
        holder[where] = operation["value"]
