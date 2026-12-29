"""Scorers: pure functions of a task and a trace, so an old run can be re-scored for free.

Each check returns a ScoreResult that names the check and, on failure, the step that caused it.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from splitpoint import judge
from splitpoint.judge import Judging, RubricError
from splitpoint.paths import MISSING, items, read_path
from splitpoint.runner import LoadedTask, load_tasks
from splitpoint.schema import (
    Budget,
    FieldCheck,
    FinalAnswerSpec,
    FinalAnswerStep,
    GroundingSpec,
    LLMCallStep,
    RunScores,
    SampleScores,
    ScoreResult,
    Task,
    ToolCallStep,
    Trace,
)
from splitpoint.stepkeys import StepKeys, load_step_keys, step_key
from splitpoint.storage import read_manifest, read_traces, write_model

MAX_REPEATS = 3


def score_trace(
    task: Task, trace: Trace, keys: StepKeys | None = None, judging: Judging | None = None
) -> list[ScoreResult]:
    """Free: judge checks read saved verdicts from `judging` and never call a model."""
    e = task.expect
    results: list[ScoreResult] = []
    if e.final_answer is not None:
        results += score_final_answer(e.final_answer, trace, task.input, judging)
    if e.tools is not None or task.allowed_tools is not None:
        results.append(score_tool_calls(task, trace))
    results.append(score_loops(trace, keys))
    results.append(score_budget(task.budget, trace))
    if e.grounding is not None:
        results.append(score_grounding(e.grounding, trace, task.input))
    return results


# --- final_answer ----------------------------------------------------------------------


def score_final_answer(
    spec: FinalAnswerSpec, trace: Trace, task_input: str = "", judging: Judging | None = None
) -> list[ScoreResult]:
    at = _answer_index(trace)
    names = [f"final_answer.{p}" for p in spec.fields] if spec.fields else ["final_answer"]
    if trace.final_answer is None:
        return [_fail(n, f"no final answer (status {trace.status})", at) for n in names]
    text = trace.final_answer
    if spec.type == "judge":
        assert spec.rubric is not None
        return [
            _judged("final_answer", spec.rubric, task_input, text, None, text, trace, judging, at)
        ]
    if spec.type != "json":
        ok, why = _match_text(spec, text)
        return [_result("final_answer", ok, why, at)]

    parsed, data = parse_json_answer(text)
    out = []
    for path, check in (spec.fields or {}).items():
        name = f"final_answer.{path}"
        if not parsed:
            out.append(_fail(name, "the answer is not JSON", at))
            continue
        value = read_path(data, path)
        if value is MISSING:
            out.append(_fail(name, "field missing", at))
        elif check.kind == "judge":
            assert check.judge is not None
            part = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            out.append(_judged(name, check.judge, task_input, text, path, part, trace, judging, at))
        else:
            ok, why = _field_check(check, value)
            out.append(_result(name, ok, why, at))
    return out


def _judged(
    name: str,
    rubric: str,
    task_input: str,
    answer: str,
    path: str | None,
    part: str,
    trace: Trace,
    judging: Judging | None,
    at: int | None,
) -> ScoreResult:
    if judging is None:
        return _skip(name, "not judged: scored without the run's verdicts")
    try:
        verdict = judging.lookup(rubric, task_input, answer, path, part, _calls(trace))
    except RubricError as exc:
        return _skip(name, str(exc))
    if verdict is None:
        return _skip(name, "not judged yet: run `splitpoint judge`")
    return _result(name, verdict.passed, verdict.reason, at)


def _match_text(spec: FinalAnswerSpec, text: str) -> tuple[bool, str]:
    want = spec.value
    if spec.type == "exact":
        return text.strip() == str(want).strip(), f"expected {want!r}, got {_short(text)!r}"
    if spec.type == "regex":
        return re.search(str(want), text) is not None, f"{_short(text)!r} does not match {want!r}"
    if spec.type == "contains":
        ok = str(want).casefold() in text.casefold()
        return ok, f"{_short(text)!r} does not contain {want!r}"
    number = parse_number(text)
    if number is None:
        return False, f"no single number in {_short(text)!r}"
    ok = abs(number - float(want)) <= spec.tolerance
    return ok, f"expected {want} ± {spec.tolerance}, got {number:g}"


def _field_check(check: FieldCheck, value: Any) -> tuple[bool, str]:
    its = items(value)
    kind = check.kind
    if kind == "exact":
        return _same(value, check.exact), f"expected {check.exact!r}, got {value!r}"
    if kind == "one_of":
        bad = [i for i in its if not _member(i, check.one_of or [])]
        return bool(its) and not bad, f"{bad or 'no value'} not in {check.one_of}"
    if kind == "includes_any":
        ok = any(_member(w, its) for w in check.includes_any or [])
        return ok, f"{value!r} has none of {check.includes_any}"
    if kind == "includes_all":
        lacking = [w for w in check.includes_all or [] if not _member(w, its)]
        return not lacking, f"{value!r} lacks {lacking}"
    if kind == "none_of":
        bad = [i for i in its if _member(i, check.none_of or [])]
        return not bad, f"{bad} must not appear"
    if kind == "numeric":
        n = check.numeric
        assert n is not None
        bad = [i for i in its if not _is_num(i) or abs(i - n.value) > n.tolerance]
        return bool(its) and not bad, f"expected {n.value} ± {n.tolerance}, got {value!r}"
    pattern = check.regex or ""
    bad = [i for i in its if not isinstance(i, str) or re.search(pattern, i) is None]
    return bool(its) and not bad, f"{bad or 'no value'} does not match {pattern!r}"


# --- tool_calls ------------------------------------------------------------------------


def score_tool_calls(task: Task, trace: Trace) -> ScoreResult:
    calls = _calls(trace)
    spec = task.expect.tools
    problems: list[tuple[int | None, str]] = []
    checks = 0
    if spec is not None:
        for item in spec.required:
            checks += 1
            any_of = [item] if isinstance(item, str) else item
            name = " or ".join(any_of)
            mine = [c for c in calls if c.name in any_of]
            if not mine:
                problems.append((None, f"{name} was never called"))
            elif all(c.is_error for c in mine):
                n = len(mine)
                problems.append((mine[0].index, f"{name} was called {n}×, every call failed"))
        for name in spec.forbidden:
            checks += 1
            used = [c for c in calls if c.name == name]
            if used:
                problems.append((used[0].index, f"{name} is forbidden but was called"))
        if spec.sequence:
            checks += 1
            ok, at = _in_sequence(spec.sequence, spec.mode, calls)
            if not ok:
                problems.append((at, f"calls are not in the order {spec.sequence} ({spec.mode})"))
    if task.allowed_tools is not None:
        checks += 1
        extra = [c for c in calls if c.name not in task.allowed_tools]
        if extra:
            problems.append((extra[0].index, f"{extra[0].name} is not in allowed_tools"))
    if not problems:
        return _result("tool_calls", True, "", None)
    # A missing call has no step of its own; the answer given without it is the closest one.
    at = next((i for i, _ in problems if i is not None), _answer_index(trace))
    reason = "; ".join(p for _, p in problems)
    return ScoreResult(
        scorer="tool_calls",
        passed=False,
        score=1 - len(problems) / checks,
        reason=reason,
        step_index=at,
    )


def _in_sequence(seq: list[str], mode: str, calls: list[ToolCallStep]) -> tuple[bool, int | None]:
    """Checks successful calls against `seq`. Calls in one turn may match in any order."""
    turns: dict[int, list[ToolCallStep]] = {}
    for c in calls:
        if not c.is_error:
            turns.setdefault(c.turn, []).append(c)
    pos = 0
    for turn in turns.values():
        bag = Counter(c.name for c in turn)
        if mode == "strict":
            if Counter(seq[pos : pos + len(turn)]) != bag:
                return False, turn[0].index
            pos += len(turn)
        else:
            while pos < len(seq) and bag[seq[pos]] > 0:
                bag[seq[pos]] -= 1
                pos += 1
    return pos == len(seq), None


# --- loops -----------------------------------------------------------------------------


def score_loops(trace: Trace, keys: StepKeys | None = None) -> ScoreResult:
    calls = _calls(trace)
    seen: Counter[str] = Counter()
    ks = [step_key(c, keys) for c in calls]
    for call, k in zip(calls, ks, strict=True):
        seen[k] += 1
        if seen[k] > MAX_REPEATS:
            return _fail("loops", f"the same call ran {seen[k]}×: {_short(k)}", call.index)
    # Catches A B A B A B, which no single repeat count above flags.
    for length in (2, 3):
        for i in range(len(ks) - 3 * length + 1):
            block = ks[i : i + length]
            if (
                len(set(block)) == length
                and block == ks[i + length : i + 2 * length] == ks[i + 2 * length : i + 3 * length]
            ):
                at = calls[i + 2 * length].index
                return _fail("loops", f"a cycle of {length} calls ran 3×", at)
    return _result("loops", True, "", None)


# --- budget ----------------------------------------------------------------------------


def score_budget(budget: Budget, trace: Trace) -> ScoreResult:
    if trace.status == "budget_exceeded":
        last = trace.steps[-1].index if trace.steps else None
        return _fail("budget", trace.error or "over budget", last)
    u = trace.usage
    context = max((s.context_tokens for s in _llm(trace)), default=0)
    seconds = (trace.ended_at - trace.started_at).total_seconds()
    limits = [
        ("max_steps", u.tool_calls, budget.max_steps),
        ("max_llm_calls", u.llm_calls, budget.max_llm_calls),
        ("max_output_tokens", u.output_tokens, budget.max_output_tokens),
        ("max_context_tokens", context, budget.max_context_tokens),
        ("max_cost_usd", u.cost_usd, budget.max_cost_usd),
        ("max_seconds", seconds, budget.max_seconds),
    ]
    for name, value, cap in limits:
        if cap is not None and value is not None and value > cap:
            last = trace.steps[-1].index if trace.steps else None
            return _fail("budget", f"{name}: {value:g} > {cap:g}", last)
    return _result("budget", True, "", None)


# --- grounding -------------------------------------------------------------------------


def score_grounding(spec: GroundingSpec, trace: Trace, task_input: str) -> ScoreResult:
    at = _answer_index(trace)
    if trace.final_answer is None:
        return _fail("grounding", f"no final answer (status {trace.status})", at)
    parsed, data = parse_json_answer(trace.final_answer)
    if not parsed:
        return _fail("grounding", "the answer is not JSON", at)
    strings, numbers = _tool_values(trace)
    where = "in no tool result"
    if spec.input_numbers:
        numbers |= _numbers_in(task_input)
        where = "in neither a tool result nor the task input"

    missing_ids: list[Any] = []
    if spec.ids_field:
        value = read_path(data, spec.ids_field, strict=False)
        ids = [] if value is MISSING else items(value)
        missing_ids = [i for i in ids if not isinstance(i, str) or i not in strings]

    cited: list[float] = []
    for path in spec.number_paths:
        value = read_path(data, path, strict=False)
        for obj in [] if value is MISSING else items(value):
            if _is_num(obj):
                cited.append(obj)
            elif isinstance(obj, dict):
                cited += [obj[k] for k in spec.number_keys if _is_num(obj.get(k))]
    missing_numbers = [n for n in cited if round(float(n), 4) not in numbers]

    reasons = []
    if missing_ids:
        reasons.append(f"ids in no tool result: {missing_ids[:5]}")
    if missing_numbers:
        n, total = len(missing_numbers), len(cited)
        reasons.append(f"{n} of {total} numbers {where}: {missing_numbers[:5]}")
    score = 1 - len(missing_numbers) / len(cited) if cited else 1.0
    passed = not missing_ids and not missing_numbers
    return ScoreResult(
        scorer="grounding",
        passed=passed,
        score=0.0 if missing_ids else score,
        reason="; ".join(reasons),
        step_index=None if passed else at,
    )


def _tool_values(trace: Trace) -> tuple[set[str], set[float]]:
    """Every string and number in the trace's tool results; numbers rounded to 4 decimals."""
    strings: set[str] = set()
    numbers: set[float] = set()
    for call in _calls(trace):
        for v in _walk(call.result):
            if _is_num(v):
                numbers.add(round(float(v), 4))
            elif isinstance(v, str):
                strings.add(v)
                # Results that are plain text still count when they hold a number.
                numbers |= _numbers_in(v)
    return strings, numbers


