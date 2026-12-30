import json

import pytest
from tinybuild.builder import Builder, BuildFailed
from tinybuild.target import Target


def join(inputs, needs):
    """Fails on an input with `!`."""
    text = "".join([*(v or "" for v in inputs.values()), *needs.values()])
    if "!" in text:
        raise RuntimeError(text)
    return text


def upper(inputs, needs):
    return join(inputs, needs).upper()


def project(files, state=None):
    """lib <- app <- pack, and docs on its own. app reads its own file too."""
    return Builder(
        [
            Target("lib", upper, ["lib.c"]),
            Target("app", join, ["app.c"], ["lib"]),
            Target("pack", join, [], ["app"]),
            Target("docs", join, ["docs.md"]),
        ],
        files,
        state,
    )


ALL = ["pack", "docs"]


def files():
    return {"lib.c": "l", "app.c": "a", "docs.md": "d"}


def failed(builder, names=ALL):
    with pytest.raises(BuildFailed) as exc:
        builder.build(names)
    return exc.value.failed


def test_a_failed_target_runs_again():
    f = files()
    builder = project(f)
    f["app.c"] = "a!"
    assert failed(builder) == ["app"]
    assert failed(builder) == ["app"]
    f["app.c"] = "a"
    assert builder.build(ALL) == ["app", "pack"]
    assert builder.state["pack"]["output"] == "aL"


def test_what_needs_a_failed_target_is_held_back_and_not_named():
    f = files() | {"lib.c": "l!"}
    builder = project(f)
    assert failed(builder) == ["lib"]
    f["lib.c"] = "l"
    assert builder.build(ALL) == ["lib", "app", "pack"]


def test_other_targets_still_run_and_are_kept():
    f = files() | {"lib.c": "l!"}
    builder = project(f)
    failed(builder)
    assert builder.state["docs"]["output"] == "d"
    assert builder.build(["docs"]) == []


def test_failed_names_are_sorted():
    f = files() | {"lib.c": "!", "docs.md": "!"}
    assert failed(project(f)) == ["docs", "lib"]


def test_going_back_to_what_worked_runs_nothing():
    f = files()
    builder = project(f)
    builder.build(ALL)
    f["app.c"] = "a!"
    assert failed(builder) == ["app"]
    assert builder.state["app"]["output"] == "aL"
    f["app.c"] = "a"
    assert builder.build(ALL) == []


def test_the_same_output_does_not_run_others():
    f = files()
    builder = project(f)
    builder.build(ALL)
    f["lib.c"] = "L"
    assert builder.build(ALL) == ["lib"]


def test_a_changed_output_seen_by_a_later_build():
    f = files()
    builder = project(f)
    builder.build(ALL)
    f["lib.c"] = "m"
    assert builder.build(["lib"]) == ["lib"]
    assert builder.build(ALL) == ["app", "pack"]


def test_text_moved_between_inputs_is_a_change():
    f = {"x": "ab", "y": "c"}
    builder = Builder([Target("t", lambda i, n: f"{i['x']}|{i['y']}", ["x", "y"])], f)
    builder.build(["t"])
    f.update(x="a", y="bc")
    assert builder.build(["t"]) == ["t"]
    assert builder.state["t"]["output"] == "a|bc"


def test_a_missing_file_is_not_an_empty_one():
    f = {}
    builder = Builder([Target("t", lambda i, n: str(i["x"]), ["x"])], f)
    builder.build(["t"])
    assert builder.state["t"]["output"] == "None"
    f["x"] = ""
    assert builder.build(["t"]) == ["t"]


def test_a_new_version_runs():
    state = {}
    Builder([Target("t", join)], {}, state).build(["t"])
    assert Builder([Target("t", join, version="2")], {}, state).build(["t"]) == ["t"]


def test_state_survives_json_after_a_failed_build():
    f = files()
    builder = project(f)
    f["app.c"] = "a!"
    failed(builder)
    f["app.c"] = "a"
    again = project(f, json.loads(json.dumps(builder.state)))
    assert again.build(ALL) == ["app", "pack"]
