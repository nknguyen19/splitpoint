from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol, runtime_checkable

from splitpoint.recorder import Recorder
from splitpoint.schema import Task


@runtime_checkable
class Agent(Protocol):
    """What splitpoint runs. `metadata()` is optional; see docs/reference.md §1."""

    def run(self, task: Task, rec: Recorder) -> str: ...


AgentFactory = Callable[[dict[str, Any]], Agent]
