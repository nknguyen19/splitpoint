from pathlib import Path

import pytest

from splitpoint import runner
from splitpoint.diff import changes, diff_pair, diff_runs
from tests.helpers import make_trace

OK, ERR = False, True
TOY_TASKS = Path(__file__).parent.parent / "src" / "splitpoint" / "examples" / "toy_agent" / "tasks"


def lookup(item, field, result, is_error=OK):
    return ("lookup", {"item": item, "field": field}, result, is_error)


def calc(arg, expression, result, is_error=OK):
    return ("calculator", {arg: expression}, result, is_error)


PRICE = lookup("mug", "price", {"price": 12.5})
STOCK = lookup("mug", "stock", {"stock": 870})


def test_same_path_ignores_order_in_a_turn_case_spacing_and_float_noise():
    a = make_trace([[PRICE, STOCK]], answer="10875")
    b = make_trace(
        [
            [
                lookup(" Mug ", "stock", {"stock": 870.0}),
                lookup("mug", "price", {"price": 12.5000000001}),
            ]
        ],
        answer="10875\n",
    )
    assert diff_pair(a, b).kind == "same"


def test_order_across_turns_counts():
    a = make_trace([[PRICE], [STOCK]], answer="x")
    b = make_trace([[STOCK], [PRICE]], answer="x")
    assert diff_pair(a, b).kind == "added"


def test_same_call_different_result_says_what_changed():
    a = make_trace([[lookup("desk", "price", {"item": "desk", "price": 289.0})]], answer="289")
    b = make_trace([[lookup("desk", "price", {"item": "desk", "price": 279.0})]], answer="279")
    d = diff_pair(a, b)
    assert d.kind == "different_result" and d.shared == []
    assert d.a_part[0].step_index == d.b_part[0].step_index == 1
    assert changes(d.a_part[0].value, d.b_part[0].value) == ["price: 289 → 279"]


def test_skipped_and_added_calls():
    refunds = ("get_refunds", {"order_id": 1}, {"rows": []}, OK)
    a = make_trace([[PRICE], [refunds], [STOCK]], answer="x")
    b = make_trace([[PRICE], [STOCK]], answer="x")
    d = diff_pair(a, b)
    assert d.kind == "skipped" and [u.tool for u in d.a_part] == ["get_refunds"]
    assert len(d.shared) == 1 and d.b_part == []
    assert diff_pair(b, a).kind == "added"


def test_different_call_shows_the_args_that_changed():
    a = make_trace([[calc("expression", "1+1", {"result": 2})]], answer="2")
    b = make_trace([[calc("expr", "1+1", {"error": "missing"}, ERR)]], answer="2")
    d = diff_pair(a, b)
    assert d.kind == "different_call"
    assert changes(d.a_part[0].args, d.b_part[0].args) == [
        "expr: (none) → 1+1",
        "expression: 1+1 → (none)",
    ]


def test_answers():
    assert (
        diff_pair(make_trace(answer="1158.5"), make_trace(answer="1128.5")).kind
        == "different_answer"
    )
    same_json = make_trace(answer='```json\n{"b": [1, 2], "a": 1.0}\n```')
    assert diff_pair(make_trace(answer='{"a": 1, "b": [1, 2]}'), same_json).kind == "same"
    d = diff_pair(make_trace(answer='{"verdict": "act"}'), make_trace(answer='{"verdict": "wait"}'))
    assert changes(d.a_part[0].value, d.b_part[0].value) == ["verdict: act → wait"]


def test_one_answered_the_other_ran_out_of_budget():
    a = make_trace([[PRICE]], answer="12.5")
    b = make_trace([[PRICE]], status="budget_exceeded", error="max_steps")
    d = diff_pair(a, b)
    assert d.kind == "different_end" and d.b_part[0].key == "stopped: budget_exceeded"


