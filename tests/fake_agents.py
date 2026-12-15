"""Agents with no model behind them, for testing the runner and CLI."""

from __future__ import annotations

from typing import Any

from splitpoint import Recorder, Task, UsageLimitReached


class EchoAgent:
    def run(self, task: Task, rec: Recorder) -> str:
        rec.llm_call("scripted", 0, 0)
        rec.tool_call("echo", {"text": task.input}, {"echo": task.input})
        return "42"

    def metadata(self) -> dict[str, Any]:
        return {"data_hash": "abc123"}


class ErrorAgent:
    def run(self, task: Task, rec: Recorder) -> str:
        rec.llm_call("scripted", 0, 0)
        raise ValueError("tool layer broke")


class LoopAgent:
    def run(self, task: Task, rec: Recorder) -> str:
        while True:
            rec.llm_call("scripted", 0, 0)
            rec.tool_call("search", {"q": "same"}, {"hits": []})


class BadReturnAgent:
    def run(self, task: Task, rec: Recorder) -> str:
        return {"not": "a string"}  # type: ignore[return-value]


class LimitAgent:
    """Hits the usage limit on its second sample."""

    def run(self, task: Task, rec: Recorder) -> str:
        if rec.sample_index >= 1:
            raise UsageLimitReached("weekly limit reached")
        rec.llm_call("scripted", 0, 0)
        return "42"


AGENTS = {
    "echo": EchoAgent,
    "error": ErrorAgent,
    "loop": LoopAgent,
    "bad": BadReturnAgent,
    "limit": LimitAgent,
}


def make_agent(config: dict[str, Any]) -> Any:
    return AGENTS[config.get("kind", "echo")]()
