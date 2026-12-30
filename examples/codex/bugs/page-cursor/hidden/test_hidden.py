import random

import pytest
from feed.pages import page

NEWEST = [("created", "desc")]


def ids(rows):
    return [r["id"] for r in rows]


def forward(rows, order, limit):
    pages, cursor = [], None
    while True:
        p = page(rows, order, limit, cursor)
        pages.append(p)
        assert len(pages) <= len(rows) + 1, "endless"
        if p.next is None:
            return pages
        cursor = p.next


def expected(rows, order):
    result = sorted(rows, key=lambda r: r["id"])
    for field, direction in reversed(order):
        have = [r for r in result if r.get(field) is not None]
        have.sort(key=lambda r: r[field], reverse=direction == "desc")
        result = have + [r for r in result if r.get(field) is None]
    return ids(result)


def test_equal_rows_are_all_shown_by_id():
    rows = [{"id": i, "created": 7} for i in (3, 1, 4, 2, 5)]
    pages = forward(rows, NEWEST, 2)
    assert [ids(p.rows) for p in pages] == [[1, 2], [3, 4], [5]]


def test_no_next_when_the_last_page_is_full():
    rows = [{"id": i, "created": i} for i in range(4)]
    assert [len(p.rows) for p in forward(rows, NEWEST, 2)] == [2, 2]


def test_missing_values_come_last_both_ways():
    rows = [{"id": 1, "created": None}, {"id": 2, "created": 5}, {"id": 3}, {"id": 4, "created": 9}]
    for direction, want in (("asc", [2, 4, 1, 3]), ("desc", [4, 2, 1, 3])):
        pages = forward(rows, [("created", direction)], 1)
        assert [i for p in pages for i in ids(p.rows)] == want


@pytest.mark.parametrize("seed", range(6))
def test_every_row_once_both_ways(seed):
    rng = random.Random(seed)
    for _ in range(60):
        rows = [
            {
                "id": i,
                "created": rng.choice([None, 1, 2, 3]),
                "title": rng.choice(["a", "b", None]),
            }
            for i in rng.sample(range(100), rng.randint(1, 12))
        ]
        order = rng.choice(
            [
                [("created", "desc")],
                [("created", "asc"), ("title", "desc")],
                [("title", "desc"), ("created", "desc")],
            ]
        )
        limit = rng.randint(1, 4)
        want = expected(rows, order)
        pages = forward(rows, order, limit)
        assert [i for p in pages for i in ids(p.rows)] == want
        assert pages[0].prev is None

        back, p = list(ids(pages[-1].rows)), pages[-1]
        while p.prev is not None:
            p = page(rows, order, limit, p.prev)
            back = ids(p.rows) + back
            assert p.next is not None
        assert back == want


def test_a_prev_page_is_the_rows_right_before():
    rows = [{"id": i, "created": 1} for i in range(7)]
    last = forward(rows, NEWEST, 3)[-1]
    assert ids(last.rows) == [6]
    assert ids(page(rows, NEWEST, 3, last.prev).rows) == [3, 4, 5]


def test_the_row_at_the_cursor_is_deleted():
    rows = [{"id": i, "created": 1} for i in range(5)]
    first = page(rows, NEWEST, 2)
    left = [r for r in rows if r["id"] != 1]
    second = page(left, NEWEST, 2, first.next)
    assert ids(second.rows) == [2, 3]
    assert ids(page(left, NEWEST, 2, second.prev).rows) == [0]


def test_a_new_row_before_the_cursor_does_not_repeat_others():
    rows = [{"id": i, "created": 1} for i in range(1, 5)]
    first = page(rows, NEWEST, 2)
    assert ids(page([*rows, {"id": 0, "created": 1}], NEWEST, 2, first.next).rows) == [3, 4]


def test_rows_are_not_changed_and_cursor_has_no_spaces():
    rows = [{"id": 2, "created": 1, "title": "a b"}, {"id": 1, "created": 1, "title": "c d"}]
    p = page(rows, [("title", "asc")], 1)
    assert ids(rows) == [2, 1]
    assert p.next and not any(c.isspace() for c in p.next)
