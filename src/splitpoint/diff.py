"""Compares one sample of a task from two runs and names the first step where they part.

Each trace becomes a list of units: one per tool call, then one for how it ended. Calls in one
turn are sorted, because an agent may issue them in any order (docs/reference.md §3). Two units
match when the call (tool and key args) and its result both match. The first unit that doesn't is
the split.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from splitpoint import judge
from splitpoint.judge import Judging
from splitpoint.schema import FinalAnswerStep, ToolCallStep, Trace
from splitpoint.scoring import load_run_tasks, parse_json_answer, score_trace
from splitpoint.stepkeys import StepKeys, canonical, dumps, key_args, step_key
from splitpoint.storage import read_manifest, read_trace

ANSWER = "answer"

Kind = Literal[
    "same",
    "different_result",
    "different_call",
    "skipped",
    "added",
    "different_answer",
    "different_end",
]


@dataclass(frozen=True)
class Unit:
    key: str  # what the agent did: `tool({key args})`, `answer`, or `stopped: <status>`
    result: str  # what came back, in canonical form; for the last unit, the answer
    step_index: int | None = field(compare=False)
    args: dict[str, Any] = field(default_factory=dict, compare=False)
    value: Any = field(default=None, compare=False)
    is_error: bool = field(default=False, compare=False)

    @property
    def tool(self) -> str:
        return self.key.split("(", 1)[0]

    @property
    def is_end(self) -> bool:
        return self.key == ANSWER or self.key.startswith("stopped: ")


@dataclass
class PairDiff:
    task_id: str
    kind: Kind
    shared: list[Unit]  # what both did before the split
    a_part: list[Unit]  # the first differing units on each side
    b_part: list[Unit]
    failed_a: list[str] | None = None  # failed checks; [] passed; None not scored
    failed_b: list[str] | None = None


@dataclass
class RunDiff:
    label_a: str
    label_b: str
    pairs: list[PairDiff]
    missing: list[str]  # "task: why" for tasks that could not be compared
    warnings: list[str]


def units(trace: Trace, keys: StepKeys | None = None) -> list[Unit]:
    by_turn: dict[int, list[Unit]] = {}
    for s in trace.steps:
        if isinstance(s, ToolCallStep):
            value = canonical(s.result)
            result = ("error " if s.is_error else "") + dumps(value)
            unit = Unit(step_key(s, keys), result, s.index, key_args(s, keys), value, s.is_error)
            by_turn.setdefault(s.turn, []).append(unit)
    out = [u for turn in sorted(by_turn) for u in sorted(by_turn[turn], key=_order)]
    return [*out, _end(trace)]


def diff_pair(a: Trace, b: Trace, keys: StepKeys | None = None) -> PairDiff:
    ua, ub = units(a, keys), units(b, keys)
    i = 0
    while i < min(len(ua), len(ub)) and ua[i] == ub[i]:
        i += 1
    shared = ua[:i]
    if i == len(ua) == len(ub):
        return PairDiff(a.task_id, "same", shared, [], [])
    if i < min(len(ua), len(ub)) and ua[i].key == ub[i].key:
        kind = "different_answer" if ua[i].key == ANSWER else "different_result"
        return PairDiff(a.task_id, kind, shared, [ua[i]], [ub[i]])
    keys_a, keys_b = [u.key for u in ua[i:]], [u.key for u in ub[i:]]
    matcher = difflib.SequenceMatcher(None, keys_a, keys_b, autojunk=False)
    op, _, a_end, _, b_end = matcher.get_opcodes()[0]
    kind = {"delete": "skipped", "insert": "added", "replace": "different_call"}[op]
    if kind == "different_call" and ua[i].is_end and ub[i].is_end:
        kind = "different_end"  # e.g. one answered, the other ran out of budget
    return PairDiff(a.task_id, kind, shared, ua[i : i + a_end], ub[i : i + b_end])


@dataclass
class RunPair:
    """Two runs opened for comparing: which tasks both hold, and how to score them."""

    label_a: str
    label_b: str
    task_ids: list[str]  # tasks in both runs
    keys: StepKeys
    tasks: dict[str, Any]  # task id -> loaded task, from run A's task files
    missing: list[str]  # "task: why" for tasks that could not be compared
    warnings: list[str]
    judging: dict[str, Judging] = field(default_factory=dict)  # run id -> saved verdicts

    def failed_checks(self, trace: Trace) -> list[str] | None:
        """The checks a sample failed; [] if it passed, None if its task could not be scored."""
        if trace.task_id not in self.tasks:
            return None
        task = self.tasks[trace.task_id].task
        return _failed(score_trace(task, trace, self.keys, self.judging.get(trace.run_id)))

    def warnings_after_scoring(self) -> list[str]:
        return self.warnings + judge.mixed_judges(self.judged_by())

    def judged_by(self) -> list[str]:
        return [name for j in self.judging.values() for name in j.judged_by]


def open_runs(run_a: Path, run_b: Path, task_ids: list[str] | None = None) -> RunPair:
    """Step keys and checks come from run A's task files."""
    ma, mb = read_manifest(run_a), read_manifest(run_b)
    warnings: list[str] = []
    judging = {}
    try:
        rt = load_run_tasks(run_a)
        keys, tasks = rt.keys, rt.tasks
        warnings += rt.warnings
        judging = {m.run_id: judge.load(r, rt.task_dir) for m, r in ((ma, run_a), (mb, run_b))}
    except (ValueError, FileNotFoundError) as exc:
        keys, tasks = {}, {}
        warnings.append(f"not scored: {exc}")
    if ma.tasks_path and mb.tasks_path and ma.tasks_path != mb.tasks_path:
        warnings.append("the runs used different task folders; checks come from the first")

    both, missing = [], []
    for task_id in task_ids or sorted(set(ma.tasks) | set(mb.tasks)):
        if task_id not in ma.tasks or task_id not in mb.tasks:
            where = ma.label if task_id in ma.tasks else mb.label if task_id in mb.tasks else None
            missing.append(f"{task_id}: only in {where}" if where else f"{task_id}: in neither run")
            continue
        if ma.tasks[task_id] != mb.tasks[task_id]:
            warnings.append(f"{task_id}: the task file differs between the runs")
        both.append(task_id)
    return RunPair(ma.label, mb.label, both, keys, tasks, missing, warnings, judging)


