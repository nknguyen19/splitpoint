from dataclasses import dataclass

from feed.cursor import pack, unpack
from feed.order import Order, in_order


@dataclass(frozen=True)
class Page:
    rows: list[dict]
    next: str | None
    prev: str | None


def page(rows: list[dict], order: Order, limit: int, cursor: str | None = None) -> Page:
    field, direction = order[0]
    rows = in_order(rows, order)
    if cursor is not None:
        place = unpack(cursor)
        forward = (place["go"] == "next") == (direction == "asc")
        if forward:
            rows = [r for r in rows if r[field] > place["value"]]
        else:
            rows = [r for r in rows if r[field] < place["value"]]
        rows = rows[:limit] if place["go"] == "next" else rows[-limit:]
    else:
        rows = rows[:limit]
    if not rows:
        return Page([], None, None)
    return Page(
        rows,
        next=pack({"go": "next", "value": rows[-1][field]}) if len(rows) == limit else None,
        prev=pack({"go": "prev", "value": rows[0][field]}) if cursor is not None else None,
    )
