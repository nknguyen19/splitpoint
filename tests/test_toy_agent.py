"""The toy agent and the Anthropic adapter, run against a fake client so no API call is made."""

from types import SimpleNamespace as NS

import pytest

from splitpoint import Recorder, Task, traced_anthropic
from splitpoint.examples.toy_agent.agent import FALLBACK_BETA, ToyAgent
from splitpoint.examples.toy_agent.tools import CATALOG, normalize_args, run_tool


def block(type_, **fields):
    return NS(type=type_, **fields)


def response(content, stop_reason, model="claude-sonnet-5-5", out=20):
    usage = NS(
        input_tokens=100,
        output_tokens=out,
        cache_read_input_tokens=None,
        cache_creation_input_tokens=50,
        cache_creation=NS(ephemeral_1h_input_tokens=30, ephemeral_5m_input_tokens=20),
    )
    return NS(content=content, stop_reason=stop_reason, model=model, usage=usage)


class FakeMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        # Copy the history: the agent keeps appending to the same list after this call.
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)


class FakeClient:
    def __init__(self, responses):
        self.messages = FakeMessages(responses)
        self.beta = NS(messages=self.messages)
        self.api_key = "not-used"


def rec():
    return Recorder(run_id="r", task_id="t", sample_index=0, expected_model="claude-sonnet-5-5")


def test_adapter_records_model_tokens_text_and_effort():
    client = FakeClient(
        [
            response(
                [block("thinking", thinking="check the catalog"), block("text", text="UNKNOWN")],
                "end_turn",
            )
        ]
    )
    r = rec()
    traced = traced_anthropic(client, r)
    traced.messages.create(model="x", output_config={"effort": "medium"}, messages=[])
    (step,) = r.steps
    assert (step.model, step.effort, step.stop_reason) == (
        "claude-sonnet-5-5",
        "medium",
        "end_turn",
    )
    assert (step.input_tokens, step.cache_read_tokens, step.cache_write_tokens) == (100, 0, 50)
    assert step.cache_write_1h_tokens == 30  # of the 50 written, 30 went to the 1-hour cache
    assert (step.text, step.thinking_summary) == ("UNKNOWN", "check the catalog")
    assert traced.api_key == "not-used"


def test_toy_agent_loop_records_normalized_args_and_answers():
    client = FakeClient(
        [
            response(
                [
                    block(
                        "tool_use",
                        id="tu1",
                        name="lookup",
                        input={"item": "Aurora Lamp", "field": "price"},
                    )
                ],
                "tool_use",
            ),
            response([block("text", text="49.9")], "end_turn", model="claude-sonnet-5"),
        ]
    )
    r = rec()
    answer = ToyAgent(client).run(Task(id="t", input="price of the aurora lamp?"), r)

    assert answer == "49.9"
    llm1, tool, llm2 = r.steps
    assert tool.args == {"item": "aurora-lamp", "field": "price"}
    assert tool.raw_args == {"item": "Aurora Lamp", "field": "price"}
    assert tool.result == {"item": "aurora-lamp", "price": 49.9}
    assert (llm1.turn, tool.turn, llm2.turn) == (1, 1, 2)
    assert r.mixed_model  # the second call was answered by another model

    first_call = client.messages.calls[0]
    assert first_call["betas"] == [FALLBACK_BETA] and first_call["fallbacks"] == "default"
    assert first_call["thinking"] == {"type": "adaptive", "display": "summarized"}
    # The tool result went back in the next request.
    assert client.messages.calls[1]["messages"][-1]["content"][0]["tool_use_id"] == "tu1"


def test_refusal_is_an_error():
    client = FakeClient([response([], "refusal")])
    with pytest.raises(RuntimeError, match="refused"):
        ToyAgent(client).run(Task(id="t", input="x"), rec())


@pytest.mark.parametrize(
    ("expression", "expected"),
    [("3 * 289 + 2*145.75", 1158.5), ("(132*49.9)", 6586.8), ("-2**2", -4)],
)
def test_calculator(expression, expected):
    result, is_error = run_tool(
        "calculator", normalize_args("calculator", {"expression": expression})
    )
    assert not is_error
    assert result["result"] == pytest.approx(expected)


@pytest.mark.parametrize("expression", ["__import__('os')", "9**9**9", "1/0", "2 +"])
def test_calculator_rejects_bad_input_without_raising(expression):
    _, is_error = run_tool("calculator", normalize_args("calculator", {"expression": expression}))
    assert is_error


def test_lookup_reports_missing_data_as_an_answer_and_bad_input_as_an_error():
    lookup = lambda **a: run_tool("lookup", normalize_args("lookup", a))  # noqa: E731
    assert lookup(item="ember sofa", field="price") == (
        {"item": "ember-sofa", "found": False, "items": sorted(CATALOG)},
        False,
    )
    assert lookup(item="basalt mug", field="weight_kg") == (
        {"item": "basalt-mug", "weight_kg": None},
        False,
    )
    assert lookup(item="basalt mug", field="colour")[1]
    assert lookup(item="basalt mug")[1]  # missing arg


def test_normalize_keeps_unknown_args():
    assert normalize_args("calculator", {"expr": " 1 + 1"}) == {"expr": " 1 + 1"}
