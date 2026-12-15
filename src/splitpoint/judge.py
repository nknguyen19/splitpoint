"""The `judge` check: a model grades one part of an answer against the task set's rubric.

Verdicts are saved in the run folder, keyed by everything the judge sees. A model can't be made to
answer the same way twice, so the saved verdict is what keeps re-scoring stable and free: only
`splitpoint judge` calls the model, and `score`, `diff` and `check` read what it saved.
"""

from __future__ import annotations

import csv
import hashlib
import json
import random
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import NoReturn

from pydantic import BaseModel

from splitpoint.errors import HarnessAbort
from splitpoint.recorder import Recorder

MODEL = "claude-sonnet-5-5"
EFFORT = "medium"
FILE = "judgements.json"

SYSTEM = """\
You grade one part of an AI agent's answer against a rubric. You see the task the agent was \
given, its whole answer, and the part to grade. Grade only that part, using the rest as context. \
Follow the rubric strictly; grade nothing it does not ask for. Give the verdict and one or two \
sentences of reason."""

SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["pass", "fail"]},
        "reason": {"type": "string"},
    },
    "required": ["verdict", "reason"],
    "additionalProperties": False,
}


class Verdict(BaseModel):
    passed: bool
    reason: str
    model: str
    cost_usd: float | None = None  # at API list prices; nothing is billed


class RubricMissing(Exception):
    pass


@dataclass(frozen=True)
class Ask:
    """One judge check on one sample: what the judge sees."""

    rubric: str
    task_input: str
    answer: str
    path: str | None  # the graded part; None grades the whole answer
    part: str  # its value, as text

    @property
    def key(self) -> str:
        seen = json.dumps([self.rubric, self.task_input, self.answer, self.path])
        return hashlib.sha256(seen.encode()).hexdigest()[:24]

    def prompt(self) -> str:
        graded = "the whole answer" if self.path is None else f"the part at `{self.path}`"
        part = "" if self.path is None else f"\n<part path={self.path!r}>\n{self.part}\n</part>\n"
        return (
            f"<task>\n{self.task_input}\n</task>\n\n<answer>\n{self.answer}\n</answer>\n{part}\n"
            f"<rubric>\n{self.rubric}\n</rubric>\n\nGrade {graded} against the rubric."
        )


@dataclass
class Judging:
    """One run's saved verdicts, and the judge checks that scoring found without one."""

    task_dir: Path
    verdicts: dict[str, Verdict] = field(default_factory=dict)
    waiting: dict[str, Ask] = field(default_factory=dict)
    found: int = 0
    seen: list[Ask] = field(default_factory=list)  # every lookup, in order
    missing: set[str] = field(default_factory=set)  # rubric files not found
    _rubrics: dict[str, str] = field(default_factory=dict)

    def lookup(self, rubric: str, task_input: str, answer: str, path: str | None, part: str):
        """The saved verdict, or None (the check then waits for `splitpoint judge`)."""
        if rubric not in self._rubrics:
            file = self.task_dir / rubric
            if not file.is_file():
                self.missing.add(rubric)
                raise RubricMissing(f"rubric {rubric} not found in {self.task_dir}")
            self._rubrics[rubric] = file.read_text()
        ask = Ask(self._rubrics[rubric], task_input, answer, path, part)
        self.seen.append(ask)
        verdict = self.verdicts.get(ask.key)
        if verdict is None:
            self.waiting[ask.key] = ask
        else:
            self.found += 1
        return verdict


def load(run_dir: Path, task_dir: Path) -> Judging:
    file = run_dir / FILE
    saved = json.loads(file.read_text()) if file.exists() else {}
    return Judging(task_dir, {k: Verdict.model_validate(v) for k, v in saved.items()})


def save(run_dir: Path, judging: Judging) -> None:
    data = {k: v.model_dump() for k, v in sorted(judging.verdicts.items())}
    tmp = run_dir / f"{FILE}.tmp"
    tmp.write_text(json.dumps(data, indent=1) + "\n")
    tmp.replace(run_dir / FILE)


AskModel = Callable[[Ask], Verdict]


def claude_judge(model: str = MODEL, effort: str | None = EFFORT) -> AskModel:
    """Ask the model through headless Claude Code on the user's login, with no tools."""
    from splitpoint.adapters.claude_code import ClaudeCode, default_claude_bin

    cc = ClaudeCode(
        model=model, system_prompt=SYSTEM, effort=effort, claude_bin=(default_claude_bin(),)
    )

    def ask(a: Ask) -> Verdict:
        rec = Recorder(run_id="judge", task_id="judge", sample_index=0)
        out = json.loads(cc.run(a.prompt(), rec, max_turns=4, timeout_s=300, json_schema=SCHEMA))
        return Verdict(
            passed=out["verdict"] == "pass",
            reason=out["reason"],
            model=model,
            cost_usd=rec.usage.cost_usd,
        )

    return ask


@dataclass
class JudgeResult:
    judged: list[Verdict]  # verdicts asked for now
    already: int  # checks that had a saved verdict
    stopped: str | None = None  # why judging stopped early, e.g. a usage limit


def judge_waiting(
    run_dir: Path, judging: Judging, ask_model: AskModel, concurrency: int = 4
) -> JudgeResult:
    """Ask for every waiting check and save each verdict as it comes, so a stop loses none."""
    result = JudgeResult([], judging.found)
    lock = threading.Lock()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = {pool.submit(ask_model, a): key for key, a in judging.waiting.items()}
        for done in as_completed(futures):
            try:
                verdict = done.result()
            except (HarnessAbort, RuntimeError, TimeoutError, ValueError) as exc:
                result.stopped = result.stopped or str(exc)
                for f in futures:
                    f.cancel()
                continue
            with lock:
                judging.verdicts[futures[done]] = verdict
                result.judged.append(verdict)
                save(run_dir, judging)
    judging.waiting = {k: a for k, a in judging.waiting.items() if k not in judging.verdicts}
    return result


