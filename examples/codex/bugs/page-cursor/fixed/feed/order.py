from functools import cmp_to_key

Order = list[tuple[str, str]]


def place(row: dict, order: Order) -> list:
    """The values that decide where a row goes."""
    return [*(row.get(field) for field, _ in order), row["id"]]


def compare(a: list, b: list, order: Order) -> int:
    for x, y, (_, direction) in zip(a, b, [*order, ("id", "asc")], strict=True):
        if x == y:
            continue
        if x is None or y is None:
            return 1 if x is None else -1
        return 1 if (x > y) == (direction == "asc") else -1
    return 0


def in_order(rows: list[dict], order: Order) -> list[dict]:
    by_place = cmp_to_key(lambda a, b: compare(a, b, order))
    return sorted(rows, key=lambda row: by_place(place(row, order)))
