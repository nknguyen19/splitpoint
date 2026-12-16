"""Compares all samples of each task in two runs, and names the step where the versions part.

Each sample becomes a set of features: each tool call with its result, each tool it used (with
any args), the answer, and each check it failed. Order is ignored, because samples of one
version often make the same calls in a different order; a call made again with the same result
is a feature of its own, so loops still show. A feature splits the versions when the share of
samples that have it differs by at least `threshold` and by more than noise: the gap that
shuffling the samples between the two versions reaches in more than 5% of tries.
"""

from __future__ import annotations

import math
import random
import statistics
from collections import Counter
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Literal

from splitpoint.diff import ANSWER, open_runs, units
from splitpoint.schema import Trace
from splitpoint.stepkeys import StepKeys
from splitpoint.storage import read_traces

THRESHOLD = 0.3
ALPHA = 0.05  # the share of shuffles allowed to beat the noise level
TRIES = 2000  # shuffles per task when there are more ways to split the samples than this

Verdict = Literal["split", "different_answer", "within_noise", "same"]
Outcome = tuple[str, bool | None, str]  # (answer, passed, failed checks other than the answer's)
FAILED = "failed"  # the outcome feature of a sample that failed any check
ANSWER_CHECK = "final_answer"


@dataclass(frozen=True)
class Feature:
    kind: Literal["step", "tool", "answer", "check", "outcome"]
    # step: `tool({key args})`; tool: its name; answer: "answer" or "stopped: <status>";
    # check: its name
    key: str
    result: str = ""  # step: what came back; answer: the answer
    nth: int = 1  # step: 2 for the same call with the same result again; tool: 2 for its 2nd use

    @property
    def tool(self) -> str:
        return self.key.split("(", 1)[0]


@dataclass
class Sample:
    features: dict[Feature, int]  # feature -> its step number; answers and checks come last
    outcome: Outcome


@dataclass
class Row:
    feature: Feature
    count_a: int
    count_b: int
    gap: float  # the difference in the share of samples that have the feature
    step: int | None = None  # its typical step number; None for answers and checks
    others: list[Row] = field(default_factory=list)  # a split step: the same call, other results


@dataclass
class TaskSplit:
    task_id: str
    k_a: int
    k_b: int
    noise: float
    biggest: float  # the largest gap of any feature
    steps: list[Row]  # steps and tool uses that differ beyond noise, earliest first
    answers: list[Row]  # answers, failed checks and the pass rate, where they differ beyond noise
    outcomes_a: Counter[Outcome]
    outcomes_b: Counter[Outcome]
    need_k: int | None = None  # pass rates differ, but within noise: a rough k per side to tell

    @property
    def verdict(self) -> Verdict:
        if self.steps:
            return "split"
        if self.answers:
            return "different_answer"
        return "within_noise" if self.need_k else "same"

    def passed(self, side: str) -> tuple[int, int]:
        """(passed, scored) samples of side 'a' or 'b'."""
        outcomes = self.outcomes_a if side == "a" else self.outcomes_b
        return (
            sum(n for (_, ok, _), n in outcomes.items() if ok),
            sum(n for (_, ok, _), n in outcomes.items() if ok is not None),
        )


@dataclass
class RunSplits:
    label_a: str
    label_b: str
    tasks: list[TaskSplit]
    missing: list[str]
    warnings: list[str]


def sample(trace: Trace, keys: StepKeys | None, failed: list[str] | None) -> Sample:
    us = units(trace, keys)
    seen: Counter[tuple[str, str]] = Counter()
    used: Counter[str] = Counter()
    features: dict[Feature, int] = {}
    for n, u in enumerate(us[:-1], 1):
        seen[(u.key, u.result)] += 1
        used[u.tool] += 1
        features[Feature("step", u.key, u.result, seen[(u.key, u.result)])] = n
        features[Feature("tool", u.tool, nth=used[u.tool])] = n
    end = us[-1]
    features[Feature("answer", end.key, end.result)] = len(us)
    for name in failed or []:
        features[Feature("check", name)] = len(us)
    if failed:
        features[Feature("outcome", FAILED)] = len(us)
    answer = end.result if end.key == ANSWER else end.key
    # A right-looking answer can fail another check, e.g. tool_calls; name it so "×1 ✗" makes sense.
    others = dict.fromkeys(f.split(".")[0] for f in failed or [] if f.split(".")[0] != ANSWER_CHECK)
    return Sample(features, (answer, None if failed is None else not failed, ", ".join(others)))