def test_changes_walks_nested_values():
    a = {"rows": [{"id": "a", "n": 1}, {"id": "b", "n": 2}], "total": 3}
    b = {"rows": [{"id": "a", "n": 1}, {"id": "b", "n": 5}], "total": 6}
    assert changes(a, b) == ["rows[1].n: 2 → 5", "total: 3 → 6"]
    assert changes([1, 2], [1, 2, 3]) == ["value: [1,2] → [1,2,3]"]


# --- the planted bugs, end to end with the scripted model ------------------------------

CALC_TASKS = {
    "stock-value",
    "order-total",
    "price-per-kg",
    "discount",
    "restock",
    "weight-pounds",
    "trap-total-stock-value",
    "rank-stock-value",
    "mugs-for-budget",
}


@pytest.fixture(scope="module")
def toy_runs(tmp_path_factory) -> dict[str, Path]:
    runs = tmp_path_factory.mktemp("runs")
    out = {}
    for label in ("v1", "v1-again", "v2-prompt", "v2-tool", "v2-loop", "v2-schema"):
        variant = "v1" if label == "v1-again" else label
        out[label] = runner.run(
            agent_ref="splitpoint.examples.toy_agent.agent:make_agent",
            tasks_path=TOY_TASKS,
            k=1,
            label=label,
            config={"backend": "scripted", "model": "scripted", "variant": variant},
            runs_dir=runs,
        ).run_dir
    return out


def split_tasks(toy_runs, label) -> dict:
    d = diff_runs(toy_runs["v1"], toy_runs[label])
    assert d.missing == [] and d.warnings == []
    return {p.task_id: p for p in d.pairs if p.kind != "same"}


def test_v1_against_itself_is_the_same_everywhere(toy_runs):
    assert split_tasks(toy_runs, "v1-again") == {}


def test_v2_tool_is_a_changed_lookup_result(toy_runs):
    split = split_tasks(toy_runs, "v2-tool")
    # price-per-kg and rank-stock-value still get the right answer: only the diff sees them.
    assert set(split) == {
        "order-total",
        "price-per-kg",
        "trap-total-stock-value",
        "rank-stock-value",
    }
    for p in split.values():
        assert p.kind == "different_result"
        assert p.a_part[0].key == 'lookup({"field":"price","item":"cedar-desk"})'
    assert split["price-per-kg"].failed_b == [] and split["order-total"].failed_b == [
        "final_answer"
    ]


def test_v2_prompt_skips_the_calculator(toy_runs):
    split = split_tasks(toy_runs, "v2-prompt")
    assert set(split) == CALC_TASKS
    assert all(p.kind == "skipped" and p.a_part[0].tool == "calculator" for p in split.values())


def test_v2_loop_gets_an_error_from_the_same_call(toy_runs):
    split = split_tasks(toy_runs, "v2-loop")
    assert set(split) == {
        "order-total",
        "price-per-kg",
        "discount",
        "trap-total-stock-value",
        "rank-stock-value",
    }
    for p in split.values():
        assert p.kind == "different_result" and p.a_part[0].tool == "calculator"
        assert p.b_part[0].is_error and not p.a_part[0].is_error


def test_v2_schema_changes_the_calculator_call(toy_runs):
    split = split_tasks(toy_runs, "v2-schema")
    assert set(split) == CALC_TASKS
    for p in split.values():
        assert p.kind == "different_call"
        assert '"expression"' in p.a_part[0].key and '"expr"' in p.b_part[0].key


def test_tasks_missing_from_a_run_are_listed(toy_runs):
    d = diff_runs(toy_runs["v1"], toy_runs["v2-tool"], ["order-total", "nope"])
    assert [p.task_id for p in d.pairs] == ["order-total"]
    assert d.missing == ["nope: in neither run"]
    d = diff_runs(toy_runs["v1"], toy_runs["v2-tool"], ["order-total"], sample_b=3)
    assert d.pairs == [] and "no sample 3 in B" in d.missing[0]
