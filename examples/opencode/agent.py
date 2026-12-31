"""Runs opencode on the bug projects of examples/codex, with a free model and no login.

Exists to try splitpoint on an agent that can use any model. Config keys: opencode_bin, model,
patches (the folder that keeps each sample's patch).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from examples.codex.projects import data_hash, run_cli, try_bug
from examples.sandbox import Sandbox, find_program
from splitpoint import Recorder, Task
from splitpoint.errors import UsageLimitReached

DEFAULT_MODEL = "opencode/deepseek-v4.1-flash-free"
SETTINGS = {
    "share": "disabled",
    "permission": {"webfetch": "deny", "websearch": "deny", "question": "deny"},
}
_LIMITS = ("provider.free-limit", "provider.rate-limit", "provider.quota")


class OpencodeAgent:
    def __init__(self, opencode_bin: list[str], model: str, patches: Path):
        self.model = model
        self.patches = patches
        env = {
            "OPENCODE_DISABLE_AUTOUPDATE": "1",
            "OPENCODE_CONFIG_CONTENT": json.dumps(SETTINGS),
        }
        self.sandbox = Sandbox(opencode_bin, env)

    def metadata(self) -> dict[str, Any]:
        return {
            "backend": "opencode",
            "opencode_version": self.sandbox.version,
            "data_hash": data_hash(),
        }

    def run(self, task: Task, rec: Recorder) -> str:
        return try_bug(task, rec, self.patches, lambda work: self._opencode(task, rec, work))

    def _opencode(self, task: Task, rec: Recorder, work: Path) -> None:
        argv, env = self.sandbox.command(
            work.parent,
            "run",
            "--standalone",  # the shared background server would have the user's settings
            "--format",
            "json",
            "--auto",
            "--model",
            self.model,
            task.input,
        )
        parser = EventParser(rec, self.model, work)
        err_tail = run_cli(argv, env, work, task.budget.max_seconds or 900, parser.feed)
        if not parser.done:
            raise RuntimeError(f"opencode ended without finishing its turn. stderr: {err_tail}")


class EventParser:
    """Turns `opencode run --format json` events into Recorder calls.

    The tokens of a model call come after the tools it asked for, so its tools wait for them.
    """

    def __init__(self, rec: Recorder, model: str, work: Path):
        self.rec = rec
        self.model = model  # as asked for: the events don't say which model answered
        self.work = str(work)
        self.texts: list[str] = []
        self.tools: list[dict[str, Any]] = []
        self.done = False

    def feed(self, e: dict[str, Any]) -> None:
        kind = e["type"]
        if kind == "text":
            self.texts.append(e["part"]["text"])
        elif kind == "tool_use":
            self.tools.append(e["part"])
        elif kind == "step_finish":
            self._step(e["part"])
        elif kind == "error":
            error = e["error"]
            text = f"{error['type']}: {error['message']}"
            raise (UsageLimitReached if error["type"] in _LIMITS else RuntimeError)(text)

    def _step(self, part: dict[str, Any]) -> None:
        tokens = part["tokens"]
        self.rec.llm_call(
            self.model,
            tokens["input"],
            tokens["output"] + tokens["reasoning"],
            cache_read_tokens=tokens["cache"]["read"],
            cache_write_tokens=tokens["cache"]["write"],
            stop_reason=part["reason"],
            text="\n".join(self.texts) or None,
        )
        for tool in self.tools:
            self._tool(tool["tool"], tool["state"])
        self.texts, self.tools = [], []
        self.done = part["reason"] != "tool-calls"

    def _tool(self, name: str, state: dict[str, Any]) -> None:
        args = state["input"]
        failed = state["status"] == "error"
        result: Any = self._local(state["error"] if failed else state["output"])
        if name == "shell" and not failed:
            exit_code = state["metadata"]["metadata"].get("exit")
            result = {"exit_code": exit_code, "output": result}
            failed = exit_code != 0
        # A command's description is worded anew each time, so it would hide that two are the same.
        same = {k: self._local(v) for k, v in args.items() if (name, k) != ("shell", "description")}
        self.rec.tool_call(name, same, result, is_error=failed, raw_args=args)

    def _local(self, value: Any) -> Any:
        return value.replace(self.work, ".") if isinstance(value, str) else value


def make_agent(config: dict[str, Any]) -> OpencodeAgent:
    return OpencodeAgent(
        opencode_bin=find_program(config.get("opencode_bin", "opencode"), "opencode_bin"),
        model=config.get("model", DEFAULT_MODEL),
        patches=Path(config.get("patches", ".splitpoint/patches")),
    )
