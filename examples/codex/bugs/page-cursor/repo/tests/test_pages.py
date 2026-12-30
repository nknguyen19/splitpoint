from feed.pages import page

ROWS = [{"id": i, "created": 100 + i, "title": f"t{i}"} for i in range(5)]
NEWEST = [("created", "desc")]


def ids(p):
    return [r["id"] for r in p.rows]


def test_first_page():
    p = page(ROWS, NEWEST, 2)
    assert ids(p) == [4, 3]
    assert p.prev is None


def test_next_and_prev():
    first = page(ROWS, NEWEST, 2)
    second = page(ROWS, NEWEST, 2, first.next)
    assert ids(second) == [2, 1]
    third = page(ROWS, NEWEST, 2, second.next)
    assert ids(third) == [0]
    assert third.next is None
    assert ids(page(ROWS, NEWEST, 2, third.prev)) == [2, 1]
