import copy
import re
from typing import Any

from delta.paths import parts

INDEX = re.compile(r"0|[1-9][0-9]*")


class DeltaError(ValueError):
    pass


def apply(doc: Any, operations: list[dict]) -> Any:
    doc = copy.deepcopy(doc)
    for operation in operations:
        path = parts(operation["path"])
        if not path:
            if operation["op"] == "remove":
                raise DeltaError("the whole document can't be removed")
            doc = copy.deepcopy(operation["value"])
            continue
        holder = doc
        try:
            for key in path[:-1]:
                holder = holder[_where(holder, key)]
            _change(holder, _where(holder, path[-1]), operation)
        except (KeyError, IndexError, TypeError) as exc:
            raise DeltaError(f"no such path: {operation['path']}") from exc
    return doc


def _where(holder: Any, key: str) -> str | int:
    if isinstance(holder, dict):
        return key
    if isinstance(holder, list) and INDEX.fullmatch(key):
        return int(key)
    raise KeyError(key)


def _change(holder: Any, where: str | int, operation: dict) -> None:
    if operation["op"] == "remove":
        del holder[where]
    elif isinstance(holder, list) and where == len(holder):
        holder.append(copy.deepcopy(operation["value"]))
    else:
        holder[where] = copy.deepcopy(operation["value"])
