"""Where runs live on disk: .splitpoint/runs/<run_id>/{manifest.json, traces/<task_id>/<n>.json}."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel

from splitpoint.schema import RunManifest, Trace

DEFAULT_RUNS_DIR = Path(".splitpoint/runs")


def write_model(path: Path, model: BaseModel) -> None:
    # Write then rename, so a crash never leaves half a JSON file behind.
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(model.model_dump_json(indent=2) + "\n")
    os.replace(tmp, path)


def trace_path(run_dir: Path, task_id: str, sample_index: int) -> Path:
    return run_dir / "traces" / task_id / f"{sample_index}.json"


def resolve_run(run: str, runs_dir: Path = DEFAULT_RUNS_DIR) -> Path:
    """Accept a run id or a path to a run folder."""
    candidate = Path(run)
    if (candidate / "manifest.json").exists():
        return candidate
    candidate = runs_dir / run
    if (candidate / "manifest.json").exists():
        return candidate
    raise FileNotFoundError(f"no run '{run}' (looked in {runs_dir})")


def read_manifest(run_dir: Path) -> RunManifest:
    return RunManifest.model_validate_json((run_dir / "manifest.json").read_text())


def read_trace(run_dir: Path, task_id: str, sample_index: int) -> Trace:
    return Trace.model_validate_json(trace_path(run_dir, task_id, sample_index).read_text())


def read_traces(run_dir: Path) -> list[Trace]:
    files = sorted(
        (run_dir / "traces").glob("*/*.json"), key=lambda f: (f.parent.name, int(f.stem))
    )
    return [Trace.model_validate_json(f.read_text()) for f in files]
