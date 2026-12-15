"""The analyst agent: Northwind fund and game-theory tasks with traps (see README.md).

Backends: `claude_code` (the default) runs the tasks on headless Claude Code with the user's
login; `simulated` runs examples/analyst/simulated.py, which makes no model calls. Config keys:
backend, model, effort, variant, and for `simulated` also seed and force (careful|careless).
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from examples.analyst import variants, world
from examples.analyst.simulated import SimulatedAnalyst
from examples.analyst.tools import ANSWER_TOOL, normalize_args
from splitpoint import Recorder, Task
from splitpoint.adapters.claude_code import ClaudeCode, McpServer, default_claude_bin

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL = "claude-sonnet-5-5"


class AnalystClaudeCode:
    def __init__(self, cc: ClaudeCode, variant: str):
        self.cc = cc
        self.variant = variant

    def metadata(self) -> dict[str, Any]:
        return {
            **_hashes(self.variant),
            "backend": "claude_code",
            "claude_code_version": self.cc.version(),
        }

    def run(self, task: Task, rec: Recorder) -> str:
        seconds = task.budget.max_seconds
        calls = task.budget.max_llm_calls
        raw = self.cc.run(
            task.input,
            rec,
            max_turns=max(50, 2 * calls) if calls else 50,
            timeout_s=seconds + 30 if seconds else 600,
        )
        return answer_text(raw)


def answer_text(raw: str) -> str:
    """The submitted answer alone. The model may explain in text; the checks read only this."""
    return str(json.loads(raw)["answer"]).strip()


def _hashes(variant: str) -> dict[str, str]:
    prompt = variants.system_prompt(variant) + json.dumps(variants.tools(variant), sort_keys=True)
    data = json.dumps(
        [world.FUNDS, world.YEAR_RETURNS, world.ANALYSTS, world.FRAUD_CASES, world.ACCOUNTS,
         world.GAMES, world.GAME_TREES],
        sort_keys=True,
        default=str,
    )  # fmt: skip
    return {
        "variant": variant,
        "prompt_hash": hashlib.sha256(prompt.encode()).hexdigest()[:12],
        "data_hash": hashlib.sha256(data.encode()).hexdigest()[:12],
    }


def make_agent(config: dict[str, Any]) -> AnalystClaudeCode | SimulatedAnalyst:
    backend = config.get("backend", "claude_code")
    variant = variants.check(config.get("variant", "v1"))
    if backend == "simulated":
        return SimulatedAnalyst(variant, seed=int(config.get("seed", 0)), force=config.get("force"))
    if backend != "claude_code":
        raise ValueError(f"backend must be claude_code or simulated, got {backend!r}")
    server = McpServer(
        name="analyst",
        command=[sys.executable, "-m", "examples.analyst.mcp_server"],
        tools=[t["name"] for t in variants.tools(variant)],
        env={"PYTHONPATH": str(ROOT), "ANALYST_VARIANT": variant},
    )
    cc = ClaudeCode(
        model=config.get("model", DEFAULT_MODEL),
        effort=config.get("effort", "medium"),
        system_prompt=variants.system_prompt(variant),
        server=server,
        normalize_args=normalize_args,
        answer_tool=ANSWER_TOOL,
        claude_bin=[config.get("claude_bin") or default_claude_bin()],
    )
    return AnalystClaudeCode(cc, variant)
