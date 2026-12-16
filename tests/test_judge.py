"""The judge check, with a stand-in model: no `claude` process runs."""

import csv
import hashlib
import json
import shutil

import pytest
from typer.testing import CliRunner

from splitpoint import HarnessAbort, Recorder, gate
from splitpoint.adapters.claude_code import StreamParser
from splitpoint.cli import app
from splitpoint.diff import diff_runs
from splitpoint.judge import (
    FILE,
    Ask,
    Judging,
    RubricError,
    Verdict,
    _kappa,
    agreement,
    judge_run,
    label_sheet,
    render_tool_results,
)
from splitpoint.schema import FinalAnswerSpec, ToolCallStep
from splitpoint.scoring import score_final_answer, score_run
from splitpoint.splits import split_runs
from tests.helpers import EXAMPLES, TOY_TASKS, make_trace, toy

RUBRIC = "Pass if the total is right: 3 desks at 249.50 and 2 chairs at 205.00 make 1158.50."


@pytest.fixture
def tasks(tmp_path):
    """The toy task set, with order-total graded by a judge."""
    folder = tmp_path / "tasks"
    shutil.copytree(TOY_TASKS, folder)
    file = folder / "03-order-total.yaml"
    file.write_text(
        file.read_text().replace(
            "final_answer: {type: numeric, value: 1158.5, tolerance: 0.005}",
            "final_answer: {type: judge, rubric: rubrics/total.md}",
        )
    )
    (folder / "rubrics").mkdir()
    (folder / "rubrics" / "total.md").write_text(RUBRIC)
    return folder


class Model:
    """Passes answers that hold the right total; counts what it is asked."""

    def __init__(self, stop_after=None, model="m", effort="medium"):
        self.asks, self.stop_after = [], stop_after
        self.model, self.effort = model, effort

    def __call__(self, ask):
        if self.stop_after is not None and len(self.asks) >= self.stop_after:
            raise HarnessAbort("usage limit reached")
        self.asks.append(ask)
        passed = "1158.5" in ask.answer
        return Verdict(
            passed=passed, reason="checked", model=self.model, effort=self.effort, cost_usd=0.01
        )


def judged(run_dir):
    return [
        r.passed
        for s in score_run(run_dir).samples
        for r in s.results
        if r.scorer == "final_answer"
    ]


def run(tmp_path, tasks, variant, k=3):
    return toy(tmp_path / "runs", variant, k, tasks_path=tasks)


def test_scoring_never_calls_the_model(tmp_path, tasks):
    r = run(tmp_path, tasks, "v1")
    assert judged(r) == [None, None, None]  # not judged yet: no verdicts saved
    reason = score_run(r).samples[0].results[0].reason
    assert "splitpoint judge" in reason


def test_judge_saves_verdicts_and_scoring_reads_them(tmp_path, tasks):
    good, bad = run(tmp_path, tasks, "v1"), run(tmp_path, tasks, "v2-tool")
    model = Model()
    first = judge_run(good, ask_model=model)
    # The 3 samples gave the same answer, so the judge is asked once.
    assert len(model.asks) == 1 and len(first.judged) == 1
    assert judged(good) == [True, True, True]

    again = judge_run(good, ask_model=model)
    assert len(model.asks) == 1 and again.judged == [] and again.already == 3

    judge_run(bad, ask_model=model)
    assert judged(bad) == [False, False, False]
    assert (bad / FILE).exists()


def test_the_judge_sees_the_task_the_answer_and_the_rubric(tmp_path, tasks):
    model = Model()
    judge_run(run(tmp_path, tasks, "v1", k=1), ask_model=model)
    prompt = model.asks[0].prompt()
    assert "3 cedar desks and 2 drift chairs" in prompt and RUBRIC in prompt
    assert "1158.5" in prompt and "Grade the whole answer" in prompt


