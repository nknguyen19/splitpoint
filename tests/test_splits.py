import pytest

from splitpoint import splits
from splitpoint.splits import compare, sample, split_runs
from tests.helpers import make_trace, simulated

OK = False
PRICE = ("lookup", {"item": "mug", "field": "price"}, {"price": 12.5}, OK)
STOCK = ("lookup", {"item": "mug", "field": "stock"}, {"stock": 870}, OK)
STOCK_900 = ("lookup", {"item": "mug", "field": "stock"}, {"stock": 900}, OK)


def samples(n, calls, answer="10875", failed=None):
    return [sample(make_trace(calls, answer=answer), None, failed) for _ in range(n)]


def test_identical_samples_show_no_change():
    t = compare("t", samples(6, [[PRICE, STOCK]]), samples(6, [[PRICE, STOCK]]))
    assert t.verdict == "same" and t.biggest == 0 and t.noise == 0


def test_order_is_ignored():
    t = compare("t", samples(6, [[PRICE], [STOCK]]), samples(6, [[STOCK], [PRICE]]))
    assert t.verdict == "same"


def test_same_call_with_another_result_splits_at_its_step():
    a = samples(6, [[PRICE], [STOCK]], failed=[])
    b = samples(6, [[PRICE], [STOCK_900]], answer="11250", failed=["final_answer"])
    t = compare("t", a, b)
    assert t.verdict == "split"
    first = t.steps[0]
    assert first.step == 2 and "stock" in first.feature.key
    # Both results beat noise; the second shows once, under the first.
    assert len(t.steps) == 1
    assert [(o.feature.result, o.count_a, o.count_b) for o in first.others] == [
        ('{"stock":900}', 0, 6)
    ]
    assert {r.feature.kind for r in t.answers} == {"answer", "check", "outcome"}
    assert t.passed("a") == (6, 6) and t.passed("b") == (0, 6)


def test_same_steps_with_another_answer():
    t = compare("t", samples(6, [[PRICE, STOCK]], "x"), samples(6, [[PRICE, STOCK]], "y"))
    assert t.verdict == "different_answer" and t.steps == []


def test_a_loop_shows_as_a_repeated_step():
    a = samples(6, [[PRICE], [STOCK]])
    b = samples(6, [[PRICE], [STOCK], [STOCK], [STOCK]])
    t = compare("t", a, b)
    assert t.verdict == "split"
    assert [(r.feature.nth, r.step) for r in t.steps] == [(2, 3), (3, 4)]


def test_a_skipped_tool_splits_even_when_its_args_vary():
    def refunds(day):
        return ("get_refunds", {"day": day}, {"rows": []}, OK)

    a = [sample(make_trace([[PRICE], [refunds(d)]], answer="x"), None, None) for d in range(6)]
    t = compare("t", a, samples(6, [[PRICE]], "x"))
    assert t.verdict == "split"
    assert [(r.feature.kind, r.feature.key, r.step) for r in t.steps] == [
        ("tool", "get_refunds", 2)
    ]


def test_one_odd_sample_is_not_a_split():
    t = compare("t", samples(6, [[PRICE]]), samples(5, [[PRICE]]) + samples(1, [[STOCK]]))
    assert t.verdict == "same" and t.biggest == pytest.approx(1 / 6)


def test_three_samples_cannot_tell_but_four_can():
    def pair(k):
        a = samples(k, [[PRICE], [STOCK]], failed=[])
        b = samples(k, [[PRICE], [STOCK_900]], answer="11250", failed=["final_answer"])
        return compare("t", a, b)

    small = pair(3)
    assert small.verdict == "within_noise" and small.need_k > 3
    assert pair(4).verdict == "split"


def test_noise_is_the_same_every_time_when_shuffles_are_sampled():
    # 12 samples a side: too many ways to split them, so shuffles are drawn at random.
    a = samples(8, [[PRICE]]) + samples(4, [[STOCK]])
    b = samples(5, [[PRICE]]) + samples(7, [[STOCK]])
    assert compare("t", a, b).noise == compare("t", a, b).noise


def test_simulated_analyst_at_k6(tmp_path, monkeypatch):
    """No model calls. A/A is quiet; the data bug splits at the call it changes; the reworded
    version, which changes only how the agent works, never changes the answers."""
    v1 = simulated(tmp_path, "v1", 1, 6)
    v1_again = simulated(tmp_path, "v1", 2, 6)

    def false_splits():
        aa = split_runs(v1, v1_again)
        return [t.task_id for t in aa.tasks if t.verdict in ("split", "different_answer")]

    assert false_splits() == []
    with monkeypatch.context() as m:
        m.setattr(splits, "ALPHA", 0.5)  # a noise level half of all shuffles beat
        assert len(false_splits()) >= 3

    tool = {t.task_id: t for t in split_runs(v1, simulated(tmp_path, "v2-tool", 5, 6)).tasks}
    found = [task for task, t in tool.items() if t.verdict == "split"]
    assert found == ["riskiest-region"]
    first = tool["riskiest-region"].steps[0]
    assert first.feature.key == 'accounts({"region":"south"})' and tool["riskiest-region"].answers

    reword = split_runs(v1, simulated(tmp_path, "v2-reword", 4, 6))
    assert [t.task_id for t in reword.tasks if t.answers] == []


def test_simulated_prompt_regression_needs_more_samples(tmp_path):
    """v2-prompt shifts each choice by 0.3-0.4: too little for k=6, but found at k=20."""
    tasks = ["desk-lead", "fee-count", "riskiest-region", "tenure-rule"]
    v1 = simulated(tmp_path, "v1", 11, 20, tasks)
    aa = split_runs(v1, simulated(tmp_path, "v1", 12, 20, tasks))
    assert [t.verdict for t in aa.tasks] == ["same"] * 4
    prompt = split_runs(v1, simulated(tmp_path, "v2-prompt", 13, 20, tasks))
    changed = [t.task_id for t in prompt.tasks if t.verdict == "split" and t.answers]
    assert len(changed) >= 2
