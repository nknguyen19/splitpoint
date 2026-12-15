import pytest

from splitpoint.recorder import BudgetExceeded, Recorder
from splitpoint.schema import Budget


def make(budget=None, expected_model=None, clock=None):
    kwargs = {"clock": clock} if clock else {}
    return Recorder(
        run_id="r",
        task_id="t",
        sample_index=0,
        budget=budget,
        expected_model=expected_model,
        **kwargs,
    )


def test_tool_calls_belong_to_the_latest_llm_call():
    rec = make()
    rec.tool_call("a", {}, None)
    rec.llm_call("scripted", 0, 0)
    rec.tool_call("b", {}, None)
    rec.tool_call("c", {}, None)
    rec.llm_call("scripted", 0, 0)
    assert [s.turn for s in rec.steps] == [0, 1, 1, 1, 2]


def test_max_steps_counts_tool_calls_and_keeps_the_crossing_step():
    rec = make(Budget(max_steps=2))
    rec.llm_call("scripted", 0, 0)
    rec.tool_call("a", {}, None)
    rec.tool_call("b", {}, None)
    with pytest.raises(BudgetExceeded, match="max_steps"):
        rec.tool_call("c", {}, None)
    assert [s.kind for s in rec.steps] == ["llm_call", "tool_call", "tool_call", "tool_call"]


def test_context_limit_includes_cached_tokens():
    rec = make(Budget(max_context_tokens=1000))
    rec.llm_call("scripted", 100, 10, cache_read_tokens=800)
    with pytest.raises(BudgetExceeded, match="max_context_tokens"):
        rec.llm_call("scripted", 100, 10, cache_read_tokens=900, cache_write_tokens=1)


def test_output_tokens_are_summed_over_calls():
    rec = make(Budget(max_output_tokens=100))
    rec.llm_call("scripted", 0, 60)
    with pytest.raises(BudgetExceeded, match="max_output_tokens"):
        rec.llm_call("scripted", 0, 60)


def test_cost_from_the_price_table():
    rec = make()
    rec.llm_call(
        "claude-sonnet-5-5", 1_000_000, 100_000, cache_read_tokens=1_000_000, cache_write_tokens=0
    )
    assert rec.usage.cost_usd == pytest.approx(2.00 + 1.00 + 0.10)


def test_unknown_model_makes_cost_unknown_for_good():
    rec = make()
    rec.llm_call("some-new-model", 10, 10)
    rec.llm_call("claude-sonnet-5-5", 10, 10)
    assert rec.usage.cost_usd is None


def test_mixed_model_only_when_a_model_is_expected():
    rec = make(expected_model="claude-sonnet-5-5")
    rec.llm_call("claude-sonnet-5-5", 1, 1)
    assert not rec.mixed_model
    rec.llm_call("claude-sonnet-5", 1, 1)
    assert rec.mixed_model

    scripted = make()
    scripted.llm_call("scripted", 0, 0)
    assert not scripted.mixed_model


def test_max_seconds_uses_the_clock():
    now = [0.0]
    rec = make(Budget(max_seconds=5), clock=lambda: now[0])
    rec.tool_call("a", {}, None)
    now[0] = 6.0
    with pytest.raises(BudgetExceeded, match="max_seconds"):
        rec.tool_call("b", {}, None)
