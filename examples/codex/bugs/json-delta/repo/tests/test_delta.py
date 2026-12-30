import pytest
from delta.applying import DeltaError, apply
from delta.diffing import diff


def test_nested_change():
    old = {"a": {"b": 1, "c": [1, 2]}, "d": 3}
    new = {"a": {"b": 2, "c": [1, 5]}, "e": 4}
    operations = diff(old, new)
    assert {"op": "set", "path": "/a/c/1", "value": 5} in operations
    assert {"op": "remove", "path": "/d"} in operations
    assert apply(old, operations) == new


def test_same_document():
    assert diff({"a": [1, 2]}, {"a": [1, 2]}) == []


def test_missing_path():
    with pytest.raises(DeltaError):
        apply({"a": 1}, [{"op": "remove", "path": "/b"}])
