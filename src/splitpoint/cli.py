from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer
import yaml
from rich.console import Console
from rich.table import Table

from splitpoint import diff as diffing
from splitpoint import gate as gating
from splitpoint import judge as judges
from splitpoint import runner, scoring, splits
from splitpoint.schema import (
    FinalAnswerStep,
    LLMCallStep,
    RunManifest,
    RunScores,
    Task,
    ToolCallStep,
    Trace,
)
from splitpoint.storage import (
    DEFAULT_RUNS_DIR,
    read_manifest,
    read_trace,
    read_traces,
    resolve_run,
)

app = typer.Typer(no_args_is_help=True, add_completion=False)
console = Console()

# Exit codes: 0 done, 1 the agent got worse (used by `check`), 2 the harness could not run.
EXIT_HARNESS = gating.EXIT_HARNESS
TOY_TASKS = Path(__file__).parent / "examples" / "toy_agent" / "tasks"
DEMO_SLIP = 0.15


@app.command()
def run(
    agent: Annotated[str, typer.Option(help="Agent factory, as 'package.module:function'.")],
    tasks: Annotated[Path, typer.Option(help="A task file, or a folder of them.")],
    label: Annotated[str, typer.Option(help="Name for this agent version, e.g. v1.")],
    k: Annotated[int, typer.Option("-k", help="Samples per task.")] = 3,
    config: Annotated[Path | None, typer.Option(help="YAML file passed to the factory.")] = None,
    set_: Annotated[
        list[str] | None, typer.Option("--set", help="Config override, key=value. Repeatable.")
    ] = None,
    concurrency: Annotated[int, typer.Option(help="Samples run at the same time.")] = 1,
    runs_dir: Annotated[Path, typer.Option(help="Where runs are saved.")] = DEFAULT_RUNS_DIR,
    task: Annotated[list[str] | None, typer.Option(help="Only this task; repeat for more.")] = None,
    judge: Annotated[
        bool, typer.Option("--judge", help="Then judge the run's judge checks (model calls).")
    ] = False,
    check_against: Annotated[
        str | None,
        typer.Option(help="Then check this run against that baseline run; exit as `check` does."),
    ] = None,
) -> None:
    """Run an agent over a task set and save one trace per sample."""
    ask = judges.ClaudeJudge() if judge else None
    try:
        baseline = resolve_run(check_against, runs_dir) if check_against else None
        if ask and baseline:
            ids = task or [t.task.id for t in runner.load_tasks(tasks)]
            _same_judge(baseline, judges.judge_name(ask.model, ask.effort), ids)
        cfg = _load_config(config, set_ or [])
        result = runner.run(
            agent_ref=agent,
            tasks_path=tasks,
            k=k,
            label=label,
            config=cfg,
            runs_dir=runs_dir,
            concurrency=concurrency,
            on_sample_done=_print_sample,
            task_ids=task,
        )
    except runner.RunAborted as exc:
        _stopped(exc)
    except (
        runner.TaskFileError,
        FileNotFoundError,
        ValueError,
        TypeError,
        ImportError,
        AttributeError,
    ) as exc:
        console.print(f"[red]error:[/] {exc}")
        raise typer.Exit(EXIT_HARNESS) from exc

    _print_run(result)
    if ask:
        _judge(result.run_dir, None, ask, concurrency)
    if baseline is not None:
        console.print()
        _check(baseline, result.run_dir, None, gating.MAX_DROP, full=False)


@app.command()
def resume(
    run_ref: Annotated[str, typer.Argument(metavar="RUN", help="Run id or run folder.")],
    runs_dir: Annotated[Path, typer.Option(help="Where runs are saved.")] = DEFAULT_RUNS_DIR,
) -> None:
    """Finish a run that was stopped: run only its missing samples, with the run's own settings.

    Call it from the folder the run was started in, once nothing is writing to the run.
    """
    try:
        result = runner.resume(resolve_run(run_ref, runs_dir), _print_sample)
    except runner.RunAborted as exc:
        _stopped(exc)
    except (
        runner.TaskFileError,
        FileNotFoundError,
        ValueError,
        TypeError,
        ImportError,
        AttributeError,
    ) as exc:
        console.print(f"[red]error:[/] {exc}", highlight=False)
        raise typer.Exit(EXIT_HARNESS) from exc
    _print_run(result, f"{_plural(result.statuses.total(), 'missing sample')} run: ")


def _stopped(exc: runner.RunAborted) -> NoReturn:
    console.print(
        f"\n[red]run stopped:[/] {exc}\nThe run in {exc.run_dir} is incomplete. "
        f"`splitpoint resume {exc.run_dir}` runs the missing samples."
    )
    raise typer.Exit(EXIT_HARNESS) from exc


