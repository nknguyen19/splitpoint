"""Each planted bug in the toy agent is caught by its scorer, pointing at the right step.

The toy agent runs against a scripted fake model (splitpoint/examples/toy_agent/scripted.py):
no model calls.
"""

from pathlib import Path

import pytest

from splitpoint import runner
from splitpoint.schema import FinalAnswerStep, ToolCallStep
from splitpoint.scoring import score_run
from splitpoint.storage import read_traces

TASKS = Path(__file__).parent.parent / "src" / "splitpoint" / "examples" / "toy_agent" / "tasks"
CALC_TASKS = {
    "stock-value",
    "order-total",
    "price-per-kg",
    "discount",
    "weight-pounds",
    "trap-total-stock-value",
    "rank-stock-value",
    "mugs-for-budget",
}


def run_variant(variant: str, tmp_path: Path) -> dict:
    """task id -> (trace, {scorer: result}) for one sample per task."""
    result = runner.run(
        agent_ref="splitpoint.examples.toy_agent.agent:make_agent",
        tasks_path=TASKS,
        k=1,
        label=variant,
        config={"backend": "scripted", "model": "scripted", "variant": variant},
        runs_dir=tmp_path,
    )
    scores = {
        s.task_id: {r.scorer: r for r in s.results} for s in score_run(result.run_dir).samples
    }
    return {t.task_id: (t, scores[t.task_id]) for t in read_traces(result.run_dir)}


def failing(runs: dict) -> dict[str, set[str]]:
    return {
        task: {name for name, r in results.items() if r.passed is False}
        for task, (_, results) in runs.items()
        if any(r.passed is False for r in results.values())
    }


def step(trace, index):
    return next(s for s in trace.steps if s.index == index)


def test_v1_passes_everything(tmp_path):
    assert failing(run_variant("v1", tmp_path)) == {}


def test_v2_prompt_is_caught_by_tool_calls(tmp_path):
    runs = run_variant("v2-prompt", tmp_path)
    assert failing(runs) == {task: {"tool_calls"} for task in CALC_TASKS}
    trace, results = runs["order-total"]
    assert "calculator was never called" in results["tool_calls"].reason
    # No calculator step exists; the answer given without it is the step to look at.
    assert isinstance(step(trace, results["tool_calls"].step_index), FinalAnswerStep)


def test_v2_tool_is_caught_by_final_answer(tmp_path):
    runs = run_variant("v2-tool", tmp_path)
    assert failing(runs) == {
        "order-total": {"final_answer"},
        "trap-total-stock-value": {"final_answer"},
    }
    trace, results = runs["order-total"]
    assert "got 1128.5" in results["final_answer"].reason
    assert isinstance(step(trace, results["final_answer"].step_index), FinalAnswerStep)


def test_v2_loop_is_caught_by_loops_and_budget(tmp_path):
    runs = run_variant("v2-loop", tmp_path)
    looping = {
        "order-total",
        "discount",
        "price-per-kg",
        "trap-total-stock-value",
        "rank-stock-value",
    }
    assert set(failing(runs)) == looping
    for task in looping:
        trace, results = runs[task]
        assert trace.status == "budget_exceeded"
        assert {"loops", "budget"} <= failing(runs)[task]
        # loops points at the 4th identical calculator call.
        at = step(trace, results["loops"].step_index)
        assert isinstance(at, ToolCallStep) and at.name == "calculator"
        same = [s for s in trace.steps if isinstance(s, ToolCallStep) and s.args == at.args]
        assert same.index(at) == 3


def test_v2_schema_is_caught_by_tool_calls(tmp_path):
    runs = run_variant("v2-schema", tmp_path)
    assert failing(runs) == {task: {"tool_calls"} for task in CALC_TASKS}
    trace, results = runs["discount"]
    assert "every call failed" in results["tool_calls"].reason
    at = step(trace, results["tool_calls"].step_index)
    assert isinstance(at, ToolCallStep) and at.name == "calculator" and at.is_error
    assert at.raw_args is not None and "expr" in at.raw_args  # the renamed arg shows in the trace


@pytest.mark.parametrize("variant", ["v1", "v2-loop"])
def test_scripted_runs_repeat_exactly(variant, tmp_path):
    def shape(runs):
        return {
            task: [(type(s).__name__, getattr(s, "args", None)) for s in trace.steps]
            for task, (trace, _) in runs.items()
        }

    assert shape(run_variant(variant, tmp_path / "a")) == shape(
        run_variant(variant, tmp_path / "b")
    )