# Digits in ids (evt_120) and ISO dates would back a number by chance. Kept narrow, because a true
# number lost here fails a right answer: 10:24 alone may be two values, so it stays.
_NOT_VALUES = re.compile(
    r"""(?<!\w)[A-Za-z][A-Za-z0-9]*_(?:\d{4}-\d\d-\d\d|[A-Za-z0-9_])+(?!\w|\.\d)
    |(?<![\d.-])\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?)?(?![\w-])
    """,
    re.VERBOSE,
)


def _numbers_in(text: str) -> set[float]:
    return {round(float(x), 4) for x in _NUMBER.findall(_NOT_VALUES.sub(" ", text))}


def _walk(value: Any) -> Iterator[Any]:
    if isinstance(value, dict):
        for v in value.values():
            yield from _walk(v)
    elif isinstance(value, list):
        for v in value:
            yield from _walk(v)
    else:
        yield value


# --- a whole run -----------------------------------------------------------------------


@dataclass
class RunTasks:
    """The task files a run is scored against, with notes on any that changed since the run."""

    path: Path
    tasks: dict[str, LoadedTask]
    keys: StepKeys
    warnings: list[str]

    @property
    def task_dir(self) -> Path:
        return self.path if self.path.is_dir() else self.path.parent


def load_run_tasks(run_dir: Path, tasks_path: Path | None = None) -> RunTasks:
    manifest = read_manifest(run_dir)
    path = tasks_path or (Path(manifest.tasks_path) if manifest.tasks_path else None)
    if path is None:
        raise ValueError("this run does not record its tasks path; pass --tasks")
    loaded = {lt.task.id: lt for lt in load_tasks(path)}
    warnings = []
    for task_id, sha in manifest.tasks.items():
        if task_id not in loaded:
            warnings.append(f"{task_id}: no longer in {path}; its samples are not scored")
        elif loaded[task_id].sha256 != sha:
            warnings.append(f"{task_id}: task file changed since the run; scored with today's file")
    return RunTasks(path, loaded, load_step_keys(path), warnings)