def judge_run(
    run_dir: Path,
    tasks_path: Path | None = None,
    ask_model: AskModel | None = None,
    concurrency: int = 4,
) -> JudgeResult:
    """Ask for every judge check in the run that has no saved verdict, then re-score the run."""
    from splitpoint.scoring import load_run_tasks, score_run, score_trace
    from splitpoint.storage import read_traces

    rt = load_run_tasks(run_dir, tasks_path)
    judging = load(run_dir, rt.task_dir)
    for trace in read_traces(run_dir):
        if trace.task_id in rt.tasks:
            score_trace(rt.tasks[trace.task_id].task, trace, rt.keys, judging)
    if judging.missing:
        raise RubricMissing(
            f"rubrics not found in {rt.task_dir}: {', '.join(sorted(judging.missing))}"
        )
    result = JudgeResult([], judging.found)
    if judging.waiting:
        result = judge_waiting(run_dir, judging, ask_model or claude_judge(), concurrency)
    score_run(run_dir, tasks_path)
    return result


# --- checking the judge against a person ------------------------------------------------

SHEET = "labels.csv"
COLUMNS = ["id", "task", "sample", "rubric", "question", "graded", "part", "answer", "label"]


def label_sheet(run_dir: Path, out: Path, n: int = 20, seed: int = 0) -> int:
    """Write n judged checks, verdicts hidden, for a person to label pass or fail."""
    from splitpoint.scoring import load_run_tasks, score_trace
    from splitpoint.storage import read_traces

    rt = load_run_tasks(run_dir)
    judging = load(run_dir, rt.task_dir)
    rubric_file: dict[str, str] = {}  # rubric text to its file, as tasks name it
    rows: dict[str, dict[str, str]] = {}  # one row per verdict, from its first sample
    for trace in read_traces(run_dir):
        if trace.task_id not in rt.tasks:
            continue
        before = len(judging.seen)
        score_trace(rt.tasks[trace.task_id].task, trace, rt.keys, judging)
        rubric_file.update({text: name for name, text in judging._rubrics.items()})
        for ask in judging.seen[before:]:
            if ask.key in judging.verdicts and ask.key not in rows:
                graded = "the whole answer" if ask.path is None else ask.path
                rows[ask.key] = {
                    "id": ask.key,
                    "task": trace.task_id,
                    "sample": str(trace.sample_index),
                    "rubric": rubric_file[ask.rubric],
                    "question": ask.task_input,
                    "graded": graded,
                    "part": ask.part,
                    "answer": ask.answer,
                    "label": "",
                }
    picked = random.Random(seed).sample(sorted(rows), min(n, len(rows)))
    with out.open("w", newline="") as f:
        writer = csv.DictWriter(f, COLUMNS)
        writer.writeheader()
        writer.writerows(rows[k] for k in sorted(picked, key=lambda k: rows[k]["task"]))
    return len(picked)


@dataclass
class Agreement:
    n: int
    agreed: int
    kappa: float | None  # None when chance alone would explain full agreement
    disagreements: list[tuple[str, str, str, Verdict]]  # task, graded, label, verdict
    unlabelled: int


def agreement(run_dir: Path, sheet: Path) -> Agreement:
    """How often the judge agrees with a person's labels, and Cohen's kappa."""
    verdicts = load(run_dir, run_dir).verdicts
    pairs, disagreements, unlabelled = [], [], 0
    with sheet.open(newline="") as f:
        reader = csv.reader(f)
        header = next(reader, [])
        if missing := sorted({"id", "label"} - set(header)):
            _not_as_written(sheet, f"no {', '.join(f'`{c}`' for c in missing)} column")
        for fields in reader:
            if len(fields) != len(header):
                _not_as_written(
                    sheet,
                    f"line {reader.line_num} has {len(fields)} fields, the header {len(header)}",
                )
            row = dict(zip(header, fields, strict=True))
            label = row["label"].strip().lower()
            if label not in ("pass", "fail") or row["id"] not in verdicts:
                unlabelled += 1
                continue
            verdict = verdicts[row["id"]]
            pairs.append((label == "pass", verdict.passed))
            if (label == "pass") != verdict.passed:
                disagreements.append((row["task"], row["graded"], label, verdict))
    n = len(pairs)
    agreed = sum(a == b for a, b in pairs)
    return Agreement(n, agreed, _kappa(pairs), disagreements, unlabelled)


def _not_as_written(sheet: Path, problem: str) -> NoReturn:
    raise ValueError(
        f"{sheet} is not as `splitpoint labels` wrote it: {problem}. An editor may have padded "
        "the columns or dropped the quotes around text with commas. Label a fresh copy from "
        "`splitpoint labels RUN --out FILE`, in a spreadsheet app or a plain text editor."
    )


def _kappa(pairs: list[tuple[bool, bool]]) -> float | None:
    if not pairs:
        return None
    n = len(pairs)
    observed = sum(a == b for a, b in pairs) / n
    person = sum(a for a, _ in pairs) / n
    model = sum(b for _, b in pairs) / n
    chance = person * model + (1 - person) * (1 - model)
    return None if chance == 1 else (observed - chance) / (1 - chance)
