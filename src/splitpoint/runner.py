"""Runs an agent over a task set, k samples per task, and saves one trace per sample."""

from __future__ import annotations

import hashlib
import importlib
import subprocess
import sys
import threading
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

import splitpoint
from splitpoint.agent import Agent, AgentFactory
from splitpoint.errors import HarnessAbort
from splitpoint.recorder import BudgetExceeded, Recorder
from splitpoint.schema import SLUG, RunManifest, Task, Trace
from splitpoint.stepkeys import STEP_KEYS_FILES
from splitpoint.storage import DEFAULT_RUNS_DIR, read_manifest, trace_path, write_model

# Files that sit next to task files but are not tasks (docs/reference.md §2).
NOT_TASKS = set(STEP_KEYS_FILES)


class TaskFileError(Exception):
    pass


class RunAborted(Exception):
    def __init__(self, run_dir: Path, reason: str):
        super().__init__(reason)
        self.run_dir = run_dir


@dataclass(frozen=True)
class LoadedTask:
    task: Task
    path: Path
    sha256: str


@dataclass(frozen=True)
class RunResult:
    run_dir: Path
    manifest: RunManifest
    statuses: Counter[str]


def load_tasks(path: Path) -> list[LoadedTask]:
    """Load one task file, or every *.yaml / *.yml under a folder, sorted by path."""
    if path.is_file():
        files = [path]
    else:
        files = sorted(
            f for f in path.rglob("*") if f.suffix in (".yaml", ".yml") and f.name not in NOT_TASKS
        )
    if not files:
        raise TaskFileError(f"no task files in {path}")

    loaded: list[LoadedTask] = []
    errors: list[str] = []
    for f in files:
        raw = f.read_bytes()
        try:
            task = Task.model_validate(yaml.safe_load(raw))
        except (yaml.YAMLError, ValidationError) as exc:
            errors.append(f"{f}: {exc}")
            continue
        loaded.append(LoadedTask(task, f, hashlib.sha256(raw).hexdigest()))
    if errors:
        raise TaskFileError("\n".join(errors))

    seen: dict[str, Path] = {}
    for lt in loaded:
        if lt.task.id in seen:
            raise TaskFileError(
                f"task id '{lt.task.id}' is in both {seen[lt.task.id]} and {lt.path}"
            )
        seen[lt.task.id] = lt.path
    return loaded


def load_agent_factory(ref: str) -> AgentFactory:
    """Import a "module:function" reference, looking in the current folder first."""
    module_name, sep, attr = ref.partition(":")
    if not sep or not module_name or not attr:
        raise ValueError(f"agent must look like 'package.module:function', got '{ref}'")
    cwd = str(Path.cwd())
    if cwd not in sys.path:
        sys.path.insert(0, cwd)
    factory = getattr(importlib.import_module(module_name), attr)
    if not callable(factory):
        raise TypeError(f"{ref} is not callable")
    return factory


def run_sample(
    agent: Agent,
    task: Task,
    *,
    run_id: str,
    sample_index: int,
    label: str,
    expected_model: str | None,
) -> Trace:
    rec = Recorder(
        run_id=run_id,
        task_id=task.id,
        sample_index=sample_index,
        budget=task.budget,
        expected_model=expected_model,
    )
    started_at = datetime.now(UTC)
    status, error, answer = "ok", None, None
    try:
        answer = agent.run(task, rec)
        if not isinstance(answer, str):
            raise TypeError(f"Agent.run must return str, got {type(answer).__name__}")
        rec.final_answer(answer)
    except BudgetExceeded as exc:
        status, error = "budget_exceeded", str(exc)
    except HarnessAbort:
        raise
    except Exception:
        status, error = "error", traceback.format_exc()
    return Trace(
        run_id=run_id,
        task_id=task.id,
        sample_index=sample_index,
        agent_label=label,
        status=status,
        error=error,
        mixed_model=rec.mixed_model,
        steps=rec.steps,
        final_answer=answer if status == "ok" else None,
        usage=rec.usage,
        plan_usage=rec.plan_usage,
        started_at=started_at,
        ended_at=datetime.now(UTC),
    )