def compare(
    task_id: str, a: list[Sample], b: list[Sample], threshold: float = THRESHOLD
) -> TaskSplit:
    k_a, k_b = len(a), len(b)
    pooled = a + b
    masks: dict[Feature, int] = {}  # bit i set: pooled sample i has the feature
    for i, s in enumerate(pooled):
        for f in s.features:
            masks[f] = masks.get(f, 0) | (1 << i)
    side_a = (1 << k_a) - 1
    rows = [
        Row(f, (m & side_a).bit_count(), (m >> k_a).bit_count(), _gap(m, side_a, k_a, k_b))
        for f, m in masks.items()
    ]
    noise = _noise(set(masks.values()), k_a, k_b, task_id)
    flagged = [r for r in rows if r.gap >= threshold and r.gap > noise]
    # A tool use says less than a call of that tool, so it shows only when no call does.
    called = {r.feature.tool for r in flagged if r.feature.kind == "step"}
    flagged = [r for r in flagged if r.feature.kind != "tool" or r.feature.key not in called]
    for r in flagged:
        if r.feature.kind in ("step", "tool"):
            r.step = statistics.median_low(
                s.features[r.feature] for s in pooled if r.feature in s.features
            )
    steps, shown = [], set()
    for r in sorted((r for r in flagged if r.step is not None), key=lambda r: (r.step, -r.gap)):
        if id(r) in shown:  # already shown as another result of an earlier call
            continue
        r.others = [
            o
            for o in rows
            if o.feature.kind == "step"
            and o.feature.key == r.feature.key
            and o.feature.nth == r.feature.nth
            and o.feature.result != r.feature.result
        ]
        shown.update(id(o) for o in r.others)
        steps.append(r)
    answers = sorted((r for r in flagged if r.step is None), key=lambda r: -r.gap)

    result = TaskSplit(
        task_id,
        k_a,
        k_b,
        noise,
        max((r.gap for r in rows), default=0.0),
        steps,
        answers,
        Counter(s.outcome for s in a),
        Counter(s.outcome for s in b),
    )
    (pa, sa), (pb, sb) = result.passed("a"), result.passed("b")
    pass_gap = abs(pa / k_a - pb / k_b) if sa == k_a and sb == k_b else 0.0
    if not flagged and pass_gap >= threshold:
        # Noise shrinks roughly like 1/sqrt(k). The next gap one sample could make stands in
        # for the noise, since a gap must beat it, not equal it. Optimistic if the gap was luck.
        k = min(k_a, k_b)
        result.need_k = max(k + 1, math.ceil(k * ((noise + 1 / k) / pass_gap) ** 2))
    return result


def split_runs(
    run_a: Path, run_b: Path, task_ids: list[str] | None = None, threshold: float = THRESHOLD
) -> RunSplits:
    rp = open_runs(run_a, run_b, task_ids)
    by_run = [_by_task(run_a), _by_task(run_b)]
    tasks, missing = [], list(rp.missing)
    for task_id in rp.task_ids:
        ta, tb = (r.get(task_id, []) for r in by_run)
        if not ta or not tb:
            missing.append(f"{task_id}: no samples in {rp.label_b if ta else rp.label_a}")
            continue
        a, b = ([sample(t, rp.keys, rp.failed_checks(t)) for t in ts] for ts in (ta, tb))
        tasks.append(compare(task_id, a, b, threshold))
    return RunSplits(rp.label_a, rp.label_b, tasks, missing, rp.warnings_after_scoring())


def _by_task(run_dir: Path) -> dict[str, list[Trace]]:
    out: dict[str, list[Trace]] = {}
    for t in read_traces(run_dir):
        out.setdefault(t.task_id, []).append(t)
    return out


def _gap(mask: int, group_a: int, k_a: int, k_b: int) -> float:
    # in_a/k_a - (total - in_a)/k_b, scaled by k_a*k_b to one integer before dividing, so equal
    # gaps are equal floats.
    in_a = (mask & group_a).bit_count()
    return abs(in_a * (k_a + k_b) - mask.bit_count() * k_a) / (k_a * k_b)


def _noise(masks: set[int], k_a: int, k_b: int, task_id: str) -> float:
    """The largest gap that chance reaches in more than ALPHA of shuffles."""
    n = k_a + k_b
    # A feature every sample has never makes a gap.
    totals = [(m, m.bit_count() * k_a) for m in masks if m != (1 << n) - 1]
    if not totals:
        return 0.0
    if math.comb(n, k_a) <= TRIES:
        groups = combinations(range(n), k_a)
    else:
        rng = random.Random(task_id)  # fixed per task, so a diff prints the same every time
        groups = (rng.sample(range(n), k_a) for _ in range(TRIES))
    biggest = sorted(
        (
            max(abs((m & g).bit_count() * n - total) for m, total in totals)
            for g in (sum(1 << i for i in group) for group in groups)
        ),
        reverse=True,
    )
    return biggest[math.floor(ALPHA * len(biggest))] / (k_a * k_b)
