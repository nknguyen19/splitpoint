import json
from pathlib import Path

from typer.testing import CliRunner

from splitpoint.cli import app

cli = CliRunner()
TOY_TASKS = Path(__file__).parent.parent / "src" / "splitpoint" / "examples" / "toy_agent" / "tasks"


def test_validate_toy_tasks():
    result = cli.invoke(app, ["validate", str(TOY_TASKS)])
    assert result.exit_code == 0, result.output
    assert "13 tasks OK" in result.output


def test_validate_reports_bad_tasks(tmp_path):
    (tmp_path / "bad.yaml").write_text(
        "id: bad\ninput: x\nexpect: {final_answer: {type: numeric}}\n"
    )
    result = cli.invoke(app, ["validate", str(tmp_path)])
    assert result.exit_code == 2
    assert "needs a value" in result.output


def test_run_then_show(tmp_path):
    task = tmp_path / "t.yaml"
    task.write_text("id: hello\ninput: hi\n")
    runs = tmp_path / "runs"
    result = cli.invoke(
        app,
        [
            "run",
            "--agent",
            "tests.fake_agents:make_agent",
            "--tasks",
            str(task),
            "--label",
            "v1",
            "-k",
            "1",
            "--set",
            "kind=echo",
            "--runs-dir",
            str(runs),
        ],
    )
    assert result.exit_code == 0, result.output
    (run_dir,) = runs.iterdir()

    shown = cli.invoke(app, ["show", run_dir.name, "hello", "--runs-dir", str(runs)])
    assert shown.exit_code == 0, shown.output
    assert "answer 42" in shown.output


def test_resume_finishes_a_stopped_run(tmp_path):
    task = tmp_path / "t.yaml"
    task.write_text("id: hello\ninput: hi\n")
    runs = tmp_path / "runs"
    args = ["--agent", "tests.fake_agents:make_agent", "--tasks", str(task), "--label", "v1"]
    cli.invoke(app, ["run", *args, "-k", "2", "--runs-dir", str(runs)])
    (run_dir,) = runs.iterdir()
    (run_dir / "traces/hello/1.json").unlink()

    result = cli.invoke(app, ["resume", run_dir.name, "--runs-dir", str(runs)])
    assert result.exit_code == 0, result.output
    assert "hello #1" in result.output and "hello #0" not in result.output
    assert "(1 missing sample run: 1 ok)" in " ".join(result.output.split())
    assert (run_dir / "traces/hello/1.json").exists()

    again = cli.invoke(app, ["resume", run_dir.name, "--runs-dir", str(runs)])
    assert again.exit_code == 2 and "nothing is missing" in again.output


