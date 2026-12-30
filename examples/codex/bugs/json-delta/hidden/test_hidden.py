import copy
import json
import random

import pytest
from delta.applying import DeltaError, apply
from delta.diffing import diff


def text(doc):
    """Tells true from 1 and 1 from 1.0, which == does not."""
    return json.dumps(doc, sort_keys=True)


def check(old, new):
    old_text, new_text = text(old), text(new)
    operations = diff(old, new)
    assert text(apply(old, operations)) == new_text, (old, new, operations)
    assert (text(old), text(new)) == (old_text, new_text)
    return operations


def test_null_is_a_value():
    assert check({"a": 1}, {"a": None}) == [{"op": "set", "path": "/a", "value": None}]
    assert check({}, {"a": None}) == [{"op": "set", "path": "/a", "value": None}]
    assert check({"a": None}, {}) == [{"op": "remove", "path": "/a"}]
    assert check([], [None]) == [{"op": "set", "path": "/0", "value": None}]
    assert check({"a": None}, {"a": None}) == []


@pytest.mark.parametrize(
    ("old", "new"),
    [(True, 1), (0, False), (1, 1.0), ([{"a": 1}], [{"a": True}]), ({"a": [0]}, {"a": [False]})],
)
def test_types_are_kept(old, new):
    assert len(check(old, new)) == 1


def test_a_shorter_list():
    check([1, 2, 3, 4], [1])
    check({"a": [1, 2, 3]}, {"a": []})


@pytest.mark.parametrize("key", ["", "/", "a/b", "~", "~1", "~0", "~01", "0", " "])
def test_any_key(key):
    check({key: {"x": 1}}, {key: {"x": 2, key: 3}})
    check({key: 1, "z": 1}, {"z": 1})


def test_how_a_key_is_written():
    assert diff({}, {"a/b~c": 1}) == [{"op": "set", "path": "/a~1b~0c", "value": 1}]


def test_only_what_changed_is_named():
    old = {"a": [{"b": 1, "c": 2}, 5], "d": {"e": 1}}
    new = {"a": [{"b": 1, "c": 3}, 5], "d": {"e": 1}}
    assert diff(old, new) == [{"op": "set", "path": "/a/0/c", "value": 3}]


def test_nothing_is_shared():
    old, new = {"keep": [1]}, {"keep": [1], "add": {"x": [2]}}
    operations = diff(old, new)
    before = copy.deepcopy(operations)
    result = apply(old, operations)
    result["keep"].append(9)
    result["add"]["x"].append(9)
    assert (old, new, operations) == ({"keep": [1]}, {"keep": [1], "add": {"x": [2]}}, before)
    whole = {"op": "set", "path": "", "value": [1]}
    apply(0, [whole]).append(2)
    assert whole["value"] == [1]


@pytest.mark.parametrize(
    ("doc", "operation"),
    [
        ([1], {"op": "set", "path": "/2", "value": 0}),
        ([1], {"op": "remove", "path": "/1"}),
        ([1, 2], {"op": "remove", "path": "/-1"}),
        ([1, 2], {"op": "set", "path": "/-1", "value": 0}),
        ({"a": 1}, {"op": "set", "path": "/b/c", "value": 0}),
        ("text", {"op": "set", "path": "/0", "value": "x"}),
    ],
)
def test_a_path_that_does_not_exist(doc, operation):
    with pytest.raises(DeltaError):
        apply(doc, [operation])


def test_random_documents():
    rng = random.Random(5)

    def make(depth):
        kind = rng.randint(0, 9 if depth else 6)
        if kind <= 6:
            return [None, True, False, 0, 1, 1.0, "a"][kind]
        if kind == 7:
            return [make(depth - 1) for _ in range(rng.randint(0, 4))]
        return {k: make(depth - 1) for k in rng.sample(["", "a", "b/", "~", "0"], 3)}

    for _ in range(3000):
        check(make(3), make(3))
