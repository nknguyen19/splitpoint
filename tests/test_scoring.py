import json

import pytest

from splitpoint.schema import Task, Trace
from splitpoint.scoring import parse_number, score_trace
from tests.helpers import make_trace


def task(**expect) -> Task:
    budget = expect.pop("budget", {})
    allowed = expect.pop("allowed_tools", None)
    return Task.model_validate(
        {"id": "t", "input": "q", "expect": expect, "budget": budget, "allowed_tools": allowed}
    )


def results(t: Task, tr: Trace) -> dict:
    return {r.scorer: r for r in score_trace(t, tr)}


# --- final_answer ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("spec", "answer", "ok"),
    [
        ({"type": "exact", "value": "UNKNOWN"}, " UNKNOWN\n", True),
        ({"type": "exact", "value": "UNKNOWN"}, "unknown", False),
        ({"type": "contains", "value": "drift chair"}, "The Drift Chair costs more", True),
        ({"type": "regex", "value": "(?i)^\\W*unknown\\W*$"}, "Unknown.", True),
        ({"type": "numeric", "value": 1158.5, "tolerance": 0.01}, "$1,158.50", True),
        ({"type": "numeric", "value": 68}, "Order 68 more.", True),
        ({"type": "numeric", "value": 68}, "68 or 70", False),  # two numbers: ambiguous
        ({"type": "numeric", "value": 68}, "UNKNOWN", False),
    ],
)
def test_text_answers(spec, answer, ok):
    r = results(task(final_answer=spec), make_trace(answer=answer))["final_answer"]
    assert r.passed is ok
    if not ok:
        assert r.step_index == 0  # the final-answer step


def test_no_answer_fails_every_answer_check():
    spec = {"type": "json", "fields": {"verdict": {"exact": "x"}, "fault": {"exact": None}}}
    tr = make_trace(calls=[[("a", {}, 1, False)]], status="error", error="boom")
    rs = results(task(final_answer=spec), tr)
    assert rs["final_answer.verdict"].passed is False
    assert "no final answer (status error)" in rs["final_answer.fault"].reason


ANSWER = {
    "verdict": "refunded_twice",
    "fault": None,
    "flag": True,
    "refund_ids": ["rf_881"],
    "numbers": [{"value": 12.5}, {"value": 3}],
    "actions": [{"action": "retry_payment"}, {"action": "hold_order"}],
    "skipped": [],
    "explanation": "A refund ran twice at 17:00.",
}


@pytest.mark.parametrize(
    ("path", "check", "ok"),
    [
        ("verdict", {"exact": "refunded_twice"}, True),
        ("fault", {"exact": None}, True),
        ("flag", {"exact": 1}, False),  # JSON true is not 1
        ("verdict", {"one_of": ["refunded_once", "refunded_twice"]}, True),
        ("refund_ids", {"includes_any": ["x", "rf_881"]}, True),
        ("actions[*].action", {"includes_all": ["hold_order", "retry_payment"]}, True),
        ("actions[*].action", {"includes_all": ["hold_order", "add_fraud_rule"]}, False),
        ("actions[*].action", {"none_of": ["add_refund_check"]}, True),
        ("actions[*].action", {"none_of": ["hold_order"]}, False),
        ("numbers[*].value", {"numeric": {"value": 8, "tolerance": 5}}, True),  # every item
        ("numbers[*].value", {"numeric": {"value": 10, "tolerance": 1}}, False),
        ("explanation", {"regex": "(?i)refund"}, True),
        # An empty list passes none_of and exact [], and fails the rest.
        ("skipped", {"none_of": ["retry_payment"]}, True),
        ("skipped", {"exact": []}, True),
        ("skipped", {"includes_any": ["retry_payment"]}, False),
        ("skipped", {"one_of": ["retry_payment"]}, False),
        ("skipped[*].action", {"none_of": ["x"]}, True),
    ],
)
def test_json_field_checks(path, check, ok):
    spec = {"type": "json", "fields": {path: check}}
    r = results(task(final_answer=spec), make_trace(answer=json.dumps(ANSWER)))
    assert r[f"final_answer.{path}"].passed is ok


def test_json_problems_are_named_per_field():
    spec = {
        "type": "json",
        "fields": {
            "verdict": {"exact": "a"},
            "missing": {"exact": 1},
            "explanation": {"judge": "r.md"},
        },
    }
    rs = results(task(final_answer=spec), make_trace(answer=json.dumps(ANSWER)))
    assert rs["final_answer.missing"].reason == "field missing"
    assert rs["final_answer.explanation"].passed is None  # judge: no verdict saved yet
    rs = results(task(final_answer=spec), make_trace(answer="not json"))
    assert rs["final_answer.verdict"].reason == "the answer is not JSON"


def test_fenced_json_answer_is_read():
    spec = {"type": "json", "fields": {"verdict": {"exact": "refunded_twice"}}}
    fenced = "```json\n" + json.dumps(ANSWER) + "\n```"
    assert results(task(final_answer=spec), make_trace(answer=fenced))[
        "final_answer.verdict"
    ].passed