def diff_runs(
    run_a: Path,
    run_b: Path,
    task_ids: list[str] | None = None,
    sample_a: int = 0,
    sample_b: int = 0,
) -> RunDiff:
    """Diffs one sample per task."""
    rp = open_runs(run_a, run_b, task_ids)
    pairs, missing = [], list(rp.missing)
    for task_id in rp.task_ids:
        try:
            ta, tb = read_trace(run_a, task_id, sample_a), read_trace(run_b, task_id, sample_b)
        except FileNotFoundError:
            missing.append(f"{task_id}: no sample {sample_a} in A or no sample {sample_b} in B")
            continue
        pair = diff_pair(ta, tb, rp.keys)
        pair.failed_a, pair.failed_b = rp.failed_checks(ta), rp.failed_checks(tb)
        pairs.append(pair)
    return RunDiff(rp.label_a, rp.label_b, pairs, missing, rp.warnings_after_scoring())


def changes(a: Any, b: Any, path: str = "") -> list[str]:
    """Where two canonical values differ, as `path: old → new` lines."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            p = f"{path}.{k}" if path else k
            if k not in a:
                out.append(f"{p}: (none) → {_brief(b[k])}")
            elif k not in b:
                out.append(f"{p}: {_brief(a[k])} → (none)")
            else:
                out += changes(a[k], b[k], p)
        return out
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [
            c
            for n, (x, y) in enumerate(zip(a, b, strict=True))
            for c in changes(x, y, f"{path}[{n}]")
        ]
    if dumps(a) == dumps(b):
        return []
    return [f"{path or 'value'}: {_brief(a)} → {_brief(b)}"]


def _end(trace: Trace) -> Unit:
    answer = next((s for s in trace.steps if isinstance(s, FinalAnswerStep)), None)
    last = trace.steps[-1].index if trace.steps else None
    if trace.status != "ok" or answer is None:
        reason = trace.error or ""
        return Unit(f"stopped: {trace.status}", reason, last, value=reason)
    ok, parsed = parse_json_answer(answer.text)
    # JSON answers compare by content; text answers ignore line breaks and spacing.
    structured = ok and isinstance(parsed, dict | list)
    value = canonical(parsed) if structured else " ".join(answer.text.split())
    return Unit(ANSWER, dumps(value), answer.index, value=value)


def _order(u: Unit) -> tuple[str, str]:
    return (u.key, u.result)


def _failed(results: list[Any]) -> list[str]:
    return [r.scorer for r in results if r.passed is False]


def _brief(value: Any, limit: int = 60) -> str:
    text = value if isinstance(value, str) else dumps(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"
