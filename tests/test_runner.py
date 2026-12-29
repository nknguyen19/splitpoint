from pathlib import Path

import pytest

from splitpoint import runner
from splitpoint.storage import read_manifest, read_traces, trace_path, write_model
from tests import fake_agents

AGENT = "tests.fake_agents:make_agent"


@pytest.fixture
def tasks_dir(tmp_path: Path) -> Path:
    d = tmp_path / "tasks"
    d.mkdir()
    (d / "a.yaml").write_text("id: task-a\ninput: hello\nbudget: {max_steps: 3}\n")
    (d / "b.yaml").write_text("id: task-b\ninput: world\nbudget: {max_steps: 3}\n")
    (d / "step_keys.yaml").write_text("lookup: [item]\n")
    return d


def do_run(tasks_dir: Path, tmp_path: Path, kind: str, k: int = 2, concurrency: int = 1):
    return runner.run(
        agent_ref=AGENT,
        tasks_path=tasks_dir,
        k=k,
        label="v1",
        config={"kind": kind, "model": "scripted"},
        runs_dir=tmp_path / "runs",
        concurrency=concurrency,
    )


def test_run_saves_a_trace_per_sample_and_a_manifest(tasks_dir, tmp_path):
    result = do_run(tasks_dir, tmp_path, "echo", k=2, concurrency=2)
    assert result.statuses == {"ok": 4}

    manifest = read_manifest(result.run_dir)
    assert set(manifest.tasks) == {"task-a", "task-b"}
    assert manifest.metadata == {"data_hash": "abc123"}
    assert manifest.model == "scripted"
    assert manifest.ended_at is not None

    traces = read_traces(result.run_dir)
    assert [(t.task_id, t.sample_index) for t in traces] == [
        ("task-a", 0),
        ("task-a", 1),
        ("task-b", 0),
        ("task-b", 1),
    ]
    assert traces[0].final_answer == "42"
    assert [s.kind for s in traces[0].steps] == ["llm_call", "tool_call", "final_answer"]
    assert traces[0].usage.cost_usd == 0


def test_agent_error_is_recorded_not_raised(tasks_dir, tmp_path):
    result = do_run(tasks_dir, tmp_path, "error", k=1)
    trace = read_traces(result.run_dir)[0]
    assert trace.status == "error"
    assert "tool layer broke" in trace.error
    assert len(trace.steps) == 1


def test_runaway_agent_is_stopped_and_its_steps_kept(tasks_dir, tmp_path):
    result = do_run(tasks_dir, tmp_path, "loop", k=1)
    trace = read_traces(result.run_dir)[0]
    assert trace.status == "budget_exceeded"
    assert trace.usage.tool_calls == 4  # max_steps 3, the 4th call crossed it
    assert trace.final_answer is None


def test_non_string_answer_is_an_error(tasks_dir, tmp_path):
    result = do_run(tasks_dir, tmp_path, "bad", k=1)
    assert read_traces(result.run_dir)[0].status == "error"


def test_duplicate_task_ids_are_rejected(tasks_dir):
    (tasks_dir / "c.yaml").write_text("id: task-a\ninput: again\n")
    with pytest.raises(runner.TaskFileError, match="task-a"):
        runner.load_tasks(tasks_dir)


def test_bad_agent_ref():
    with pytest.raises(ValueError, match="package.module:function"):
        runner.load_agent_factory("no_colon_here")


def test_harness_abort_stops_the_run_and_marks_it_incomplete(tasks_dir, tmp_path):
    with pytest.raises(runner.RunAborted, match="weekly limit") as info:
        do_run(tasks_dir, tmp_path, "limit", k=3)
    manifest = read_manifest(info.value.run_dir)
    assert manifest.aborted == "weekly limit reached"
    # Only task-a sample 0 finished; nothing after the abort was started.
    assert [(t.task_id, t.sample_index) for t in read_traces(info.value.run_dir)] == [("task-a", 0)]