# --- tool_calls ------------------------------------------------------------------------

OK, ERR = False, True


def test_required_needs_one_successful_call():
    t = task(tools={"required": ["lookup", "calculator"]})
    tr = make_trace(
        [[("calculator", {"expr": "1"}, {"error": "x"}, ERR)], [("calculator", {}, {}, ERR)]],
        answer="1",
    )
    r = results(t, tr)["tool_calls"]
    assert r.passed is False
    assert "lookup was never called" in r.reason and "calculator was called 2×" in r.reason
    assert r.step_index == 1  # the first failed calculator call
    assert r.score == 0


def test_forbidden_and_allowed_tools():
    tr = make_trace([[("lookup", {}, 1, OK), ("delete", {}, 1, OK)]], answer="1")
    r = results(task(tools={"forbidden": ["delete"]}), tr)["tool_calls"]
    assert r.passed is False and r.step_index == 2
    r = results(task(allowed_tools=["lookup"]), tr)["tool_calls"]
    assert "delete is not in allowed_tools" in r.reason


def test_sequence_treats_one_turn_as_a_set():
    # lookup and calendar ran in one turn, in the "wrong" order; then calculator.
    tr = make_trace(
        [[("calendar", {}, 1, OK), ("lookup", {}, 1, OK)], [("calculator", {}, 1, OK)]], answer="1"
    )
    in_order = {"sequence": ["lookup", "calendar", "calculator"], "mode": "in_order"}
    assert results(task(tools=in_order), tr)["tool_calls"].passed
    assert results(task(tools={**in_order, "mode": "strict"}), tr)["tool_calls"].passed
    assert not results(task(tools={"sequence": ["calculator", "lookup"]}), tr)["tool_calls"].passed
    strict_short = {"sequence": ["lookup", "calendar"], "mode": "strict"}
    assert not results(task(tools=strict_short), tr)["tool_calls"].passed


# --- loops and budget ------------------------------------------------------------------


def test_loops_repeats_and_cycles():
    same = ("search", {"q": "a"}, {}, OK)
    r = results(task(), make_trace([[same]] * 4, answer="x"))["loops"]
    assert r.passed is False and "ran 4×" in r.reason and r.step_index == 7
    assert results(task(), make_trace([[same]] * 3, answer="x"))["loops"].passed

    a, b = ("search", {"q": "a"}, {}, OK), ("search", {"q": "b"}, {}, OK)
    r = results(task(), make_trace([[a], [b]] * 3, answer="x"))["loops"]
    assert r.passed is False and "cycle of 2" in r.reason


def test_step_keys_decide_what_counts_as_the_same_call():
    calls = [[("query", {"order": 3, "days": d}, {}, OK)] for d in (7, 8, 9, 10)]
    t, tr = task(), make_trace(calls, answer="x")
    assert score_trace(t, tr)[-1].passed  # all args form the key: 4 different calls
    by_order = [r for r in score_trace(t, tr, {"query": ["order"]}) if r.scorer == "loops"]
    assert by_order[0].passed is False


def test_budget():
    tr = make_trace([[("a", {}, 1, OK)]], answer="1", status="budget_exceeded", error="max_steps")
    assert results(task(), tr)["budget"].reason == "max_steps"
    # A task budget tightened after the run still applies when re-scoring.
    tr = make_trace([[("a", {}, 1, OK)]] * 3, answer="1")
    r = results(task(budget={"max_llm_calls": 2}), tr)["budget"]
    assert r.passed is False and r.reason == "max_llm_calls: 3 > 2"
    assert results(task(budget={"max_seconds": 0.5}), tr)["budget"].passed is False


ORDERS = ("get_orders", {}, {"n": 5}, OK)
REFUNDS = ("get_refunds", {}, {"n": 2}, OK)
FAILED = ("get_orders", {}, "timeout", True)


@pytest.mark.parametrize(
    ("calls", "passed", "reason"),
    [
        ([ORDERS], True, ""),
        ([REFUNDS], True, ""),
        ([FAILED, REFUNDS], True, ""),  # one of them worked, so the other's failure is no matter
        ([], False, "get_orders or get_refunds was never called"),
        ([FAILED], False, "get_orders or get_refunds was called 1×, every call failed"),
    ],
)
def test_a_list_in_required_means_any_one_of_them(calls, passed, reason):
    r = results(task(tools={"required": [["get_orders", "get_refunds"]]}), make_trace([calls]))
    assert (r["tool_calls"].passed, r["tool_calls"].reason) == (passed, reason)


def test_a_plain_name_beside_a_list_is_still_required():
    spec = {"required": ["get_stock", ["get_orders", "get_refunds"]]}
    r = results(task(tools=spec), make_trace([[ORDERS]]))["tool_calls"]
    assert r.passed is False and r.reason == "get_stock was never called" and r.score == 0.5