def score_run(run_dir: Path, tasks_path: Path | None = None) -> RunScores:
    """Score every trace of a run and save the result as scores.json in the run folder."""
    manifest = read_manifest(run_dir)
    rt = load_run_tasks(run_dir, tasks_path)
    judging = judge.load(run_dir, rt.task_dir)
    samples = [
        SampleScores(
            task_id=t.task_id,
            sample_index=t.sample_index,
            status=t.status,
            results=score_trace(rt.tasks[t.task_id].task, t, rt.keys, judging),
        )
        for t in read_traces(run_dir)
        if t.task_id in rt.tasks
    ]
    scores = RunScores(
        run_id=manifest.run_id,
        tasks_path=str(rt.path),
        scored_at=datetime.now(UTC),
        warnings=rt.warnings + judge.mixed_judges(judging.judged_by),
        samples=samples,
    )
    write_model(run_dir / "scores.json", scores)
    return scores


# --- helpers ---------------------------------------------------------------------------

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def parse_number(text: str) -> float | None:
    """The answer as a number: '1,158.50', '$49.90' and 'Total: 68' all work; two numbers don't."""
    t = text.strip().replace(",", "")
    try:
        return float(t.lstrip("$€£").strip())
    except ValueError:
        pass
    found = _NUMBER.findall(t)
    return float(found[0]) if len(found) == 1 else None


