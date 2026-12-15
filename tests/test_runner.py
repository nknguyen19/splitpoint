from pathlib import Path

import pytest

from splitpoint import runner
from splitpoint.storage import read_manifest, read_traces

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
