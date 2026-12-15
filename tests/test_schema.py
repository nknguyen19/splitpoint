from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from splitpoint.runner import load_tasks
from splitpoint.schema import (
    FieldCheck,
    FinalAnswerSpec,
    FinalAnswerStep,
    LLMCallStep,
    Task,
    ToolCallStep,
    Trace,
)

TOY_TASKS = Path(__file__).parent.parent / "src" / "splitpoint" / "examples" / "toy_agent" / "tasks"


def test_toy_tasks_load():
    tasks = load_tasks(TOY_TASKS)
    assert len(tasks) == 13
    assert sum("trap" in lt.task.tags for lt in tasks) == 4


def test_field_check_allows_exact_null():
    check = FieldCheck.model_validate({"exact": None})
    assert check.kind == "exact"


@pytest.mark.parametrize("raw", [{}, {"exact": "a", "regex": "a"}])
def test_field_check_needs_exactly_one(raw):
    with pytest.raises(ValidationError, match="exactly one"):
        FieldCheck.model_validate(raw)


def test_json_answer_field_paths():
    spec = FinalAnswerSpec.model_validate(
        {
            "type": "json",
            "fields": {
                "verdict": {"exact": "refunded_twice"},
                "actions[*].action": {"includes_any": ["add_check"]},
            },
        }
    )
    assert set(spec.fields) == {"verdict", "actions[*].action"}
    with pytest.raises(ValidationError, match="field path"):
        FinalAnswerSpec.model_validate({"type": "json", "fields": {"a..b": {"exact": 1}}})


def test_task_rejects_unknown_keys():
    with pytest.raises(ValidationError):
        Task.model_validate({"id": "t1", "input": "x", "expected": {}})


def test_trace_round_trip_keeps_step_kinds():
    now = datetime.now(UTC)
    trace = Trace(
        run_id="r",
        task_id="t",
        sample_index=0,
        agent_label="v1",
        status="ok",
        steps=[
            LLMCallStep(index=0, turn=1, elapsed_ms=0, model="m", cache_read_tokens=5),
            ToolCallStep(index=1, turn=1, elapsed_ms=1, name="lookup", args={"item": "x"}),
            FinalAnswerStep(index=2, turn=1, elapsed_ms=2, text="42"),
        ],
        final_answer="42",
        started_at=now,
        ended_at=now,
    )
    again = Trace.model_validate_json(trace.model_dump_json())
    assert [type(s) for s in again.steps] == [LLMCallStep, ToolCallStep, FinalAnswerStep]
    assert again == trace


def test_paths_none_of_and_numbers_fields_validate():
    """A task that uses paths, none_of and numbers_fields together."""
    task = Task.model_validate(
        {
            "id": "refund-01",
            "input": "Why was order 6 refunded twice?",
            "expect": {
                "final_answer": {
                    "type": "json",
                    "fields": {
                        "outcome": {"exact": "refund"},
                        "actions[*].action": {"none_of": ["add_refund_check"]},
                        "skipped[*].action": {"includes_any": ["notify_bank"]},
                    },
                },
                "grounding": {
                    "ids_field": "refund_ids",
                    "numbers_fields": ["numbers", "actions[*].effect"],
                    "number_keys": ["value", "fee", "before", "after"],
                },
            },
        }
    )
    assert task.expect.grounding.number_paths == ["numbers", "actions[*].effect"]


def test_grounding_takes_one_numbers_spelling_only():
    with pytest.raises(ValidationError, match="not both"):
        Task.model_validate(
            {
                "id": "t",
                "input": "x",
                "expect": {"grounding": {"numbers_field": "a", "numbers_fields": ["b"]}},
            }
        )