def _print_run(result: runner.RunResult, what: str = "") -> None:
    counts = ", ".join(f"{n} {s}" for s, n in sorted(result.statuses.items()))
    console.print(f"\nrun [bold]{result.manifest.run_id}[/] → {result.run_dir}  ({what}{counts})")
    usage = _plan_usage(read_traces(result.run_dir))
    if usage:
        console.print(f"plan usage seen during the run: {usage}", highlight=False)


@app.command()
def show(
    run_ref: Annotated[str, typer.Argument(metavar="RUN", help="Run id or run folder.")],
    task: Annotated[str, typer.Argument(help="Task id.")],
    sample: Annotated[int, typer.Option(help="Sample index.")] = 0,
    runs_dir: Annotated[Path, typer.Option(help="Where runs are saved.")] = DEFAULT_RUNS_DIR,
    full: Annotated[bool, typer.Option(help="Do not shorten long values.")] = False,
) -> None:
    """Print one trace, step by step."""
    try:
        run_dir = resolve_run(run_ref, runs_dir)
        manifest = read_manifest(run_dir)
        trace = read_trace(run_dir, task, sample)
    except FileNotFoundError as exc:
        console.print(f"[red]error:[/] {exc}")
        raise typer.Exit(EXIT_HARNESS) from exc
    _render_trace(manifest, trace, full)


@app.command()
def validate(
    tasks: Annotated[Path, typer.Argument(help="A task file, or a folder of them.")],
) -> None:
    """Check that task files parse, without running anything."""
    try:
        loaded = runner.load_tasks(tasks)
    except runner.TaskFileError as exc:
        console.print(f"[red]invalid:[/]\n{exc}")
        raise typer.Exit(EXIT_HARNESS) from exc
    console.print(f"{len(loaded)} tasks OK")


@app.command()
def score(
    run_ref: Annotated[str, typer.Argument(metavar="RUN", help="Run id or run folder.")],
    tasks: Annotated[
        Path | None, typer.Option(help="Task files to score against. Default: the run's own.")
    ] = None,
    runs_dir: Annotated[Path, typer.Option(help="Where runs are saved.")] = DEFAULT_RUNS_DIR,
) -> None:
    """Score every sample of a run, save scores.json next to it, and print a table per task."""
    try:
        run_dir = resolve_run(run_ref, runs_dir)
        scores = scoring.score_run(run_dir, tasks)
    except (FileNotFoundError, ValueError, runner.TaskFileError) as exc:
        console.print(f"[red]error:[/] {exc}")
        raise typer.Exit(EXIT_HARNESS) from exc
    _render_scores(scores)
    console.print(f"\nsaved {run_dir / 'scores.json'}")


@app.command()
def diff(
    run_a: Annotated[str, typer.Argument(metavar="RUN_A", help="The baseline run.")],
    run_b: Annotated[str, typer.Argument(metavar="RUN_B", help="The run to compare with it.")],
    task: Annotated[list[str] | None, typer.Option(help="Only this task; repeat for more.")] = None,
    sample_a: Annotated[
        int | None, typer.Option(help="Compare only this sample of RUN_A with one of RUN_B.")
    ] = None,
    sample_b: Annotated[
        int | None, typer.Option(help="Compare only this sample of RUN_B with one of RUN_A.")
    ] = None,
    threshold: Annotated[
        float, typer.Option(help="The smallest gap in the share of samples worth reporting.")
    ] = splits.THRESHOLD,
    runs_dir: Annotated[Path, typer.Option(help="Where runs are saved.")] = DEFAULT_RUNS_DIR,
    full: Annotated[bool, typer.Option(help="Do not shorten long calls.")] = False,
) -> None:
    """Compare two runs: where their samples take different steps, and whether answers change."""
    try:
        dir_a, dir_b = resolve_run(run_a, runs_dir), resolve_run(run_b, runs_dir)
        ma, mb = read_manifest(dir_a), read_manifest(dir_b)
        one = sample_a is not None or sample_b is not None or ma.k == mb.k == 1
        if one:
            sa, sb = sample_a or 0, sample_b or 0
            result: diffing.RunDiff | splits.RunSplits = diffing.diff_runs(
                dir_a, dir_b, task, sa, sb
            )
        else:
            result = splits.split_runs(dir_a, dir_b, task, threshold)
    except (FileNotFoundError, runner.TaskFileError) as exc:
        console.print(f"[red]error:[/] {exc}")
        raise typer.Exit(EXIT_HARNESS) from exc
    a, b = result.label_a, result.label_b
    if a == b:
        a, b = f"{a} (A)", f"{b} (B)"
    if isinstance(result, diffing.RunDiff):
        console.print(f"[bold]{a}[/] = {dir_a.name}, sample {sa}")
        console.print(f"[bold]{b}[/] = {dir_b.name}, sample {sb}\n")
        _render_diff(result, a, b, full)
    else:
        console.print(f"[bold]{a}[/] = {dir_a.name}, {ma.k} samples a task")
        console.print(f"[bold]{b}[/] = {dir_b.name}, {mb.k} samples a task\n")
        _render_splits(result, a, b, threshold, full)