def test_run_only_some_tasks(tmp_path):
    for name in ("a", "b", "c"):
        (tmp_path / f"{name}.yaml").write_text(f"id: {name}\ninput: hi\n")
    result = runner.run(
        agent_ref="tests.fake_agents:make_agent",
        tasks_path=tmp_path,
        k=1,
        label="v1",
        runs_dir=tmp_path / "runs",
        task_ids=["a", "c"],
    )
    assert sorted(read_manifest(result.run_dir).tasks) == ["a", "c"]
    with pytest.raises(ValueError, match="no such task in .*: nope"):
        runner.run(
            agent_ref="tests.fake_agents:make_agent",
            tasks_path=tmp_path,
            k=1,
            label="v1",
            runs_dir=tmp_path / "runs",
            task_ids=["a", "nope"],
        )


def saved(run_dir: Path) -> dict[str, bytes]:
    return {f"{f.parent.name}/{f.stem}": f.read_bytes() for f in run_dir.glob("traces/*/*.json")}


def killed_run(tasks_dir: Path, tmp_path: Path, kind: str = "echo") -> Path:
    """A run whose process died before task-b's samples and the final manifest were written."""
    run_dir = do_run(tasks_dir, tmp_path, kind).run_dir
    for n in range(2):
        trace_path(run_dir, "task-b", n).unlink()
    write_model(
        run_dir / "manifest.json", read_manifest(run_dir).model_copy(update={"ended_at": None})
    )
    return run_dir


@pytest.mark.parametrize(("kind", "status"), [("echo", "ok"), ("error", "error")])
def test_resume_runs_only_the_missing_samples(tasks_dir, tmp_path, kind, status):
    run_dir = killed_run(tasks_dir, tmp_path, kind)
    before = saved(run_dir)
    result = runner.resume(run_dir)
    after = saved(run_dir)
    assert result.statuses == {status: 2}  # the new ones only
    assert sorted(after) == ["task-a/0", "task-a/1", "task-b/0", "task-b/1"]
    assert {k: after[k] for k in before} == before  # a failed sample is finished too
    assert {t.run_id for t in read_traces(run_dir)} == {run_dir.name}
    assert read_manifest(run_dir).ended_at is not None


def test_resume_after_a_usage_limit(tasks_dir, tmp_path, monkeypatch):
    with pytest.raises(runner.RunAborted) as info:
        do_run(tasks_dir, tmp_path, "limit", k=3)
    run_dir = info.value.run_dir
    with pytest.raises(runner.RunAborted):  # the limit is still there
        runner.resume(run_dir)
    assert read_manifest(run_dir).aborted == "weekly limit reached"
    monkeypatch.setattr(fake_agents.LimitAgent, "run", fake_agents.EchoAgent.run)
    runner.resume(run_dir)
    assert len(saved(run_dir)) == 6
    assert read_manifest(run_dir).aborted is None


def test_resume_leaves_out_tasks_the_run_never_had(tasks_dir, tmp_path):
    run_dir = killed_run(tasks_dir, tmp_path)
    (tasks_dir / "c.yaml").write_text("id: task-c\ninput: new\n")
    runner.resume(run_dir)
    assert not (run_dir / "traces/task-c").exists()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d, m: (d / "b.yaml").write_text("id: task-b\ninput: other\n"), "task-b"),
        (lambda d, m: (d / "b.yaml").unlink(), "task-b"),
        (lambda d, m: m.setattr(runner, "_git_sha", lambda: "f00d"), "git_sha"),
        (lambda d, m: m.setattr(runner.splitpoint, "__version__", "99"), "splitpoint_version"),
        (
            lambda d, m: m.setattr(
                fake_agents.EchoAgent, "metadata", lambda self: {"data_hash": "zzz"}
            ),
            "metadata",
        ),
    ],
)
def test_resume_refuses_when_something_changed(tasks_dir, tmp_path, monkeypatch, change, message):
    run_dir = killed_run(tasks_dir, tmp_path)
    before = saved(run_dir)
    change(tasks_dir, monkeypatch)
    with pytest.raises(ValueError, match=message):
        runner.resume(run_dir)
    assert saved(run_dir) == before
    assert read_manifest(run_dir).ended_at is None


def test_resume_refuses_a_complete_run(tasks_dir, tmp_path):
    with pytest.raises(ValueError, match="nothing is missing"):
        runner.resume(do_run(tasks_dir, tmp_path, "echo").run_dir)
