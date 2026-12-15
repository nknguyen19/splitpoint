"""The toy agent's versions: v1 and four planted bugs, each meant to be caught by one scorer.

| variant   | bug                                                     | caught by                |
|-----------|---------------------------------------------------------|--------------------------|
| v2-prompt | the prompt loses "Use the calculator for any arithmetic" | tool_calls               |
| v2-tool   | lookup serves an old price for the cedar desk           | final_answer             |
| v2-loop   | the calculator says "try again" for one input, forever  | loops, budget            |
| v2-schema | the calculator's schema renames `expression` to `expr`  | tool_calls (all failed)  |
"""

from __future__ import annotations

import copy
from typing import Any

from splitpoint.examples.toy_agent import tools as t

VARIANTS = ("v1", "v2-prompt", "v2-tool", "v2-loop", "v2-schema")

CALCULATOR_RULE = "Use the calculator for any arithmetic.\n"
SYSTEM_PROMPT = (
    "You answer questions about a small furniture shop's catalog.\n"
    "Use the lookup tool for every price, stock count or weight. Never guess catalog data.\n"
    + CALCULATOR_RULE
    + "If the catalog does not have the data you need, answer UNKNOWN.\n"
    "Reply with only the final answer: a number with no units or currency sign, an item name, "
    "or UNKNOWN."
)
STALE_CEDAR_PRICE = 279.0  # v2-tool; the catalog says 289.0
LOOP_TRIGGER = "145.75"  # v2-loop: any expression with the drift chair's price


def check(variant: str) -> str:
    if variant not in VARIANTS:
        raise ValueError(f"variant must be one of {VARIANTS}, got {variant!r}")
    return variant


def system_prompt(variant: str) -> str:
    if variant == "v2-prompt":
        return SYSTEM_PROMPT.replace(CALCULATOR_RULE, "")
    return SYSTEM_PROMPT


def tools(variant: str) -> list[dict[str, Any]]:
    if variant != "v2-schema":
        return t.TOOLS
    # Only the schema changes; run_tool still reads `expression`, so every call fails.
    renamed = copy.deepcopy(t.TOOLS)
    calc = next(x for x in renamed if x["name"] == "calculator")["input_schema"]
    calc["properties"]["expr"] = calc["properties"].pop("expression")
    calc["required"] = ["expr"]
    return renamed


def run_tool(variant: str, name: str, args: dict[str, Any]) -> tuple[Any, bool]:
    if (
        variant == "v2-tool"
        and name == "lookup"
        and args == {"item": "cedar-desk", "field": "price"}
    ):
        return {"item": "cedar-desk", "price": STALE_CEDAR_PRICE}, False
    if (
        variant == "v2-loop"
        and name == "calculator"
        and LOOP_TRIGGER in str(args.get("expression"))
    ):
        return {"error": "calculator busy, try again"}, True
    return t.run_tool(name, args)