@app.command()
def check(
    baseline: Annotated[
        str,
        typer.Argument(metavar="BASELINE", help="The run to compare with, e.g. a stored v1 run."),
    ],
    candidate: Annotated[str, typer.Argument(metavar="CANDIDATE", help="The new run.")],
    task: Annotated[list[str] | None, typer.Option(help="Only this task; repeat for more.")] = None,
    max_drop: Annotated[
        float,
        typer.Option(help="The drop in the mean pass rate, in points, that fails if not luck."),
    ] = gating.MAX_DROP,
    runs_dir: Annotated[Path, typer.Option(help="Where runs are saved.")] = DEFAULT_RUNS_DIR,
    full: Annotated[bool, typer.Option(help="List every task; do not shorten long calls.")] = False,
) -> None:
    """Exit 1 if CANDIDATE is worse than BASELINE by more than luck, 2 if they can't be compared."""
    try:
        dir_a, dir_b = resolve_run(baseline, runs_dir), resolve_run(candidate, runs_dir)
    except FileNotFoundError as exc:
        console.print(f"[red]error:[/] {exc}")
        raise typer.Exit(EXIT_HARNESS) from exc
    _check(dir_a, dir_b, task, max_drop, full)


def _check(dir_a: Path, dir_b: Path, task: list[str] | None, max_drop: float, full: bool) -> None:
    raise typer.Exit(_check_report(dir_a, dir_b, task, max_drop, full))


def _check_report(
    dir_a: Path, dir_b: Path, task: list[str] | None, max_drop: float, full: bool
) -> int:
    """Print the gate's report and return its exit code."""
    try:
        result = gating.check(dir_a, dir_b, task, max_drop)
        ka, kb = read_manifest(dir_a).k, read_manifest(dir_b).k
    except (FileNotFoundError, runner.TaskFileError) as exc:
        console.print(f"[red]error:[/] {exc}")
        raise typer.Exit(EXIT_HARNESS) from exc
    a, b = result.label_a, result.label_b
    if a == b:
        a, b = f"{a} (baseline)", f"{b} (candidate)"
    console.print(f"baseline   [bold]{a}[/] = {dir_a.name}, {ka} samples a task")
    console.print(f"candidate  [bold]{b}[/] = {dir_b.name}, {kb} samples a task\n")
    _render_gate(result, dir_a, dir_b, a, b, full)
    return result.exit_code


@app.command("judge")
def judge_run(
    run: Annotated[str, typer.Argument(metavar="RUN", help="The run to judge.")],
    tasks: Annotated[
        Path | None, typer.Option(help="The task folder, if not the one the run recorded.")
    ] = None,
    model: Annotated[str, typer.Option(help="The judge's model.")] = judges.MODEL,
    effort: Annotated[str, typer.Option(help="The judge's effort level.")] = judges.EFFORT,
    concurrency: Annotated[int, typer.Option(help="Judge calls at the same time.")] = 4,
    runs_dir: Annotated[Path, typer.Option(help="Where runs are saved.")] = DEFAULT_RUNS_DIR,
) -> None:
    """Ask for every judge check in RUN with no verdict from this judge, then re-score RUN."""
    try:
        run_dir = resolve_run(run, runs_dir)
    except FileNotFoundError as exc:
        console.print(f"[red]error:[/] {exc}")
        raise typer.Exit(EXIT_HARNESS) from exc
    _judge(run_dir, tasks, judges.ClaudeJudge(model, effort), concurrency)


def _same_judge(baseline: Path, mine: str, task_ids: list[str]) -> None:
    """Stop before the run, not after it, when the gate would refuse the two runs' verdicts."""
    theirs = sorted(judges.look_up(baseline, task_ids=task_ids).judged_by - {mine})
    if theirs:
        raise ValueError(
            f"the baseline's verdicts come from {'; '.join(theirs)}, and `run --judge` asks "
            f"{mine}, so `check` could not compare them. Run without --judge, then "
            "`splitpoint judge RUN` with the baseline's --model and --effort, then "
            "`splitpoint check`."
        )


def _judge(run_dir: Path, tasks: Path | None, ask: judges.AskModel, concurrency: int) -> None:
    try:
        result = judges.judge_run(run_dir, tasks, ask, concurrency)
    except (judges.RubricError, ValueError, FileNotFoundError) as exc:
        console.print(f"[red]error:[/] {exc}")
        raise typer.Exit(EXIT_HARNESS) from exc
    passed = sum(v.passed for v in result.judged)
    costs = [v.cost_usd for v in result.judged]
    total = None if None in costs else sum(costs)  # type: ignore[arg-type]
    cost = "" if total is None else f"; ≈${total:.{2 if total >= 0.1 else 3}f} at API list prices"
    replaced = f"; {result.replaced} replaced another judge's verdict" if result.replaced else ""
    console.print(
        f"judge: {judges.judge_name(ask.model, ask.effort)}\n"
        f"judged {_plural(len(result.judged), 'check')} now ({passed} pass, "
        f"{len(result.judged) - passed} fail{replaced}); {result.already} already had a verdict "
        f"from this judge{cost}",
        highlight=False,
    )
    if result.stopped:
        console.print(
            f"[red]judging stopped:[/] {result.stopped}\nThe verdicts so far are saved; "
            "run the same `splitpoint judge` command again to finish."
        )
        raise typer.Exit(EXIT_HARNESS)


