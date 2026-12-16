"""The `judge` check: a model grades one part of an answer against the task set's rubric.

Verdicts are saved in the run folder, keyed by everything the judge sees. A model can't be made to
answer the same way twice, so the saved verdict is what keeps re-scoring stable and free: only
`splitpoint judge` calls the model, and `score`, `diff` and `check` read what it saved. Each verdict
names its judge, the model and effort that gave it, so verdicts from two judges are never mixed
without a word.
"""

from __future__ import annotations

import csv
import hashlib
import json
import random
import re
import threading
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import NoReturn, Protocol

import yaml
from pydantic import BaseModel

from splitpoint.errors import HarnessAbort
from splitpoint.recorder import Recorder
from splitpoint.schema import ToolCallStep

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
    effort: str | None
    cost_usd: float | None = None  # at API list prices; nothing is billed

    @property
    def judge(self) -> str:
        return judge_name(self.model, self.effort)


def judge_name(model: str, effort: str | None) -> str:
    return model if effort is None else f"{model} at {effort} effort"


class RubricError(Exception):
    """A rubric file that is missing, or whose front matter is wrong."""


@dataclass(frozen=True)
class Rubric:
    text: str  # as the judge reads it, without the front matter
    sees_tool_results: bool = False


FRONT_MATTER = re.compile(r"---\n(.*?)\n?---\n?", re.DOTALL)


def read_rubric(task_dir: Path, name: str) -> Rubric:
    """A rubric file. Front matter `sees: tool_results` shows the judge what the tools returned."""
    file = task_dir / name
    if not file.is_file():
        raise RubricError(f"rubric {name} not found in {task_dir}")
    raw = file.read_text()
    if not (m := FRONT_MATTER.match(raw)):
        return Rubric(raw)
    try:
        meta = yaml.safe_load(m.group(1))
    except yaml.YAMLError:
        meta = None
    if meta != {"sees": "tool_results"}:
        raise RubricError(f"rubric {name}: its front matter may only say `sees: tool_results`")
    return Rubric(raw[m.end() :], sees_tool_results=True)


def render_tool_results(calls: list[ToolCallStep]) -> str:
    """The agent's tool calls in order, each with its arguments and what it returned."""
    out = []
    for n, c in enumerate(calls, 1):
        error = ' error="true"' if c.is_error else ""
        args = json.dumps(c.args, ensure_ascii=False)
        result = c.result if isinstance(c.result, str) else json.dumps(c.result, ensure_ascii=False)
        out.append(
            f'<call n="{n}" name="{c.name}"{error}>\nargs: {args}\nresult: {result}\n</call>'
        )
    return "\n".join(out)


@dataclass(frozen=True)
class Ask:
    """One judge check on one sample: what the judge sees."""

    rubric: str
    task_input: str
    answer: str
    path: str | None  # the graded part; None grades the whole answer
    part: str  # its value, as text
    tool_results: str | None = None  # only when the rubric asks to see them

    @property
    def key(self) -> str:
        seen: list[str | None] = [self.rubric, self.task_input, self.answer, self.path]
        if self.tool_results is not None:  # left out otherwise, so saved verdicts keep their keys
            seen.append(self.tool_results)
        return hashlib.sha256(json.dumps(seen).encode()).hexdigest()[:24]

    def prompt(self) -> str:
        graded = "the whole answer" if self.path is None else f"the part at `{self.path}`"
        part = "" if self.path is None else f"\n<part path={self.path!r}>\n{self.part}\n</part>\n"
        tools, note = "", ""
        if self.tool_results is not None:
            tools = f"\n<tool_results>\n{self.tool_results or '(no tool calls)'}\n</tool_results>\n"
            note = " <tool_results> holds the agent's tool calls in order, and what each returned."
        return (
            f"<task>\n{self.task_input}\n</task>\n\n<answer>\n{self.answer}\n</answer>\n{tools}"
            f"{part}\n<rubric>\n{self.rubric}\n</rubric>\n\n"
            f"Grade {graded} against the rubric.{note}"
        )


@dataclass
class Judging:
    """One run's saved verdicts, and the judge checks that scoring found without one."""

    task_dir: Path
    verdicts: dict[str, Verdict] = field(default_factory=dict)
    waiting: dict[str, Ask] = field(default_factory=dict)
    found: int = 0
    seen: list[Ask] = field(default_factory=list)  # every lookup, in order
    unusable: dict[str, str] = field(default_factory=dict)  # rubric file: why it can't be used
    judge: str | None = None  # when set, a verdict from any other judge counts as missing
    judged_by: set[str] = field(default_factory=set)  # the judges of the verdicts found
    _rubrics: dict[str, Rubric] = field(default_factory=dict)

    def lookup(
        self,
        rubric: str,
        task_input: str,
        answer: str,
        path: str | None,
        part: str,
        tool_calls: list[ToolCallStep],
    ):
        """The saved verdict, or None (the check then waits for `splitpoint judge`)."""
        if rubric not in self._rubrics:
            try:
                self._rubrics[rubric] = read_rubric(self.task_dir, rubric)
            except RubricError as exc:
                self.unusable[rubric] = str(exc)
                raise
        r = self._rubrics[rubric]
        tools = render_tool_results(tool_calls) if r.sees_tool_results else None
        ask = Ask(r.text, task_input, answer, path, part, tools)
        self.seen.append(ask)
        verdict = self.verdicts.get(ask.key)
        if verdict is not None and self.judge not in (None, verdict.judge):
            verdict = None
        if verdict is None:
            self.waiting[ask.key] = ask
        else:
            self.found += 1
            self.judged_by.add(verdict.judge)
        return verdict