def test_run_with_bad_agent_ref_exits_2(tmp_path):
    task = tmp_path / "t.yaml"
    task.write_text("id: hello\ninput: hi\n")
    result = cli.invoke(
        app,
        [
            "run",
            "--agent",
            "nope",
            "--tasks",
            str(task),
            "--label",
            "v1",
            "--runs-dir",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 2


def test_schema_export(tmp_path):
    result = cli.invoke(app, ["schema", "--out", str(tmp_path)])
    assert result.exit_code == 0, result.output
    trace_schema = json.loads((tmp_path / "trace.schema.json").read_text())
    assert "steps" in trace_schema["properties"]


def test_run_then_score_the_scripted_toy_agent(tmp_path):
    runs = tmp_path / "runs"
    args = [
        "run",
        "--agent",
        "splitpoint.examples.toy_agent.agent:make_agent",
        "--tasks",
        str(TOY_TASKS),
    ]
    args += ["--label", "v2-tool", "-k", "1", "--runs-dir", str(runs)]
    for setting in ("backend=scripted", "model=scripted", "variant=v2-tool"):
        args += ["--set", setting]
    assert cli.invoke(app, args).exit_code == 0

    run_dir = next(runs.iterdir())
    result = cli.invoke(app, ["score", str(run_dir)])
    assert result.exit_code == 0, result.output
    assert "order-total #0  final_answer: expected 1158.5" in result.output
    scores = json.loads((run_dir / "scores.json").read_text())
    assert len(scores["samples"]) == 13 and scores["warnings"] == []


def test_score_needs_tasks_for_a_run_that_does_not_record_them(tmp_path):
    runs = tmp_path / "runs"
    task = tmp_path / "t.yaml"
    task.write_text("id: hello\ninput: hi\nexpect: {final_answer: {type: exact, value: '42'}}\n")
    args = ["run", "--agent", "tests.fake_agents:make_agent", "--tasks", str(task)]
    assert (
        cli.invoke(app, [*args, "--label", "v1", "-k", "1", "--runs-dir", str(runs)]).exit_code == 0
    )
    run_dir = next(runs.iterdir())
    manifest = json.loads((run_dir / "manifest.json").read_text())
    manifest.pop("tasks_path")  # as written before tasks_path existed
    (run_dir / "manifest.json").write_text(json.dumps(manifest))

    assert cli.invoke(app, ["score", str(run_dir)]).exit_code == 2
    task.write_text(task.read_text() + "tags: [edited]\n")
    result = cli.invoke(app, ["score", str(run_dir), "--tasks", str(task)])
    assert result.exit_code == 0, result.output
    assert "task file changed since the run" in result.output


def test_diff_names_the_changed_lookup(tmp_path):
    runs = tmp_path / "runs"
    for variant in ("v1", "v2-tool"):
        args = [
            "run",
            "--agent",
            "splitpoint.examples.toy_agent.agent:make_agent",
            "--tasks",
            str(TOY_TASKS),
        ]
        args += ["--label", variant, "-k", "1", "--runs-dir", str(runs)]
        for setting in ("backend=scripted", "model=scripted", f"variant={variant}"):
            args += ["--set", setting]
        assert cli.invoke(app, args).exit_code == 0
    a, b = sorted(runs.iterdir(), key=lambda p: p.name.endswith("v2-tool"))

    result = cli.invoke(app, ["diff", str(a), str(b)], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert "order-total  same call, different result" in result.output
    assert "price: 289 → 279" in result.output
    assert "13 tasks compared: 9 same path, 4 differ" in result.output

    same = cli.invoke(app, ["diff", str(a), str(a)], env={"COLUMNS": "200"})
    assert "v1 (A)" in same.output and "13 same path, 0 differ" in same.output


def test_diff_of_many_samples_names_the_split(tmp_path):
    runs = tmp_path / "runs"
    for variant in ("v1", "v2-tool"):
        args = [
            "run",
            "--agent",
            "splitpoint.examples.toy_agent.agent:make_agent",
            "--tasks",
            str(TOY_TASKS),
        ]
        args += ["--label", variant, "-k", "4", "--task", "order-total", "--runs-dir", str(runs)]
        for setting in ("backend=scripted", "model=scripted", f"variant={variant}"):
            args += ["--set", setting]
        assert cli.invoke(app, args).exit_code == 0
    a, b = sorted(runs.iterdir(), key=lambda p: p.name.endswith("v2-tool"))

    result = cli.invoke(app, ["diff", str(a), str(b)], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    assert "4 samples a task" in result.output
    assert "order-total  split at step 1, answers changed" in result.output
    assert "v1 0/4  v2-tool 4/4  same call" in result.output
    assert "1 task compared: 1 split (1 with answers changed)" in result.output

    one = cli.invoke(app, ["diff", str(a), str(b), "--sample-b", "3"], env={"COLUMNS": "200"})
    assert "sample 3" in one.output and "same call, different result" in one.output


def test_demo_tells_luck_from_a_planted_bug(tmp_path):
    result = cli.invoke(app, ["demo", "--runs-dir", str(tmp_path)], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    first, second = result.output.split("2. v2, with a planted bug")
    assert "PASS (exit 0)" in first
    assert "FAIL (exit 1): order-total, trap-total-stock-value got worse" in second
    assert '"1158.5" ×1 ✗ tool_calls' in second  # a slip: right answer, calculator skipped


def test_plan_usage_shows_the_range_each_window_moved():
    from types import SimpleNamespace as NS

    from splitpoint.cli import _plan_usage

    traces = [
        NS(plan_usage={"five_hour": 0.05, "seven_day": 0.4}),
        NS(plan_usage={"five_hour": 0.07, "seven_day": 0.4}),
        NS(plan_usage={}),  # a fake model reports nothing
    ]
    assert _plan_usage(traces) == "five_hour 5–7%, seven_day 40%"
    assert _plan_usage([NS(plan_usage={})]) == ""
