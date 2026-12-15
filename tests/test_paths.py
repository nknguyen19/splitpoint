from splitpoint.paths import MISSING, items, read_path

ANSWER = {
    "verdict": "refund",
    "fault": None,
    "numbers": [{"value": 1.5}, {"value": 2}],
    "actions": [
        {"action": "retry_payment", "effect": [{"after": 96.0}, {"after": 150.0}]},
        {"action": "hold_order"},  # wait: no effect
    ],
}


def test_plain_and_nested_paths():
    assert read_path(ANSWER, "verdict") == "refund"
    assert read_path(ANSWER, "fault") is None  # null is a value, not a missing field
    assert read_path(ANSWER, "nope") is MISSING
    assert read_path(ANSWER, "verdict.x") is MISSING


def test_star_collects_from_every_item_and_flattens():
    assert read_path(ANSWER, "actions[*].action") == ["retry_payment", "hold_order"]
    assert read_path(ANSWER, "numbers[*].value") == [1.5, 2]


def test_strict_and_lenient_missing_keys():
    assert read_path(ANSWER, "actions[*].effect") is MISSING
    assert read_path(ANSWER, "actions[*].effect", strict=False) == [
        {"after": 96.0},
        {"after": 150.0},
    ]


def test_items():
    assert items("a") == ["a"] and items(["a", "b"]) == ["a", "b"] and items([]) == []