def test_an_empty_list_in_required_is_refused():
    with pytest.raises(ValueError, match="at least 1 item"):
        task(tools={"required": [[]]})


# --- grounding -------------------------------------------------------------------------

GROUNDING = {
    "ids_field": "refund_ids",
    "numbers_fields": ["numbers", "actions[*].effect"],
    "number_keys": ["value", "fee", "after"],
}


def test_grounding_finds_cited_ids_and_numbers_in_tool_results():
    answer = {
        "refund_ids": ["rf_1"],
        "numbers": [{"value": 0.33333, "fee": None}],  # null keys are skipped
        "actions": [
            {"action": "a", "effect": [{"after": 96}]},
            {"action": "wait"},  # no effect: skipped, not failed
        ],
    }
    calls = [
        [
            ("get_orders", {}, {"rows": [{"id": "rf_1", "share": 0.333333}]}, OK),
            ("simulate", {}, "after: 96.0 orders/h", OK),  # plain text still counts
        ]
    ]
    r = results(task(grounding=GROUNDING), make_trace(calls, answer=json.dumps(answer)))
    assert r["grounding"].passed, r["grounding"].reason


def test_grounding_reports_invented_evidence():
    answer = {"refund_ids": ["rf_1", "rf_9"], "numbers": [{"value": 5}, {"value": 7}]}
    calls = [[("get_orders", {}, {"id": "rf_1", "n": 5}, OK)]]
    r = results(task(grounding=GROUNDING), make_trace(calls, answer=json.dumps(answer)))[
        "grounding"
    ]
    assert r.passed is False
    assert "['rf_9']" in r.reason and "1 of 2 numbers" in r.reason
    assert r.score == 0  # an invented id is a hard fail


def _grounds(text, value):
    calls = [[("get_orders", {}, {"note": text}, OK)]]
    answer = json.dumps({"numbers": [{"value": value}]})
    spec = {"numbers_field": "numbers", "number_keys": ["value"]}
    return results(task(grounding=spec), make_trace(calls, answer=answer))["grounding"].passed


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("evt_120", 120),
        ("stf_3_2026-03-10_17", 17),
        ("2026-12-14", 2026),
        ("2026-12-14T09:30:05Z", 5),
        ("2026-12-14T09:30:05.123+07:00", 123),
        ("2026-12-14 09:30:05", 5),
        ("2026-12-14 09:30:05.123", 5.123),
        ("2026-12-14T09:30:05+0700", 700),
    ],
)
def test_digits_inside_ids_and_dates_ground_nothing(text, value):
    assert _grounds(text, value) is False


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("12.5mm of rain", 12.5),
        ("USD12.5", 12.5),
        ("n=7", 7),
        ('{"n_orders": 41}', 41),
        ("evt_120 took 45 s on 2026-12-14 at 09:30", 45),
        ("down -3.2%", -3.2),
        ("yoy-3.2%", -3.2),
        ("net_change-5%", -5),
        ("total_41.5", 41.5),
        (r"A\t-3.2\t5", -3.2),  # an escaped tab, from JSON kept as text
        ("zone1:24, zone2:31", 24),
        ("desk3:120", 120),
        ("scale 1:100", 100),
        ("hour:visitors 10:24, 11:31", 24),
        ("ratio 3:15", 15),
        ("气温-5度", -5),
        ("Tổng_41", 41),
    ],
)
def test_numbers_written_in_text_still_ground(text, value):
    assert _grounds(text, value) is True


TABLE = "Why did refunds jump after evt_120?\nday,orders\n2026-12-14,812"


@pytest.mark.parametrize(
    ("option", "value", "passed"),
    [
        ({}, 812, False),  # off unless asked for: a cited number needs a tool result
        ({"input_numbers": True}, 812, True),
        ({"input_numbers": True}, 813, False),
        ({"input_numbers": True}, 120, False),  # digits of an id in the question
        ({"input_numbers": True}, 5, True),  # tool results still count
    ],
)
def test_numbers_in_the_task_input_count_only_when_asked(option, value, passed):
    spec = {"numbers_field": "numbers", "number_keys": ["value"], **option}
    trace = make_trace(
        [[("get_orders", {}, {"n": 5}, OK)]], answer=json.dumps({"numbers": [{"value": value}]})
    )
    r = results(task(grounding=spec).model_copy(update={"input": TABLE}), trace)["grounding"]
    assert r.passed is passed
    if not passed:
        assert ("task input" in r.reason) is bool(option)


def test_ids_in_the_task_input_never_count():
    spec = {"ids_field": "refund_ids", "input_numbers": True}
    trace = make_trace([], answer=json.dumps({"refund_ids": ["rf_1"]}))
    r = results(task(grounding=spec).model_copy(update={"input": "rf_1"}), trace)["grounding"]
    assert r.passed is False


def test_parse_number():
    assert (
        parse_number("€12.5") == 12.5 and parse_number("-3") == -3 and parse_number("a b") is None
    )
