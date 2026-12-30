Order = list[tuple[str, str]]


def in_order(rows: list[dict], order: Order) -> list[dict]:
    result = list(rows)
    for field, direction in reversed(order):
        result.sort(key=lambda row: row[field], reverse=direction == "desc")
    return result
