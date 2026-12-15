from datetime import UTC, datetime, timedelta
from pathlib import Path

from splitpoint import Recorder, runner
from splitpoint.schema import Trace

T0 = datetime(2026, 12, 13, tzinfo=UTC)
EXAMPLES = Path(__file__).parent.parent / "examples"
TOY_TASKS = Path(__file__).parent.parent / "src" / "splitpoint" / "examples" / "toy_agent" / "tasks"


def make_trace(calls=(), answer=None, status="ok", seconds=1.0, error=None):
    """calls: one list per turn of (name, args, result, is_error)."""
    rec = Recorder(run_id="r", task_id="t", sample_index=0)
    for turn in calls:
        rec.llm_call("scripted", 10, 5)
        for name, args, result, is_error in turn:
            rec.tool_call(name, args, result, is_error=is_error)
    if answer is not None:
        rec.final_answer(answer)
    return Trace(
        run_id="r",
        task_id="t",
        sample_index=0,
        agent_label="v1",
        status=status,
        error=error,
        steps=rec.steps,
        final_answer=answer,
        usage=rec.usage,
        started_at=T0,
        ended_at=T0 + timedelta(seconds=seconds),
    )


def simulated(runs_dir, variant, seed, k, tasks=None):
    """A run of the simulated analyst: no model calls."""
    return runner.run(
        agent_ref="examples.analyst.agent:make_agent",
        tasks_path=EXAMPLES / "analyst" / "tasks",
        k=k,
        label=f"{variant}-s{seed}",
        config={"backend": "simulated", "variant": variant, "seed": seed},
        runs_dir=runs_dir,
        task_ids=tasks,
    ).run_dir


def toy(runs_dir, variant, k, tasks=("order-total",), tasks_path=TOY_TASKS):
    """A run of the scripted toy agent: no model calls."""
    return runner.run(
        agent_ref="splitpoint.examples.toy_agent.agent:make_agent",
        tasks_path=tasks_path,
        k=k,
        label=variant,
        config={"backend": "scripted", "model": "scripted", "variant": variant},
        runs_dir=runs_dir,
        task_ids=list(tasks),
    ).run_dir