def test_a_changed_rubric_needs_a_new_verdict(tmp_path, tasks):
    r = run(tmp_path, tasks, "v1", k=1)
    model = Model()
    judge_run(r, ask_model=model)
    (tasks / "rubrics" / "total.md").write_text(RUBRIC + " Show the sum.")
    assert judged(r) == [None]
    judge_run(r, ask_model=model)
    assert len(model.asks) == 2 and judged(r) == [True]


def test_a_missing_rubric_stops_before_any_call(tmp_path, tasks):
    r = run(tmp_path, tasks, "v1", k=1)
    (tasks / "rubrics" / "total.md").unlink()
    model = Model()
    with pytest.raises(RubricError, match="rubrics/total.md"):
        judge_run(r, ask_model=model)
    assert model.asks == []


def test_a_rubric_can_ask_to_see_what_the_tools_returned(tmp_path, tasks):
    r = run(tmp_path, tasks, "v1", k=1)
    model = Model()
    judge_run(r, ask_model=model)
    plain = model.asks[0]
    assert plain.tool_results is None and "<tool_results>" not in plain.prompt()

    (tasks / "rubrics" / "total.md").write_text("---\nsees: tool_results\n---\n" + RUBRIC)
    judge_run(r, ask_model=model)
    ask = model.asks[1]  # a new verdict, since the judge now sees more
    prompt = ask.prompt()
    assert ask.key != plain.key and "sees:" not in prompt and RUBRIC in prompt
    calls = prompt.split("<tool_results>")[1].split("</tool_results>")[0]
    # Each call in order, with its arguments and its result.
    assert '<call n="1" name="lookup">\nargs: {"item": "cedar-desk", "field": "price"}' in calls
    assert 'name="calculator"' in calls and '"result": 1158.5' in calls
    assert prompt.index("</answer>") < prompt.index("<tool_results>") < prompt.index("<rubric>")

    sheet = tmp_path / "labels.csv"
    label_sheet(r, sheet)
    [row] = list(csv.DictReader(sheet.open()))
    assert row["tool_results"] == ask.tool_results  # a person sees what the judge saw


def test_tool_results_keep_their_order_and_mark_errors():
    def call(i, name, result, is_error=False):
        return ToolCallStep(
            index=i,
            turn=1,
            elapsed_ms=0,
            name=name,
            args={"q": i},
            result=result,
            is_error=is_error,
        )

    text = render_tool_results([call(0, "find", {"rows": [1]}), call(1, "sum", "bad input", True)])
    first, second = text.split("</call>")[:2]
    assert '<call n="1" name="find">' in first and '"q": 0' in first and '"rows": [1]' in first
    assert '<call n="2" name="sum" error="true">' in second and "bad input" in second
    assert render_tool_results([]) == ""


def test_verdict_keys_without_tool_results_are_unchanged():
    ask = Ask("rubric", "question", "answer", None, "answer")
    seen = json.dumps(["rubric", "question", "answer", None])
    assert ask.key == hashlib.sha256(seen.encode()).hexdigest()[:24]  # saved verdicts stay valid


@pytest.mark.parametrize(
    "header", ["sees: everything", "sees: tool_results\nmodel: x", "sees: [tool_results", ""]
)
def test_a_bad_rubric_header_stops_before_any_call(tmp_path, tasks, header):
    r = run(tmp_path, tasks, "v1", k=1)
    (tasks / "rubrics" / "total.md").write_text(f"---\n{header}\n---\n{RUBRIC}")
    model = Model()
    with pytest.raises(RubricError, match="rubrics/total.md.*`sees: tool_results`"):
        judge_run(r, ask_model=model)
    assert model.asks == []
    assert (
        "`sees: tool_results`" in score_run(r).samples[0].results[0].reason
    )  # skipped, saying why


def test_another_judge_asks_again_and_replaces_the_verdict(tmp_path, tasks):
    r = run(tmp_path, tasks, "v1")
    judge_run(r, ask_model=Model())
    for other in (Model(model="other"), Model(model="other", effort="high")):
        result = judge_run(r, ask_model=other)
        assert len(other.asks) == 1 and result.already == 0 and result.replaced == 1
        [saved] = json.loads((r / FILE).read_text()).values()
        assert (saved["model"], saved["effort"]) == (other.model, other.effort)
    same = Model(model="other", effort="high")
    again = judge_run(r, ask_model=same)
    assert same.asks == [] and again.already == 3 and again.replaced == 0


