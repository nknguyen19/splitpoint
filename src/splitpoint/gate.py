"""The CI gate: did the candidate run get worse than the baseline, by more than luck?

Exists because a few samples of one task rarely tell a real drop from luck. So the gate also pools
the tasks, and it deals samples between the runs at random, as `diff` does, to see how big a change
luck makes.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from itertools import accumulate
from math import comb, floor
from pathlib import Path
from statistics import fmean
from typing import Literal

from splitpoint.diff import open_runs
from splitpoint.judge import mixed_judges
from splitpoint.storage import read_manifest, read_traces

MAX_DROP = 5.0  # points of pass rate
ALPHA = 0.025  # for each of the two tests, so an A/A pair fails at most 5% of the time
TRIES = 10_000

EXIT_OK, EXIT_WORSE, EXIT_HARNESS = 0, 1, 2

Class = Literal["pass", "fail", "flaky"]


@dataclass
class TaskGate:
    task_id: str
    passed_a: int
    scored_a: int
    passed_b: int
    scored_b: int
    verdict: Literal["worse", "better", "same"] = "same"

    @property
    def change(self) -> float:
        """The change in pass rate, in points."""
        return _change(self.passed_a, self.scored_a, self.passed_b, self.scored_b)

    def klass(self, side: Literal["a", "b"]) -> Class:
        passed, scored = (
            (self.passed_a, self.scored_a) if side == "a" else (self.passed_b, self.scored_b)
        )
        return "pass" if passed == scored else "fail" if passed == 0 else "flaky"


@dataclass
class Gate:
    label_a: str
    label_b: str
    max_drop: float = MAX_DROP
    tasks: list[TaskGate] = field(default_factory=list)
    rate_a: float = 0.0  # mean pass rate over tasks, in points
    rate_b: float = 0.0
    change: float = 0.0  # mean change in pass rate over tasks, in points
    noise: float = 0.0  # the drop in the mean pass rate that luck reaches
    task_noise: float = 0.0  # the drop in one task's pass rate that luck reaches
    errored: int = 0  # candidate samples that stopped with an error
    errors: list[str] = field(default_factory=list)  # why the runs can't be compared
    warnings: list[str] = field(default_factory=list)

    @property
    def worse(self) -> list[TaskGate]:
        return [t for t in self.tasks if t.verdict == "worse"]

    @property
    def dropped(self) -> bool:
        """The mean pass rate fell by more than `max_drop` and more than luck would."""
        return -self.change > self.max_drop and -self.change > self.noise

    @property
    def exit_code(self) -> int:
        if self.errors:
            return EXIT_HARNESS
        return EXIT_WORSE if self.worse or self.dropped else EXIT_OK


def check(
    baseline: Path,
    candidate: Path,
    task_ids: list[str] | None = None,
    max_drop: float = MAX_DROP,
) -> Gate:
    """Compare the candidate's tasks (or `task_ids`) with the same tasks in the baseline."""
    ma, mb = read_manifest(baseline), read_manifest(candidate)
    gate = Gate(ma.label, mb.label, max_drop)
    hash_a, hash_b = ma.metadata.get("data_hash"), mb.metadata.get("data_hash")
    if hash_a and hash_b and hash_a != hash_b:
        gate.errors.append(f"the runs used different data (data_hash {hash_a} vs {hash_b})")
    wanted = []
    for task_id in task_ids or sorted(mb.tasks):
        if task_id not in mb.tasks:
            gate.errors.append(f"{task_id}: the candidate did not run it")
        elif task_id not in ma.tasks:
            note = f"{task_id}: new since the baseline, not compared"
            (gate.errors if task_ids else gate.warnings).append(note)
        elif ma.tasks[task_id] != mb.tasks[task_id]:
            gate.errors.append(f"{task_id}: the task file changed since the baseline")
        else:
            wanted.append(task_id)
    if not task_ids and (left := len(set(ma.tasks) - set(mb.tasks))):
        gate.warnings.append(f"{left} baseline tasks not run by the candidate, not compared")
    if not wanted:
        gate.errors.append("no task to compare")
        return gate

    rp = open_runs(baseline, candidate, wanted)
    if not rp.tasks:
        gate.errors += [w for w in rp.warnings if w.startswith("not scored")]
        return gate
    gate.warnings += rp.warnings
    counts = {t: [0, 0, 0, 0] for t in wanted}  # passed_a, scored_a, passed_b, scored_b
    ran = 0
    for side, run in ((0, baseline), (2, candidate)):
        for trace in read_traces(run):
            if trace.task_id not in counts:
                continue
            if side == 2:
                ran += 1
                gate.errored += trace.status == "error"
            failed = rp.failed_checks(trace)
            if failed is not None:
                counts[trace.task_id][side] += not failed
                counts[trace.task_id][side + 1] += 1
    if ran and gate.errored == ran:
        gate.errors.append(f"all {ran} candidate samples stopped with an error")
    # A judged run would count failures the other can't, so compare judged with judged only.
    waiting = sum(len(j.waiting) for j in rp.judging.values())
    if waiting and any(j.found for j in rp.judging.values()):
        gate.errors.append(
            f"{waiting} judge checks have no verdict: judge both runs or neither "
            "(`splitpoint judge RUN`)"
        )
    elif waiting:
        gate.warnings.append(f"{waiting} judge checks not judged in either run; they don't count")
    gate.errors += mixed_judges(rp.judged_by())
    for task_id, (pa, sa, pb, sb) in counts.items():
        if sa and sb:
            gate.tasks.append(TaskGate(task_id, pa, sa, pb, sb))
        else:
            where = "the candidate" if sa else "the baseline"
            gate.errors.append(f"{task_id}: no scored samples in {where}")
    if gate.tasks:
        judge(gate)
    return gate


def judge(gate: Gate, seed: int = 0) -> None:
    """Set the pass rates, the noise levels and each task's verdict from the counts."""
    tasks = gate.tasks
    gate.rate_a = fmean(100 * t.passed_a / t.scored_a for t in tasks)
    gate.rate_b = fmean(100 * t.passed_b / t.scored_b for t in tasks)
    gate.change = fmean(t.change for t in tasks)  # summed as the shuffles are, for exact ties
    tries = _shuffles(tasks, random.Random(seed))
    at = floor(ALPHA * len(tries))
    gate.noise = sorted((-fmean(c) for c in tries), reverse=True)[at]
    gate.task_noise = sorted((-min(c) for c in tries), reverse=True)[at]
    gain_noise = sorted((max(c) for c in tries), reverse=True)[at]
    for t in tasks:
        if -t.change > gate.task_noise:
            t.verdict = "worse"
        elif t.change > gain_noise:
            t.verdict = "better"


def _shuffles(tasks: list[TaskGate], rng: random.Random) -> list[tuple[float, ...]]:
    """Per try, each task's change when its samples are dealt between the two runs at random."""
    columns = []
    for t in tasks:
        sa, sb = t.scored_a, t.scored_b
        passed, scored = t.passed_a + t.passed_b, sa + sb
        ways = [comb(passed, x) * comb(scored - passed, sa - x) for x in range(sa + 1)]
        changes = [_change(x, sa, passed - x, sb) for x in range(sa + 1)]
        draws = rng.choices(range(sa + 1), cum_weights=list(accumulate(ways)), k=TRIES)
        columns.append([changes[x] for x in draws])
    return list(zip(*columns, strict=True))


def _change(passed_a: int, scored_a: int, passed_b: int, scored_b: int) -> float:
    # One formula for real and shuffled counts, so equal changes compare equal.
    return 100 * (passed_b * scored_a - passed_a * scored_b) / (scored_a * scored_b)