def mixed_judges(names: Iterable[str]) -> list[str]:
    """A warning when the verdicts read came from more than one judge."""
    judges = sorted(set(names))
    if len(judges) < 2:
        return []
    return [
        f"the verdicts come from {len(judges)} judges ({'; '.join(judges)}), so they can't be "
        "compared: judge again with one --model and --effort"
    ]


def load(run_dir: Path, task_dir: Path) -> Judging:
    file = run_dir / FILE
    saved = json.loads(file.read_text()) if file.exists() else {}
    # Verdicts saved before the effort was recorded were asked at the default then, medium.
    verdicts = {k: Verdict.model_validate({"effort": "medium"} | v) for k, v in saved.items()}
    return Judging(task_dir, verdicts)


def save(run_dir: Path, judging: Judging) -> None:
    data = {k: v.model_dump() for k, v in sorted(judging.verdicts.items())}
    tmp = run_dir / f"{FILE}.tmp"
    tmp.write_text(json.dumps(data, indent=1) + "\n")
    tmp.replace(run_dir / FILE)


class AskModel(Protocol):
    """A judge: one model at one effort. Its verdicts name both."""

    model: str
    effort: str | None

    def __call__(self, ask: Ask, /) -> Verdict: ...


class ClaudeJudge:
    """Asks the model through headless Claude Code on the user's login, with no tools."""

    def __init__(self, model: str = MODEL, effort: str | None = EFFORT):
        from splitpoint.adapters.claude_code import ClaudeCode, default_claude_bin

        self.model, self.effort = model, effort
        self._cc = ClaudeCode(
            model=model, system_prompt=SYSTEM, effort=effort, claude_bin=(default_claude_bin(),)
        )

    def __call__(self, ask: Ask, /) -> Verdict:
        rec = Recorder(run_id="judge", task_id="judge", sample_index=0)
        prompt = ask.prompt()
        out = json.loads(self._cc.run(prompt, rec, max_turns=4, timeout_s=300, json_schema=SCHEMA))
        return Verdict(
            passed=out["verdict"] == "pass",
            reason=out["reason"],
            model=self.model,
            effort=self.effort,
            cost_usd=rec.usage.cost_usd,
        )


@dataclass
class JudgeResult:
    judged: list[Verdict]  # verdicts asked for now
    already: int  # checks that had a saved verdict from this judge
    stopped: str | None = None  # why judging stopped early, e.g. a usage limit
    replaced: int = 0  # verdicts from another judge, replaced by this one's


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
                key = futures[done]
                result.replaced += key in judging.verdicts
                judging.verdicts[key] = verdict
                del judging.waiting[key]
                result.judged.append(verdict)
                save(run_dir, judging)
    return result


def look_up(
    run_dir: Path,
    tasks_path: Path | None = None,
    judge: str | None = None,
    task_ids: Iterable[str] | None = None,
) -> Judging:
    """The judge checks of the run, or of those tasks, looked up as scoring does."""
    from splitpoint.scoring import load_run_tasks, score_trace
    from splitpoint.storage import read_traces

    rt = load_run_tasks(run_dir, tasks_path)
    judging = load(run_dir, rt.task_dir)
    judging.judge = judge
    wanted = set(rt.tasks) if task_ids is None else set(rt.tasks) & set(task_ids)
    for trace in read_traces(run_dir):
        if trace.task_id in wanted:
            score_trace(rt.tasks[trace.task_id].task, trace, rt.keys, judging)
    return judging


def judge_run(
    run_dir: Path,
    tasks_path: Path | None = None,
    ask_model: AskModel | None = None,
    concurrency: int = 4,
) -> JudgeResult:
    """Ask for every judge check in the run with no verdict from this judge, then re-score it."""
    from splitpoint.scoring import score_run

    ask_model = ask_model or ClaudeJudge()
    judging = look_up(run_dir, tasks_path, judge_name(ask_model.model, ask_model.effort))
    if judging.unusable:
        raise RubricError("; ".join(judging.unusable[k] for k in sorted(judging.unusable)))
    result = JudgeResult([], judging.found)
    if judging.waiting:
        result = judge_waiting(run_dir, judging, ask_model, concurrency)
    score_run(run_dir, tasks_path)
    return result


# --- checking the judge against a person ------------------------------------------------

SHEET = "labels.csv"
COLUMNS = [
    "id",
    "task",
    "sample",
    "rubric",
    "question",
    "graded",
    "part",
    "answer",
    "tool_results",
    "label",
]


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
        rubric_file.update({r.text: name for name, r in judging._rubrics.items()})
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
                    "tool_results": ask.tool_results or "",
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
    judges: list[str]  # of the verdicts compared


def agreement(run_dir: Path, sheet: Path) -> Agreement:
    """How often the judge agrees with a person's labels, and Cohen's kappa."""
    verdicts = load(run_dir, run_dir).verdicts
    pairs, disagreements, unlabelled, judges = [], [], 0, set()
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
            judges.add(verdict.judge)
            pairs.append((label == "pass", verdict.passed))
            if (label == "pass") != verdict.passed:
                disagreements.append((row["task"], row["graded"], label, verdict))
    n = len(pairs)
    agreed = sum(a == b for a, b in pairs)
    return Agreement(n, agreed, _kappa(pairs), disagreements, unlabelled, sorted(judges))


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