@app.command()
def labels(
    run: Annotated[str, typer.Argument(metavar="RUN", help="A judged run.")],
    n: Annotated[int, typer.Option("-n", help="How many checks to label.")] = 20,
    out: Annotated[
        Path | None, typer.Option(help="The sheet to write; default RUN/labels.csv.")
    ] = None,
    runs_dir: Annotated[Path, typer.Option(help="Where runs are saved.")] = DEFAULT_RUNS_DIR,
) -> None:
    """Write judged checks to a sheet, verdicts hidden, for you to label pass or fail."""
    try:
        run_dir = resolve_run(run, runs_dir)
        sheet = out or run_dir / judges.SHEET
        count = judges.label_sheet(run_dir, sheet, n)
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[red]error:[/] {exc}")
        raise typer.Exit(EXIT_HARNESS) from exc
    console.print(
        f"wrote {_plural(count, 'check')} to {sheet}. Grade each row's part by its rubric, "
        f"a file in {scoring.load_run_tasks(run_dir).task_dir}, as the judge did: fill the label "
        f"column with pass or fail, without looking at the judge's verdicts. Then run "
        f"`splitpoint agreement {run}`."
    )


@app.command()
def agreement(
    run: Annotated[str, typer.Argument(metavar="RUN", help="The judged run.")],
    sheet: Annotated[
        Path | None, typer.Option(help="The labelled sheet; default RUN/labels.csv.")
    ] = None,
    runs_dir: Annotated[Path, typer.Option(help="Where runs are saved.")] = DEFAULT_RUNS_DIR,
) -> None:
    """How often the judge agrees with your labels, and Cohen's kappa."""
    try:
        run_dir = resolve_run(run, runs_dir)
        a = judges.agreement(run_dir, sheet or run_dir / judges.SHEET)
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[red]error:[/] {exc}")
        raise typer.Exit(EXIT_HARNESS) from exc
    if a.n == 0:
        console.print("[yellow]no labelled rows[/]: fill the label column with pass or fail")
        raise typer.Exit(EXIT_HARNESS)
    kappa = "not defined (everything has one label)" if a.kappa is None else f"{a.kappa:.2f}"
    console.print(
        f"judge: {'; '.join(a.judges)}\n"
        f"agreed on {a.agreed} of {a.n} ({100 * a.agreed / a.n:.0f}%); kappa {kappa}",
        highlight=False,
    )
    for w in judges.mixed_judges(a.judges):
        console.print(f"[yellow]warning:[/] {w}")
    for task, graded, label, verdict in a.disagreements:
        console.print(
            f"  {task} {graded}: you {label}, judge {'pass' if verdict.passed else 'fail'}"
        )
        console.print(f"    [dim]judge: {verdict.reason}[/]", highlight=False)
    if a.unlabelled:
        console.print(
            f"[dim]{_plural(a.unlabelled, 'row')} without a pass or fail label skipped[/]"
        )
    console.print(
        "[dim]kappa: agreement beyond what chance gives; 1 is perfect, 0 is chance. With about "
        "20 labels it can move a lot, so read it as a sanity check.[/]"
    )


@app.command()
def demo(
    runs_dir: Annotated[Path, typer.Option(help="Where runs are saved.")] = DEFAULT_RUNS_DIR,
) -> None:
    """A short tour on the toy agent's fake model: no model calls, no account needed."""
    tasks = TOY_TASKS
    agent = "splitpoint.examples.toy_agent.agent:make_agent"

    def toy_run(label: str, variant: str, seed: int) -> Path:
        cfg = {"backend": "scripted", "variant": variant, "slip": DEMO_SLIP, "seed": seed}
        return runner.run(
            agent_ref=agent, tasks_path=tasks, k=6, label=label, config=cfg, runs_dir=runs_dir
        ).run_dir

    console.print(
        "[bold]splitpoint demo[/]: a toy shop agent answers 13 questions with a lookup tool and a "
        "calculator, 6 times each. Its fake model forgets the calculator now and then, as real "
        f"models ignore an instruction now and then ({DEMO_SLIP:.0%} of samples). No model "
        "calls.\n"
    )
    v1 = toy_run("v1", "v1", 1)
    v1_again = toy_run("v1", "v1", 2)
    v2 = toy_run("v2", "v2-tool", 3)

    console.rule("1. The same version, run twice")
    console.print(
        "The two runs differ, because of the slips. Is that a change? "
        f"[bold]splitpoint check {v1.name} {v1_again.name}[/]\n"
    )
    _check_report(v1, v1_again, None, gating.MAX_DROP, full=False)

    console.rule("2. v2, with a planted bug")
    console.print(
        "v2's lookup serves an old price for the cedar desk. "
        f"[bold]splitpoint check {v1.name} {v2.name}[/]\n"
    )
    _check_report(v1, v2, None, gating.MAX_DROP, full=False)

    console.rule("Next")
    for command, what in (
        (f"splitpoint diff {v1.name} {v2.name}", "every task: where v2's samples split off"),
        (f"splitpoint show {v2.name} order-total", "one sample, step by step"),
    ):
        console.print(f"  [bold]{command}[/]\n    [dim]{what}[/]", highlight=False)
    console.print('  Your own agent: see "Plug in your own agent" in the README.')


