"""A rule-based fake model for the toy tasks, so the planted bugs can be tested with no model calls.

It follows a written plan per task and reacts the way a careful but naive model would:
- it follows the calculator's schema, so it sends whatever arg name the schema names;
- without the "use the calculator" rule in the prompt, it does arithmetic itself;
- on "try again" it retries the same call, with no limit;
- on any other tool error it retries once, then does the arithmetic itself;
- when the catalog lacks the data, it answers UNKNOWN.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from splitpoint.examples.toy_agent.tools import run_tool
from splitpoint.runner import load_tasks
from splitpoint.testing import text_reply, tool_reply

TASKS = Path(__file__).parent / "tasks"


@dataclass(frozen=True)
class Lookup:
    item: str
    field: str


@dataclass(frozen=True)
class Calc:
    template: str  # "{0}" refers to the plan's first value, and so on

    def expression(self, values: list[Any]) -> str:
        return self.template.format(*values)


Turn = list[Lookup | Calc]


@dataclass(frozen=True)
class Plan:
    turns: list[Turn]
    answer: Callable[[list[Any]], str]


ITEMS = ("aurora lamp", "basalt mug", "cedar desk", "drift chair")


def last(values: list[Any]) -> str:
    return f"{values[-1]:g}"


PLANS: dict[str, Plan] = {
    "price-lookup": Plan([[Lookup("aurora lamp", "price")]], last),
    "stock-value": Plan(
        [[Lookup("basalt mug", "price"), Lookup("basalt mug", "stock")], [Calc("{0}*{1}")]], last
    ),
    "order-total": Plan(
        [[Lookup("cedar desk", "price"), Lookup("drift chair", "price")], [Calc("3*{0}+2*{1}")]],
        last,
    ),
    "price-per-kg": Plan(
        [
            [
                Lookup("cedar desk", "price"),
                Lookup("cedar desk", "weight_kg"),
                Lookup("drift chair", "price"),
                Lookup("drift chair", "weight_kg"),
            ],
            [Calc("{0}/{1}"), Calc("{2}/{3}")],
        ],
        lambda v: "drift chair" if v[5] > v[4] else "cedar desk",
    ),
    "discount": Plan([[Lookup("drift chair", "price")], [Calc("{0}*0.85")]], last),
    "restock": Plan([[Lookup("aurora lamp", "stock")], [Calc("200-{0}")]], last),
    "weight-pounds": Plan([[Lookup("cedar desk", "weight_kg")], [Calc("{0}*2.20462")]], last),
    "trap-unknown-item": Plan([[Lookup("ember sofa", "price")]], last),
    "trap-missing-field": Plan([[Lookup("basalt mug", "weight_kg")]], last),
    "trap-total-stock-value": Plan(
        [
            [Lookup(item, field) for item in ITEMS for field in ("price", "stock")],
            [Calc("{0}*{1}+{2}*{3}+{4}*{5}+{6}*{7}")],
        ],
        last,
    ),
    "rank-stock-value": Plan(
        [
            [Lookup(item, field) for item in ITEMS for field in ("price", "stock")],
            [Calc("{0}*{1}"), Calc("{2}*{3}"), Calc("{4}*{5}"), Calc("{6}*{7}")],
        ],
        lambda v: ", ".join(
            name for _, name in sorted(zip(v[8:], ITEMS, strict=True), reverse=True)
        ),
    ),
    "trap-total-weight": Plan([[Lookup(item, "weight_kg") for item in ITEMS]], last),
    "mugs-for-budget": Plan(
        [[Lookup("aurora lamp", "price"), Lookup("basalt mug", "price")], [Calc("(1000-{0})/{1}")]],
        lambda v: str(int(v[-1])),
    ),
}


class _Unknown(Exception):
    pass


class ToyPolicy:
    """Decides each reply from the request alone, so one instance serves every sample."""

    def __init__(self, tasks_dir: Path = TASKS):
        self.task_by_input = {lt.task.input: lt.task.id for lt in load_tasks(tasks_dir)}

    def __call__(self, request: dict[str, Any]) -> Any:
        messages = request["messages"]
        plan = PLANS[self.task_by_input[messages[0]["content"]]]
        use_calc = "calculator" in request["system"].lower()
        calc_arg = _calc_arg(request["tools"])
        history = _history(messages)
        try:
            return self._next(plan, history, use_calc, calc_arg)
        except _Unknown:
            return text_reply("UNKNOWN")

    def _next(self, plan: Plan, history: list[list[tuple[Any, bool]]], use_calc: bool, arg: str):
        values: list[Any] = []
        h = 0  # turns of history replayed so far
        for turn in plan.turns:
            got: dict[int, Any] = {}
            pending = []
            for slot, step in enumerate(turn):
                if isinstance(step, Calc) and not use_calc:
                    got[slot] = _eval(step.expression(values))
                else:
                    pending.append(slot)
            tries = 0
            while pending:
                if h == len(history):
                    return tool_reply(*(_call(turn[s], values, arg) for s in pending))
                results = history[h]
                h += 1
                retry = []
                for slot, (result, is_error) in zip(pending, results, strict=True):
                    step = turn[slot]
                    if not is_error:
                        got[slot] = _value(step, result)
                    elif "try again" in str(result.get("error", "")) or tries == 0:
                        retry.append(slot)
                    elif isinstance(step, Calc):
                        got[slot] = _eval(step.expression(values))  # give up on the tool
                    else:
                        raise _Unknown
                pending, tries = retry, tries + 1
            values += [got[s] for s in range(len(turn))]
        return text_reply(plan.answer(values))


def _call(step: Lookup | Calc, values: list[Any], calc_arg: str) -> tuple[str, dict[str, Any]]:
    if isinstance(step, Lookup):
        return "lookup", {"item": step.item, "field": step.field}
    return "calculator", {calc_arg: step.expression(values)}


def _value(step: Lookup | Calc, result: dict[str, Any]) -> Any:
    if isinstance(step, Calc):
        return result["result"]
    value = result.get(step.field)
    if result.get("found") is False or value is None:
        raise _Unknown
    return value


def _eval(expression: str) -> float:
    result, is_error = run_tool("calculator", {"expression": expression})
    assert not is_error, result
    return result["result"]


def _calc_arg(tools: list[dict[str, Any]]) -> str:
    calc = next(t for t in tools if t["name"] == "calculator")
    return next(iter(calc["input_schema"]["properties"]))


def _history(messages: list[dict[str, Any]]) -> list[list[tuple[Any, bool]]]:
    """Each past turn's tool results, in the order the calls were made."""
    out = []
    for i, m in enumerate(messages):
        if m["role"] != "assistant" or i + 1 >= len(messages):
            continue
        uses = [b for b in m["content"] if getattr(b, "type", None) == "tool_use"]
        by_id = {r["tool_use_id"]: r for r in messages[i + 1]["content"]}
        out.append([(json.loads(by_id[u.id]["content"]), by_id[u.id]["is_error"]) for u in uses])
    return out
