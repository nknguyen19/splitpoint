import json

from typer.testing import CliRunner

from splitpoint import gate
from splitpoint.cli import app
from splitpoint.gate import EXIT_HARNESS, EXIT_OK, EXIT_WORSE, Gate, TaskGate, check, judge
from tests.helpers import TOY_TASKS, simulated, toy

STABLE = (6, 6, 6, 6)  # passed_a, scored_a, passed_b, scored_b


def judged(*counts, max_drop=gate.MAX_DROP):
    g = Gate("v1", "v2", max_drop, [TaskGate(f"t{i}", *c) for i, c in enumerate(counts)])
    judge(g)
    return g


def test_no_change_passes():
    g = judged(*[STABLE] * 10, (3, 6, 3, 6))
    assert g.exit_code == EXIT_OK and g.change == 0 and g.worse == []


def test_one_task_that_stops_passing_fails():
    g = judged(*[STABLE] * 10, (6, 6, 0, 6))
    assert [t.task_id for t in g.worse] == ["t10"] and g.exit_code == EXIT_WORSE
    assert (g.tasks[10].klass("a"), g.tasks[10].klass("b")) == ("pass", "fail")


def test_one_task_cannot_beat_the_noise_at_k3():
    # 3/3 -> 0/3 is what one deal in 20 gives by luck, so neither test may count it.
    g = judged(*[(3, 3, 3, 3)] * 10, (3, 3, 0, 3))
    assert g.task_noise >= 100 and g.worse == [] and not g.dropped
    assert g.exit_code == EXIT_OK


def test_a_small_drop_on_many_tasks_fails_on_the_pooled_rate():
    g = judged(*[(6, 6, 5, 6)] * 20)
    assert g.worse == [] and g.dropped and g.exit_code == EXIT_WORSE


def test_max_drop_sets_how_big_a_pooled_drop_must_be():
    counts = [STABLE] * 100 + [(6, 6, 5, 6)] * 30  # -3.8 points, well beyond the noise
    assert -judged(*counts).change > judged(*counts).noise
    assert judged(*counts).exit_code == EXIT_OK
    assert judged(*counts, max_drop=2).exit_code == EXIT_WORSE


def test_a_fixed_task_is_better_and_passes():
    g = judged(*[STABLE] * 10, (0, 6, 6, 6))
    assert g.tasks[10].verdict == "better" and g.exit_code == EXIT_OK


def test_noise_is_the_same_every_time():
    counts = [(4, 6, 5, 6), (2, 6, 1, 6), (6, 6, 5, 6)] * 5
    assert judged(*counts).noise == judged(*counts).noise


def test_runs_that_cannot_be_compared_exit_2(tmp_path):
    a, b = toy(tmp_path, "v1", 2), toy(tmp_path, "v1", 2)
    assert check(a, b).exit_code == EXIT_OK

    manifest = json.loads((b / "manifest.json").read_text())
    manifest["metadata"]["data_hash"] = "other"
    (b / "manifest.json").write_text(json.dumps(manifest))
    assert check(a, b).exit_code == EXIT_HARNESS

    manifest = json.loads((a / "manifest.json").read_text())
    manifest["tasks"]["order-total"] = "changed"
    (a / "manifest.json").write_text(json.dumps(manifest))
    assert "order-total: the task file changed since the baseline" in check(a, b).errors

    assert "missing: the candidate did not run it" in check(a, b, ["missing"]).errors


def test_check_names_the_task_and_the_step(tmp_path):
    a, b = toy(tmp_path, "v1", 4), toy(tmp_path, "v2-tool", 4)
    result = CliRunner().invoke(app, ["check", str(a), str(b)], env={"COLUMNS": "200"})
    assert result.exit_code == EXIT_WORSE, result.output
    assert "pass → fail" in result.output
    assert "order-total  split at step 1, answers changed" in result.output
    assert "FAIL (exit 1): order-total got worse" in result.output

    same = CliRunner().invoke(app, ["check", str(a), str(a)], env={"COLUMNS": "200"})
    assert same.exit_code == EXIT_OK and "PASS (exit 0)" in same.output

    better = CliRunner().invoke(app, ["check", str(b), str(a)], env={"COLUMNS": "200"})
    assert better.exit_code == EXIT_OK
    assert "PASS (exit 0): no drop beyond the noise" in better.output  # not "no change"


def test_simulated_analyst_at_k6(tmp_path, monkeypatch):
    """No model calls. A/A passes, and fails once the noise rule is loosened on purpose; the
    data bug fails on the one task it touches."""
    v1 = simulated(tmp_path, "v1", 1, 6)
    v1_again = simulated(tmp_path, "v1", 2, 6)
    assert check(v1, v1_again).exit_code == EXIT_OK
    with monkeypatch.context() as m:
        m.setattr(gate, "ALPHA", 0.5)  # a noise level that half of all deals beat
        assert check(v1, v1_again).exit_code == EXIT_WORSE

    tool = check(v1, simulated(tmp_path, "v2-tool", 5, 6))
    assert [t.task_id for t in tool.worse] == ["riskiest-region"]


def test_run_then_check_in_one_command(tmp_path):
    baseline = toy(tmp_path, "v1", 4)
    args = [
        "run",
        "--agent",
        "splitpoint.examples.toy_agent.agent:make_agent",
        "--tasks",
        str(TOY_TASKS),
    ]
    args += ["-k", "4", "--task", "order-total", "--runs-dir", str(tmp_path)]
    args += ["--set", "backend=scripted", "--set", "model=scripted"]

    worse = args + ["--label", "v2", "--set", "variant=v2-tool", "--check-against", str(baseline)]
    result = CliRunner().invoke(app, worse, env={"COLUMNS": "200"})
    assert result.exit_code == EXIT_WORSE and "order-total got worse" in result.output

    # A missing baseline stops before any sample runs, so no model calls are spent.
    missing = args + ["--label", "v3", "--set", "variant=v1", "--check-against", "nope"]
    assert CliRunner().invoke(app, missing).exit_code == EXIT_HARNESS
    assert len(list(tmp_path.iterdir())) == 2