def parse_json_answer(text: str) -> tuple[bool, Any]:
    t = text.strip()
    if t.startswith("```"):  # a fenced block, as models sometimes write
        t = t.split("\n", 1)[1] if "\n" in t else ""
        t = t.rsplit("```", 1)[0]
    try:
        return True, json.loads(t)
    except json.JSONDecodeError:
        return False, None


def _is_num(v: Any) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def _same(a: Any, b: Any) -> bool:
    # JSON true is not 1, though Python says True == 1.
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    return a == b


def _member(v: Any, options: list[Any]) -> bool:
    return any(_same(v, o) for o in options)


def _calls(trace: Trace) -> list[ToolCallStep]:
    return [s for s in trace.steps if isinstance(s, ToolCallStep)]


def _llm(trace: Trace) -> list[LLMCallStep]:
    return [s for s in trace.steps if isinstance(s, LLMCallStep)]


def _answer_index(trace: Trace) -> int | None:
    answer = next((s for s in trace.steps if isinstance(s, FinalAnswerStep)), None)
    if answer is not None:
        return answer.index
    return trace.steps[-1].index if trace.steps else None


def _short(text: str, n: int = 80) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def _result(name: str, ok: bool, why: str, at: int | None) -> ScoreResult:
    if ok:
        return ScoreResult(scorer=name, passed=True, score=1.0)
    return _fail(name, why, at)


def _fail(name: str, why: str, at: int | None) -> ScoreResult:
    return ScoreResult(scorer=name, passed=False, score=0.0, reason=why, step_index=at)


def _skip(name: str, why: str) -> ScoreResult:
    return ScoreResult(scorer=name, passed=None, reason=why)