def test_verdicts_saved_without_an_effort_count_as_medium(tmp_path, tasks):
    r = run(tmp_path, tasks, "v1", k=1)
    judge_run(r, ask_model=Model())
    saved = json.loads((r / FILE).read_text())
    for v in saved.values():
        del v["effort"]  # as splitpoint saved verdicts before it recorded the effort
    (r / FILE).write_text(json.dumps(saved))
    medium, high = Model(), Model(effort="high")
    assert judge_run(r, ask_model=medium).already == 1 and medium.asks == []
    assert judge_run(r, ask_model=high).replaced == 1


def test_a_run_graded_by_two_judges_says_so(tmp_path, tasks):
    lookup = tasks / "01-price-lookup.yaml"
    lookup.write_text(
        lookup.read_text().replace(
            "final_answer: {type: numeric, value: 49.9, tolerance: 0.005}",
            "final_answer: {type: judge, rubric: rubrics/total.md}",
        )
    )
    r = toy(tmp_path / "runs", "v1", 1, tasks=("order-total", "price-lookup"), tasks_path=tasks)
    judge_run(r, ask_model=Model())
    assert not [w for w in score_run(r).warnings if "judges" in w]
    stopped = judge_run(r, ask_model=Model(model="other", stop_after=1), concurrency=1)
    assert stopped.stopped and len(stopped.judged) == 1  # one of two verdicts replaced
    [warning] = [w for w in score_run(r).warnings if "judges" in w]
    assert "m at medium effort" in warning and "other at medium effort" in warning


def test_verdicts_no_longer_read_name_no_judge(tmp_path, tasks):
    a, b = run(tmp_path, tasks, "v1", k=4), run(tmp_path, tasks, "v1", k=4)
    for r in (a, b):
        judge_run(r, ask_model=Model())
    (tasks / "rubrics" / "total.md").write_text(RUBRIC + " Show the sum.")
    for r in (a, b):
        judge_run(r, ask_model=Model(model="other"))  # m's verdicts stay saved, for the old rubric
    assert len(json.loads((a / FILE).read_text())) == 2
    assert not [w for w in score_run(a).warnings if "judges" in w]
    assert gate.check(a, b, ["order-total"]).exit_code == gate.EXIT_OK