@app.command("schema")
def export_schema(
    out: Annotated[Path, typer.Option(help="Folder for the JSON Schema files.")] = Path("schemas"),
) -> None:
    """Write JSON Schemas for the task, trace, manifest and scores formats."""
    out.mkdir(parents=True, exist_ok=True)
    models = (("task", Task), ("trace", Trace), ("manifest", RunManifest), ("scores", RunScores))
    for name, model in models:
        path = out / f"{name}.schema.json"
        path.write_text(json.dumps(model.model_json_schema(), indent=2) + "\n")
        console.print(f"wrote {path}")


FAMILY_ORDER = ["final_answer", "tool_calls", "loops", "budget", "grounding"]
SHORT = {"budget_exceeded": "over budget"}


def _render_scores(scores: RunScores) -> None:
    """One row per task; a cell counts the samples whose checks of that kind all passed."""
    by_task: dict[str, list[Any]] = {}
    for sample in scores.samples:
        by_task.setdefault(sample.task_id, []).append(sample)
    families = sorted(
        {r.scorer.split(".")[0] for s in scores.samples for r in s.results},
        key=lambda f: (FAMILY_ORDER.index(f) if f in FAMILY_ORDER else 99, f),
    )
    table = Table(title=f"run {scores.run_id}")
    table.add_column("task")
    table.add_column("status")
    for f in families:
        table.add_column(f, justify="right")

    failures, skipped = [], 0
    for task_id, samples in by_task.items():
        statuses = Counter(s.status for s in samples)
        row = [task_id, ", ".join(f"{n} {SHORT.get(st, st)}" for st, n in sorted(statuses.items()))]
        for f in families:
            passed = scored = 0
            for s in samples:
                mine = [r for r in s.results if r.scorer.split(".")[0] == f]
                done = [r for r in mine if r.passed is not None]
                skipped += len(mine) - len(done)
                if done:
                    scored += 1
                    passed += all(r.passed for r in done)
            row.append(_ratio(passed, scored))
        table.add_row(*row)
        for s in samples:
            for r in s.results:
                if r.passed is False:
                    at = "" if r.step_index is None else f" [dim](step {r.step_index})[/]"
                    failures.append(f"{task_id} #{s.sample_index}  {r.scorer}: {r.reason}{at}")
    console.print(table)
    if failures:
        console.print("\n[bold]Failures[/]")
        for line in failures[:30]:
            console.print(f"  {line}", highlight=False)
        if len(failures) > 30:
            console.print(f"  … and {len(failures) - 30} more in scores.json")
    if skipped:
        console.print(f"\n{skipped} judge checks have no verdict yet: `splitpoint judge RUN` asks")
    for w in scores.warnings:
        console.print(f"[yellow]warning:[/] {w}")


KIND_TEXT = {
    "same": "[green]same path[/]",
    "different_result": "same call, [red]different result[/]",
    "different_call": "[red]different call[/]",
    "skipped": "{b} [red]skipped[/] a call",
    "added": "{b} [red]added[/] a call",
    "different_answer": "same calls, [red]different answer[/]",
    "different_end": "[red]ended differently[/]",
}


