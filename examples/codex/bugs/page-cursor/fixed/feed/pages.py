from dataclasses import dataclass

from feed.cursor import pack, unpack
from feed.order import Order, compare, in_order, place


@dataclass(frozen=True)
class Page:
    rows: list[dict]
    next: str | None
    prev: str | None


def page(rows: list[dict], order: Order, limit: int, cursor: str | None = None) -> Page:
    rows = in_order(rows, order)
    start = 0
    if cursor is not None:
        mark = unpack(cursor)
        sides = [compare(place(r, order), mark["at"], order) for r in rows]
        if mark["go"] == "next":
            start = sum(side <= 0 for side in sides)
        else:
            end = sum(side < 0 for side in sides)
            start = max(0, end - limit)
            limit = end - start
    cut = rows[start : start + limit]
    if not cut:
        return Page([], None, None)
    more = start + limit < len(rows)
    return Page(
        cut,
        next=pack({"go": "next", "at": place(cut[-1], order)}) if more else None,
        prev=pack({"go": "prev", "at": place(cut[0], order)}) if start else None,
    )
