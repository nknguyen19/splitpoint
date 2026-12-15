"""The Recorder: what an agent calls to report its steps while splitpoint runs it.

It exists so that any agent, on any provider, produces the same trace format, and so that a
runaway agent is stopped by its budget with the steps so far still recorded.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from splitpoint.pricing import cost_usd
from splitpoint.schema import (
    Budget,
    FinalAnswerStep,
    LLMCallStep,
    Step,
    ToolCallStep,
    Usage,
)


class BudgetExceeded(Exception):
    """Raised by the Recorder when a sample goes over a budget limit. Agents must not catch it."""

    def __init__(self, limit: str, value: float, cap: float):
        self.limit, self.value, self.cap = limit, value, cap
        super().__init__(f"{limit}: {value:g} > {cap:g}")


class Recorder:
    """Collects the steps of one sample. One Recorder per sample; never shared between threads."""

    def __init__(
        self,
        *,
        run_id: str,
        task_id: str,
        sample_index: int,
        budget: Budget | None = None,
        expected_model: str | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._run_id = run_id
        self._task_id = task_id
        self._sample_index = sample_index
        self._budget = budget or Budget()
        self._expected_model = expected_model
        self._clock = clock
        self._start = clock()
        self._steps: list[Step] = []
        self._turn = 0
        self._usage = Usage()
        self._mixed_model = False
        self._plan_usage: dict[str, float] = {}

    @property
    def run_id(self) -> str:
        return self._run_id

    @property
    def task_id(self) -> str:
        return self._task_id

    @property
    def sample_index(self) -> int:
        return self._sample_index

    @property
    def steps(self) -> list[Step]:
        return list(self._steps)

    @property
    def usage(self) -> Usage:
        return self._usage.model_copy()

    @property
    def mixed_model(self) -> bool:
        return self._mixed_model

    @property
    def plan_usage(self) -> dict[str, float]:
        return dict(self._plan_usage)

    def llm_call(
        self,
        model: str,
        input_tokens: int,
        output_tokens: int,
        *,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
        cache_write_1h_tokens: int = 0,
        stop_reason: str | None = None,
        text: str | None = None,
        thinking_summary: str | None = None,
        effort: str | None = None,
    ) -> None:
        """Record one model call. `model` is the model that actually answered."""
        self._turn += 1
        step = LLMCallStep(
            index=len(self._steps),
            turn=self._turn,
            elapsed_ms=self._elapsed_ms(),
            model=model,
            effort=effort,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_write_tokens=cache_write_tokens,
            cache_write_1h_tokens=cache_write_1h_tokens,
            stop_reason=stop_reason,
            text=text,
            thinking_summary=thinking_summary,
        )
        self._steps.append(step)

        u = self._usage
        u.llm_calls += 1
        u.input_tokens += input_tokens
        u.output_tokens += output_tokens
        u.cache_read_tokens += cache_read_tokens
        u.cache_write_tokens += cache_write_tokens
        u.cache_write_1h_tokens += cache_write_1h_tokens
        call_cost = cost_usd(
            model,
            input_tokens,
            output_tokens,
            cache_read_tokens,
            cache_write_tokens,
            cache_write_1h_tokens,
        )
        # Once one call has an unknown price, the total is unknown too.
        u.cost_usd = None if call_cost is None or u.cost_usd is None else u.cost_usd + call_cost

        if self._expected_model is not None and model != self._expected_model:
            self._mixed_model = True

        b = self._budget
        self._check("max_llm_calls", u.llm_calls, b.max_llm_calls)
        self._check("max_output_tokens", u.output_tokens, b.max_output_tokens)
        self._check("max_context_tokens", step.context_tokens, b.max_context_tokens)
        if u.cost_usd is not None:
            self._check("max_cost_usd", u.cost_usd, b.max_cost_usd)
        self._check_time()

    def plan_usage_seen(self, window: str, utilization: float) -> None:
        """Record the share (0 to 1) of a plan usage-limit window, such as `five_hour`, now used."""
        self._plan_usage[window] = utilization

    def tool_call(
        self,
        name: str,
        args: dict[str, Any],
        result: Any,
        *,
        is_error: bool = False,
        raw_args: dict[str, Any] | None = None,
    ) -> None:
        """Record one tool call. `args` is the normalized form; it is what steps are compared by."""
        self._steps.append(
            ToolCallStep(
                index=len(self._steps),
                turn=self._turn,
                elapsed_ms=self._elapsed_ms(),
                name=name,
                args=args,
                raw_args=raw_args,
                result=result,
                is_error=is_error,
            )
        )
        self._usage.tool_calls += 1
        self._check("max_steps", self._usage.tool_calls, self._budget.max_steps)
        self._check_time()

    def final_answer(self, text: str) -> None:
        """Called by the runner with what Agent.run returned; agents don't call it."""
        self._steps.append(
            FinalAnswerStep(
                index=len(self._steps), turn=self._turn, elapsed_ms=self._elapsed_ms(), text=text
            )
        )

    def _elapsed_ms(self) -> int:
        return int((self._clock() - self._start) * 1000)

    def _check(self, limit: str, value: float, cap: float | None) -> None:
        # The step that crossed the limit is already recorded, so the trace shows it.
        if cap is not None and value > cap:
            raise BudgetExceeded(limit, value, cap)

    def _check_time(self) -> None:
        self._check("max_seconds", self._clock() - self._start, self._budget.max_seconds)