def _render_diff(result: diffing.RunDiff, a: str, b: str, full: bool) -> None:
    table = Table()
    table.add_column("task")
    table.add_column("first difference")
    table.add_column("after", justify="right")
    table.add_column(f"checks: {a} → {b}")
    for p in result.pairs:
        after = "" if p.kind == "same" else _plural(len(p.shared), "shared call")
        checks = f"{_checks(p.failed_a, brief=True)} → {_checks(p.failed_b, brief=True)}"
        table.add_row(p.task_id, KIND_TEXT[p.kind].format(b=b), after, checks)
    console.print(table)

    width = max(len(a), len(b), len("changed"))
    limit = None if full else 110

    def line(tag: str, text: str) -> None:
        console.print(f"  {tag:<{width}}  {text}", highlight=False)

    for p in result.pairs:
        if p.kind == "same":
            continue
        sides = ((a, p.a_part), (b, p.b_part))
        where = " · ".join(f"{label} step {part[0].step_index}" for label, part in sides if part)
        console.print(f"\n[bold]{p.task_id}[/]  {KIND_TEXT[p.kind].format(b=b)}  [dim]({where})[/]")
        if p.shared:
            more = f"{_plural(len(p.shared) - 2, 'call')} → " if len(p.shared) > 2 else ""
            line("shared", f"[dim]{more}{' → '.join(_cut(u.key, 50) for u in p.shared[-2:])}[/]")
        ua = p.a_part[0] if p.a_part else None
        ub = p.b_part[0] if p.b_part else None
        if p.kind in ("different_result", "different_answer"):
            assert ua is not None and ub is not None
            if p.kind == "different_result":
                line("call", _cut(ua.key, limit))
            same_shape = ua.is_error == ub.is_error and isinstance(ua.value, dict | list)
            found = diffing.changes(ua.value, ub.value) if same_shape else []
            for change in found[:5]:
                line("changed", change)
            if len(found) > 5:
                line("", f"[dim]… and {len(found) - 5} more[/]")
            if not found:
                for label, u in ((a, ua), (b, ub)):
                    tag = "error " if u.is_error else ""
                    line(label, f"→ {tag}{_cut(diffing.dumps(u.value), limit)}")
        else:
            for label, part in sides:
                shown = " → ".join(_cut(u.key, limit) for u in part[:3]) or "[dim](nothing)[/]"
                line(label, shown + (f" [dim]+{len(part) - 3} more[/]" if len(part) > 3 else ""))
            if ua and ub and ua.tool == ub.tool:
                for change in diffing.changes(ua.args, ub.args)[:5]:
                    line("args", change)
        line("checks", f"{a} {_checks(p.failed_a)}   {b} {_checks(p.failed_b)}")

    for m in result.missing:
        console.print(f"[yellow]not compared:[/] {m}")
    for w in result.warnings:
        console.print(f"[yellow]warning:[/] {w}")
    split = sum(p.kind != "same" for p in result.pairs)
    same = len(result.pairs) - split
    console.print(f"\n{len(result.pairs)} tasks compared: {same} same path, {split} differ")


def _render_splits(result: splits.RunSplits, a: str, b: str, threshold: float, full: bool) -> None:
    table = Table()
    table.add_column("task")
    table.add_column("result")
    table.add_column("pass")
    table.add_column("gap", justify="right")
    table.add_column("noise", justify="right")
    for t in result.tasks:
        (pa, sa), (pb, sb) = t.passed("a"), t.passed("b")
        pass_rates = f"{_ratio(pa, sa)} → {_ratio(pb, sb)}"
        table.add_row(t.task_id, _headline(t), pass_rates, f"{t.biggest:.2f}", f"{t.noise:.2f}")
    console.print(table)

    for t in result.tasks:
        if t.verdict in ("split", "different_answer"):
            _render_split_detail(t, a, b, full)

    for m in result.missing:
        console.print(f"[yellow]not compared:[/] {m}")
    for w in result.warnings:
        console.print(f"[yellow]warning:[/] {w}")
    console.print(
        "\n[dim]noise: the gap that shuffling the samples between the two runs reaches in 5% of "
        f"tries. A difference counts when it beats the noise and is at least {threshold:g}.[/]"
    )
    verdicts = Counter(t.verdict for t in result.tasks)
    changed = sum(bool(t.answers) for t in result.tasks if t.verdict == "split")
    console.print(
        f"{_plural(len(result.tasks), 'task')} compared: {verdicts['split']} split "
        f"({changed} with answers changed), {verdicts['different_answer']} same steps with "
        f"different answers, {verdicts['within_noise']} within noise, "
        f"{verdicts['same']} no change"
    )