def run(
    *,
    agent_ref: str,
    tasks_path: Path,
    k: int,
    label: str,
    config: dict[str, Any] | None = None,
    runs_dir: Path = DEFAULT_RUNS_DIR,
    concurrency: int = 1,
    on_sample_done: Any = None,
    task_ids: list[str] | None = None,
) -> RunResult:
    if k < 1 or concurrency < 1:
        raise ValueError("k and concurrency must be at least 1")
    if not SLUG.match(label):
        raise ValueError("label may use letters, digits, '_', '.', '-' only")
    config = dict(config or {})
    tasks = load_tasks(tasks_path)
    if task_ids:
        unknown = sorted(set(task_ids) - {lt.task.id for lt in tasks})
        if unknown:
            raise ValueError(f"no such task in {tasks_path}: {', '.join(unknown)}")
        tasks = [lt for lt in tasks if lt.task.id in task_ids]
    factory = load_agent_factory(agent_ref)
    agent = factory(config)

    started_at = datetime.now(UTC)
    run_id, run_dir = _new_run_dir(runs_dir, started_at, label)
    manifest = RunManifest(
        run_id=run_id,
        label=label,
        agent=agent_ref,
        config=config,
        model=config.get("model"),
        effort=config.get("effort"),
        metadata=_metadata(agent),
        k=k,
        concurrency=concurrency,
        tasks={lt.task.id: lt.sha256 for lt in tasks},
        tasks_path=str(tasks_path.resolve()),
        splitpoint_version=splitpoint.__version__,
        git_sha=_git_sha(),
        started_at=started_at,
    )
    # Written now and again at the end, so an interrupted run is still visible.
    write_model(run_dir / "manifest.json", manifest)
    jobs = [(lt.task, n) for lt in tasks for n in range(k)]
    return _run_jobs(run_dir, manifest, agent, jobs, on_sample_done)


def resume(run_dir: Path, on_sample_done: Any = None) -> RunResult:
    """Run the samples a stopped run never saved, if nothing it depends on has changed."""
    manifest = read_manifest(run_dir)
    if manifest.tasks_path is None:
        raise ValueError("this run did not record where its tasks are")
    tasks = {lt.task.id: lt for lt in load_tasks(Path(manifest.tasks_path))}
    changed = [i for i, sha in manifest.tasks.items() if i not in tasks or tasks[i].sha256 != sha]
    if changed:
        raise ValueError(f"task files changed or gone since the run: {', '.join(changed)}")
    # A sample that failed is finished too: running it again would be a second try.
    jobs = [
        (tasks[i].task, n)
        for i in manifest.tasks
        for n in range(manifest.k)
        if not trace_path(run_dir, i, n).exists()
    ]
    if not jobs:
        raise ValueError("nothing is missing from this run")
    agent = load_agent_factory(manifest.agent)(manifest.config)
    now = {
        "git_sha": _git_sha(),
        "splitpoint_version": splitpoint.__version__,
        "metadata": _metadata(agent),
    }
    for name, value in now.items():
        if value != getattr(manifest, name):
            raise ValueError(f"{name} was {getattr(manifest, name)}, and is now {value}")
    return _run_jobs(run_dir, manifest, agent, jobs, on_sample_done)


def _metadata(agent: Agent) -> dict[str, Any]:
    metadata_fn = getattr(agent, "metadata", None)
    return metadata_fn() if callable(metadata_fn) else {}


def _run_jobs(
    run_dir: Path,
    manifest: RunManifest,
    agent: Agent,
    jobs: list[tuple[Task, int]],
    on_sample_done: Any,
) -> RunResult:
    statuses: Counter[str] = Counter()

    # Set by the worker that hit a HarnessAbort, before it can take another job.
    stop = threading.Event()

    def do(job: tuple[Task, int]) -> Trace | None:
        if stop.is_set():
            return None
        task, n = job
        try:
            trace = run_sample(
                agent,
                task,
                run_id=manifest.run_id,
                sample_index=n,
                label=manifest.label,
                expected_model=manifest.model,
            )
        except HarnessAbort:
            stop.set()
            raise
        write_model(trace_path(run_dir, task.id, n), trace)
        return trace

    pool = ThreadPoolExecutor(max_workers=manifest.concurrency)
    try:
        for trace in pool.map(do, jobs):
            if trace is None:
                continue
            statuses[trace.status] += 1
            if on_sample_done:
                on_sample_done(trace)
    except HarnessAbort as exc:
        # Samples not started yet are skipped; samples already running finish and are saved.
        pool.shutdown(wait=True, cancel_futures=True)
        manifest.aborted = str(exc)
        manifest.ended_at = datetime.now(UTC)
        write_model(run_dir / "manifest.json", manifest)
        raise RunAborted(run_dir, str(exc)) from exc
    finally:
        pool.shutdown(wait=True)

    manifest.aborted = None
    manifest.ended_at = datetime.now(UTC)
    write_model(run_dir / "manifest.json", manifest)
    return RunResult(run_dir, manifest, statuses)


def _new_run_dir(runs_dir: Path, now: datetime, label: str) -> tuple[str, Path]:
    base = f"{now:%Y%m%d-%H%M%S}-{label}"
    for n in range(1000):
        run_id = base if n == 0 else f"{base}-{n}"
        run_dir = runs_dir / run_id
        try:
            run_dir.mkdir(parents=True)
            return run_id, run_dir
        except FileExistsError:
            continue
    raise RuntimeError(f"could not create a run folder under {runs_dir}")


def _git_sha() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None