def test_agreement_names_the_judge_and_warns_on_two(tmp_path, tasks):
    lookup = tasks / "01-price-lookup.yaml"
    lookup.write_text(
        lookup.read_text().replace(
            "final_answer: {type: numeric, value: 49.9, tolerance: 0.005}",
            "final_answer: {type: judge, rubric: rubrics/total.md}",
        )
    )
    r = toy(tmp_path / "runs", "v1", 1, tasks=("order-total", "price-lookup"), tasks_path=tasks)
    judge_run(r, ask_model=Model())
    sheet = tmp_path / "labels.csv"
    label_sheet(r, sheet)
    rows = list(csv.DictReader(sheet.open()))
    for row in rows:
        row["label"] = "pass"
    with sheet.open("w", newline="") as f:
        writer = csv.DictWriter(f, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    assert agreement(r, sheet).judges == ["m at medium effort"]
    judge_run(r, ask_model=Model(model="other", stop_after=1), concurrency=1)
    assert agreement(r, sheet).judges == ["m at medium effort", "other at medium effort"]


def test_check_refuses_runs_graded_by_different_judges(tmp_path, tasks):
    a, b = run(tmp_path, tasks, "v1", k=4), run(tmp_path, tasks, "v2-tool", k=4)
    judge_run(a, ask_model=Model())
    judge_run(b, ask_model=Model(effort="high"))
    gated = gate.check(a, b, ["order-total"])
    assert gated.exit_code == gate.EXIT_HARNESS
    [error] = [e for e in gated.errors if "judges" in e]
    assert "m at medium effort" in error and "m at high effort" in error
    assert any("judges" in w for w in diff_runs(a, b, ["order-total"]).warnings)
    assert any("judges" in w for w in split_runs(a, b, ["order-total"]).warnings)

    judge_run(b, ask_model=Model())
    assert gate.check(a, b, ["order-total"]).exit_code == gate.EXIT_WORSE


def test_run_judge_stops_first_when_the_baseline_had_another_judge(tmp_path, tasks):
    runs = tmp_path / "runs"
    base = toy(runs, "v1", 1, tasks=("order-total", "price-lookup"), tasks_path=tasks)
    judge_run(base, ask_model=Model(model="other"))

    def run_judged(task):
        args = ["run", "--agent", "splitpoint.examples.toy_agent.agent:make_agent"]
        args += ["--tasks", str(tasks), "--label", "v3", "-k", "1", "--task", task, "--judge"]
        args += ["--set", "backend=scripted", "--set", "model=scripted", "--set", "variant=v1"]
        return CliRunner().invoke(
            app, [*args, "--check-against", str(base), "--runs-dir", str(runs)]
        )

    judged = run_judged("order-total")
    assert judged.exit_code == 2 and "the baseline's verdicts come from other" in judged.output
    assert len(list(runs.iterdir())) == 1  # stopped before running
    # The gate compares only the tasks the candidate runs, and this one has no judge check.
    plain = run_judged("price-lookup")
    assert plain.exit_code == 0, plain.output


def test_a_stop_keeps_the_verdicts_so_far(tmp_path, tasks):
    r = run(tmp_path, tasks, "v1", k=1)
    two = toy(tmp_path / "runs", "v2-tool", 1, tasks_path=tasks)
    model = Model()
    judge_run(r, ask_model=model)
    stopped = judge_run(two, ask_model=Model(stop_after=0), concurrency=1)
    assert stopped.stopped == "usage limit reached" and stopped.judged == []
    assert json.loads((r / FILE).read_text())  # the first run's verdict is still saved


def test_judge_on_a_part_of_a_json_answer(tmp_path):
    (tmp_path / "rubrics").mkdir()
    (tmp_path / "rubrics" / "explanation.md").write_text("Pass if the explanation names the fault.")
    spec = FinalAnswerSpec.model_validate(
        {"type": "json", "fields": {"explanation": {"judge": "rubrics/explanation.md"}}}
    )
    trace = make_trace(
        answer=json.dumps({"verdict": "refunded_twice", "explanation": "A refund ran twice."})
    )
    judging = Judging(tmp_path)
    [result] = score_final_answer(spec, trace, "Was order 6 refunded twice?", judging)
    assert result.scorer == "final_answer.explanation" and result.passed is None
    [ask] = judging.waiting.values()
    assert ask.path == "explanation" and ask.part == "A refund ran twice."
    assert (
        "<part path='explanation'>" in ask.prompt()
        and "Was order 6 refunded twice?" in ask.prompt()
    )

    judging.verdicts[ask.key] = Verdict(
        passed=False, reason="no fault named", model="m", effort="medium"
    )
    [result] = score_final_answer(spec, trace, "Was order 6 refunded twice?", judging)
    assert result.passed is False and result.reason == "no fault named"


def test_check_compares_judged_runs_with_judged_runs_only(tmp_path, tasks):
    a, b = run(tmp_path, tasks, "v1", k=4), run(tmp_path, tasks, "v2-tool", k=4)
    neither = gate.check(a, b, ["order-total"])
    assert neither.exit_code == gate.EXIT_OK  # the judge check doesn't count on either side
    assert any("not judged in either run" in w for w in neither.warnings)

    judge_run(a, ask_model=Model())
    assert gate.check(a, b, ["order-total"]).exit_code == gate.EXIT_HARNESS

    judge_run(b, ask_model=Model())
    both = gate.check(a, b, ["order-total"])
    assert both.exit_code == gate.EXIT_WORSE and [t.task_id for t in both.worse] == ["order-total"]


def test_structured_output_is_the_answer_not_a_step():
    # Recorded from a real `claude -p --json-schema` call with no tools.
    lines = (EXAMPLES.parent / "tests" / "fixtures" / "claude_code_judge.jsonl").read_text()
    rec = Recorder(run_id="judge", task_id="t", sample_index=0)
    p = StreamParser(rec, None, structured=True)
    for line in lines.splitlines():
        p.feed(json.loads(line))
    answer = json.loads(p.finish(max_turns=4, json_schema={"type": "object"}))
    assert answer["verdict"] == "pass"
    assert rec.usage.tool_calls == 0 and rec.usage.llm_calls == 1


def test_judge_on_a_parent_path_sees_all_its_parts(tmp_path):
    (tmp_path / "rubrics").mkdir()
    (tmp_path / "rubrics" / "actions.md").write_text(
        "Pass if every action has a reason that fits it."
    )
    spec = FinalAnswerSpec.model_validate(
        {"type": "json", "fields": {"actions": {"judge": "rubrics/actions.md"}}}
    )
    recs = [
        {"action": "add_check", "reason": "ran twice at 6pm"},
        {"action": "none", "reason": "-"},
    ]
    judging = Judging(tmp_path)
    score_final_answer(spec, make_trace(answer=json.dumps({"actions": recs})), "", judging)
    [ask] = judging.waiting.values()
    assert json.loads(ask.part) == recs


def test_kappa_by_hand():
    # Person: pass, pass, fail, fail. Judge: pass, fail, fail, fail. Agree 3 of 4 (0.75).
    # Chance: 0.5 * 0.25 + 0.5 * 0.75 = 0.5, so kappa = (0.75 - 0.5) / (1 - 0.5) = 0.5.
    pairs = [(True, True), (True, False), (False, False), (False, False)]
    assert _kappa(pairs) == 0.5
    assert _kappa([(True, True), (True, True)]) is None  # chance explains it all


def test_label_sheet_hides_the_verdict_and_agreement_reads_it(tmp_path, tasks):
    r = run(tmp_path, tasks, "v1", k=2)
    judge_run(r, ask_model=Model())
    sheet = tmp_path / "labels.csv"
    assert label_sheet(r, sheet) == 1  # both samples gave one answer: one verdict
    [row] = list(csv.DictReader(sheet.open()))
    assert row["task"] == "order-total" and row["label"] == "" and "passed" not in row
    # What the judge saw, so the person grades the same thing: the rubric and the question too.
    assert row["rubric"] == "rubrics/total.md"
    assert row["question"] == "How much do 3 cedar desks and 2 drift chairs cost together?"

    row["label"] = "fail"  # the person disagrees with the judge's pass
    with sheet.open("w", newline="") as f:
        writer = csv.DictWriter(f, list(row))
        writer.writeheader()
        writer.writerow(row)
    a = agreement(r, sheet)
    assert (a.n, a.agreed, a.unlabelled) == (1, 0, 0)
    assert a.disagreements[0][:3] == ("order-total", "the whole answer", "fail")


def test_agreement_refuses_a_sheet_an_editor_rewrote(tmp_path, tasks):
    r = run(tmp_path, tasks, "v1", k=2)
    judge_run(r, ask_model=Model())
    sheet = tmp_path / "labels.csv"
    label_sheet(r, sheet)
    [header, row] = list(csv.reader(sheet.open(newline="")))
    row[-1] = "pass"

    padded = tmp_path / "padded.csv"  # an editor aligned the columns
    padded.write_text(",".join(h.ljust(12) for h in header) + "\n" + ",".join(row) + "\n")
    with pytest.raises(ValueError, match="no `id`, `label` column"):
        agreement(r, padded)

    unquoted = tmp_path / "unquoted.csv"  # an editor dropped the quotes around a comma
    row[header.index("part")] += ", and more"
    unquoted.write_text(",".join(header) + "\n" + ",".join(row) + "\n")
    with pytest.raises(ValueError, match=f"line 2 has {len(header) + 1} fields, the header"):
        agreement(r, unquoted)