def _render_gate(g: gating.Gate, dir_a: Path, dir_b: Path, a: str, b: str, full: bool) -> None:
    shown = sorted((t for t in g.tasks if full or t.change), key=lambda t: t.change)
    if shown:
        table = Table()
        marked = any(t.verdict != "same" for t in shown)
        for name in ("task", "class", "pass", "change", "")[: 5 if marked else 4]:
            table.add_column(name, justify="right" if name == "change" else "left")
        marks = {"worse": "[red]worse[/]", "better": "[green]better[/]", "same": ""}
        for t in shown:
            table.add_row(
                t.task_id,
                f"{t.klass('a')} → {t.klass('b')}",
                f"{_ratio(t.passed_a, t.scored_a)} → {_ratio(t.passed_b, t.scored_b)}",
                f"{t.change:+.0f}",
                *([marks[t.verdict]] if marked else []),
            )
        console.print(table)
    if same := len(g.tasks) - len(shown):
        console.print(f"[dim]{_plural(same, 'task')} with an unchanged pass rate not shown[/]")
    if g.tasks:
        console.print(
            f"\npass rate  {g.rate_a:.0f}% → {g.rate_b:.0f}% over {_plural(len(g.tasks), 'task')}: "
            f"change {g.change:+.1f} points, noise {g.noise:.1f}"
        )
        if g.task_noise >= 100:
            console.print("one task   too few samples for one task to beat the noise")
        else:
            console.print(
                f"one task   a change counts when it is more than {g.task_noise:.0f} points"
            )
    if g.errored:
        console.print(
            f"[yellow]{_plural(g.errored, 'candidate sample')} stopped with an error; "
            "each counts as a fail[/]"
        )
    for w in g.warnings:
        console.print(f"[yellow]warning:[/] {w}")

    if g.worse and not g.errors:
        found = splits.split_runs(dir_a, dir_b, [t.task_id for t in g.worse])
        for t in found.tasks:
            if t.verdict in ("split", "different_answer"):
                _render_split_detail(t, a, b, full)
            else:
                console.print(
                    f"\n[bold]{t.task_id}[/]  no single step stands out at these samples; "
                    "run `splitpoint diff` on runs with k=6 or more"
                )
    if g.tasks:
        console.print(
            "\n[dim]noise: how far luck moves a number. The gate deals each task's samples "
            "between the two runs at random, 10,000 times; a change counts when luck goes that "
            f"far in under {100 * gating.ALPHA:g}% of tries.[/]"
        )

    if g.errors:
        console.print("[red bold]CAN'T COMPARE[/] (exit 2)")
        for e in g.errors:
            console.print(f"  {e}")
        return
    why = []
    if g.worse:
        names = ", ".join(t.task_id for t in g.worse)
        why.append(f"{names} got worse")
    if g.dropped:
        why.append(
            f"the pass rate fell {-g.change:.1f} points, more than {g.max_drop:g} and the noise"
        )
    if why:
        console.print(f"[red bold]FAIL[/] (exit 1): {'; '.join(why)}")
    elif -g.change > g.max_drop:
        console.print(
            f"[green bold]PASS[/] (exit 0), but the pass rate fell {-g.change:.1f} points, within "
            "the noise: more samples or tasks would tell"
        )
    else:
        console.print("[green bold]PASS[/] (exit 0): no change beyond the noise")


def _render_split_detail(t: splits.TaskSplit, a: str, b: str, full: bool) -> None:
    """Where one task's samples differ: the steps, the failed checks and the answers."""
    width = max(len(a), len(b))
    limit = None if full else max(40, console.width - 14)

    def line(tag: str, text: str) -> None:
        console.print(f"  {tag:<8} {text}", highlight=False)

    console.print(f"\n[bold]{t.task_id}[/]  {_headline(t)}")
    shown = t.steps if full else t.steps[:4]
    for r in shown:
        again = f" [dim]({_ordinal(r.feature.nth)} time)[/]" if r.feature.nth > 1 else ""
        counts = f"{a} {r.count_a}/{t.k_a}  {b} {r.count_b}/{t.k_b}"
        room = None if limit is None else max(20, limit - len(counts) - 2)
        if r.feature.kind == "tool":
            line(f"step {r.step}", f"{counts}  {r.feature.key}(any args){again}")
            continue
        line(f"step {r.step}", f"{counts}  {_cut(r.feature.key, room)}{again}")
        line("", f"[dim]→ {_cut(r.feature.result, limit)}[/]")
        for o in r.others:
            line("", f"{a} {o.count_a}/{t.k_a}  {b} {o.count_b}/{t.k_b}  same call")
            line("", f"[dim]→ {_cut(o.feature.result, limit)}[/]")
    if len(t.steps) > len(shown):
        line("", f"[dim]+{len(t.steps) - len(shown)} more steps differ after these[/]")
    for r in t.answers:
        if r.feature.kind == "check":
            counts = f"{a} {r.count_a}/{t.k_a}  {b} {r.count_b}/{t.k_b}"
            line("failed", f"{counts}  {r.feature.key}")
    for tag, label, outcomes in (("answers", a, t.outcomes_a), ("", b, t.outcomes_b)):
        line(tag, f"{label:<{width}}  {_outcomes(outcomes)}")


def _headline(t: splits.TaskSplit) -> str:
    if t.verdict == "split":
        answers = "[red]answers changed[/]" if t.answers else "answers same"
        return f"[bold]split at step {t.steps[0].step}[/], {answers}"
    if t.verdict == "different_answer":
        return "[bold]same steps, [red]answers changed[/][/]"
    if t.verdict == "within_noise":
        return f"[yellow]pass rate within noise[/], try k≈{t.need_k}"
    return "no change"


