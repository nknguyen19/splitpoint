import pytest
from tinybuild.builder import Builder, BuildFailed
from tinybuild.target import Target


def join(inputs, needs):
    return "".join([*(v or "" for v in inputs.values()), *needs.values()])


def test_runs_only_what_changed():
    files = {"a.c": "a", "b.c": "b"}
    builder = Builder(
        [
            Target("a", join, ["a.c"]),
            Target("b", join, ["b.c"]),
            Target("app", join, needs=["a", "b"]),
        ],
        files,
    )
    assert builder.build(["app"]) == ["a", "b", "app"]
    assert builder.build(["app"]) == []
    files["b.c"] = "B"
    assert builder.build(["app"]) == ["b", "app"]
    assert builder.state["app"]["output"] == "aB"


def test_a_failed_target_is_named():
    def fail(inputs, needs):
        raise RuntimeError

    with pytest.raises(BuildFailed) as exc:
        Builder([Target("a", fail)], {}).build(["a"])
    assert exc.value.failed == ["a"]
