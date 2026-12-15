"""Step keys: what makes two tool calls "the same step" (docs/reference.md §2 and §3)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from splitpoint.schema import ToolCallStep

STEP_KEYS_FILES = ("step_keys.yaml", "step_keys.yml")
FLOAT_DIGITS = 6

# tool name -> the args that form its key. A tool with no entry is keyed by all its args.
StepKeys = dict[str, list[str]]


def load_step_keys(tasks_path: Path) -> StepKeys:
    folder = tasks_path if tasks_path.is_dir() else tasks_path.parent
    for name in STEP_KEYS_FILES:
        path = folder / name
        if path.exists():
            data = yaml.safe_load(path.read_text()) or {}
            ok = isinstance(data, dict) and all(
                isinstance(k, str) and isinstance(v, list) and all(isinstance(a, str) for a in v)
                for k, v in data.items()
            )
            if not ok:
                raise ValueError(f"{path}: expected 'tool: [arg, ...]' lines")
            return data
    return {}


def step_key(call: ToolCallStep, keys: StepKeys | None = None) -> str:
    return f"{call.name}({dumps(key_args(call, keys))})"


def key_args(call: ToolCallStep, keys: StepKeys | None = None) -> dict[str, Any]:
    names = (keys or {}).get(call.name)
    args = call.args if names is None else {k: call.args.get(k) for k in names}
    return canonical(args, lower=True)


def canonical(value: Any, *, lower: bool = False) -> Any:
    """Drops differences that don't matter: spaces around strings, float noise, 289.0 vs 289."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, float):
        rounded = round(value, FLOAT_DIGITS)
        return int(rounded) if rounded.is_integer() else rounded
    if isinstance(value, str):
        text = value.strip()
        return text.lower() if lower else text
    if isinstance(value, dict):
        return {str(k): canonical(v, lower=lower) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [canonical(v, lower=lower) for v in value]
    return value


def dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