def _outcomes(outcomes: Counter[splits.Outcome], top: int = 3) -> str:
    marks = {True: "[green]✓[/]", False: "[red]✗[/]", None: "[dim]?[/]"}
    common = outcomes.most_common()
    text = ", ".join(
        f"{_cut(ans, 40)} ×{n} {marks[ok]}" + (f" [dim]{why}[/]" if why else "")
        for (ans, ok, why), n in common[:top]
    )
    rest = sum(n for _, n in common[top:])
    return text + (f" [dim]+{rest} other[/]" if rest else "")


def _plan_usage(traces: list[Trace]) -> str:
    """The lowest and highest share of each usage-limit window that samples saw, e.g. `5–7%`."""
    seen: dict[str, list[float]] = {}
    for t in traces:
        for window, used in t.plan_usage.items():
            seen.setdefault(window, []).append(used)
    return ", ".join(
        f"{w} " + (f"{max(v):.0%}" if min(v) == max(v) else f"{min(v) * 100:.0f}–{max(v):.0%}")
        for w, v in sorted(seen.items())
    )


def _ordinal(n: int) -> str:
    suffix = "th" if n % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _checks(failed: list[str] | None, brief: bool = False) -> str:
    if failed is None:
        return "[dim]?[/]"
    if not failed:
        return "[green]pass[/]"
    if brief:  # check kinds only: final_answer, not final_answer.total and final_answer.item
        failed = list(dict.fromkeys(f.split(".")[0] for f in failed))
    return "[red]fail[/] " + ", ".join(failed[:3]) + (" …" if len(failed) > 3 else "")


def _cut(text: str, limit: int | None) -> str:
    return text if limit is None or len(text) <= limit else text[: limit - 1] + "…"


def _ratio(passed: int, scored: int) -> str:
    if scored == 0:
        return "[dim]–[/]"
    color = "green" if passed == scored else "red" if passed == 0 else "yellow"
    return f"[{color}]{passed}/{scored}[/]"


def _load_config(path: Path | None, overrides: list[str]) -> dict[str, Any]:
    cfg: dict[str, Any] = {}
    if path is not None:
        cfg = yaml.safe_load(path.read_text()) or {}
        if not isinstance(cfg, dict):
            raise ValueError(f"{path} must hold a mapping")
    for item in overrides:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise ValueError(f"--set needs key=value, got '{item}'")
        cfg[key] = yaml.safe_load(value)
    return cfg


def _print_sample(trace: Trace) -> None:
    colour = {"ok": "green", "error": "red", "budget_exceeded": "yellow"}[trace.status]
    cost = "n/a" if trace.usage.cost_usd is None else f"≈${trace.usage.cost_usd:.4f}"
    flag = "  [magenta]mixed model[/]" if trace.mixed_model else ""
    console.print(
        f"[{colour}]{trace.status:>15}[/]  {trace.task_id} #{trace.sample_index}  "
        f"{trace.usage.tool_calls} tools, {trace.usage.llm_calls} calls, {cost}{flag}"
    )


def _short(value: Any, full: bool, limit: int = 160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.split())
    return text if full or len(text) <= limit else text[: limit - 1] + "…"


def _render_trace(manifest: RunManifest, trace: Trace, full: bool) -> None:
    u = trace.usage
    cost = "n/a" if u.cost_usd is None else f"≈${u.cost_usd:.4f}"
    console.print(
        f"[bold]{trace.task_id}[/] #{trace.sample_index}  run {trace.run_id} ({manifest.label})\n"
        f"status [bold]{trace.status}[/]  model {manifest.model or '-'}  effort "
        f"{manifest.effort or '-'}  {u.llm_calls} calls  {u.tool_calls} tools  "
        f"in {u.input_tokens}+{u.cache_read_tokens}c  out {u.output_tokens}  {cost}"
        + ("  [magenta]mixed model[/]" if trace.mixed_model else "")
    )
    table = Table(show_header=True, header_style="bold", expand=True)
    table.add_column("#", justify="right", width=3)
    table.add_column("turn", justify="right", width=4)
    table.add_column("step", ratio=1)
    for step in trace.steps:
        if isinstance(step, LLMCallStep):
            body = f"[cyan]llm[/] {step.model} → {step.stop_reason}  out {step.output_tokens}"
            if step.thinking_summary:
                body += f"\n  [dim]thinking: {_short(step.thinking_summary, full)}[/]"
            if step.text:
                body += f"\n  {_short(step.text, full)}"
        elif isinstance(step, ToolCallStep):
            colour = "red" if step.is_error else "green"
            body = (
                f"[{colour}]{step.name}[/]({_short(step.args, full)})\n"
                f"  → {_short(step.result, full)}"
            )
        elif isinstance(step, FinalAnswerStep):
            body = f"[bold]answer[/] {_short(step.text, full)}"
        table.add_row(str(step.index), str(step.turn), body)
    console.print(table)
    if trace.error:
        console.print(f"[red]{trace.error}[/]")
