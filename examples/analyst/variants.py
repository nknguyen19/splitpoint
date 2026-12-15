"""Versions of the analyst agent, and how each one shifts the simulated agent's choices.

v2-prompt drops the line that makes the agent check what a result covers: a regression that
shows only as a lower pass rate across many samples. v2-reword changes only how the agent goes
about things, never the outcome: a change the diff should not flag as a regression. v2-tool is
a data bug that always gives one wrong answer.
"""

from __future__ import annotations

import copy
from typing import Any

from examples.analyst import tools as t

VARIANTS = ("v1", "v2-prompt", "v2-reword", "v2-tool")

CHECK_RULE = "Check what each result covers (filters, pages, groups) before you rely on it.\n"
SYSTEM_PROMPT = (
    "You are an analyst at Northwind Capital, a made-up fund-of-funds.\n"
    "Use the tools for every fact; never guess data.\n"
    + CHECK_RULE
    + "Use the calculator for arithmetic.\n"
    "When you are done, call submit_answer with only the final answer, in the format the "
    "question asks for."
)

BAD_SOUTH_ACCOUNTS = 500_000  # v2-tool; the data says 50,000

# The simulated agent's chances, per version. Outcome choices: take the step that avoids the
# trap. Path choices: change how the agent gets there, never what it concludes.
PROFILES: dict[str, dict[str, float]] = {
    "v1": {
        "include_closed": 0.75,  # ask for closed funds too
        "follow_pages": 0.85,  # read every page of a list
        "compare_groups": 0.75,  # compare like with like: per group, per account, a control
        "solve_game": 0.8,  # find the equilibrium, not the outcome that looks best
        "batch": 0.6,  # make independent calls in one turn
        "use_calculator": 0.7,
        "verify": 0.15,  # repeat a call to check it
        "bad_arg_first": 0.1,  # send a bad argument, read the error, fix it
    },
}
PROFILES["v2-prompt"] = {
    **PROFILES["v1"],
    "include_closed": 0.35,
    "follow_pages": 0.5,
    "compare_groups": 0.45,
}
PROFILES["v2-reword"] = {**PROFILES["v1"], "batch": 0.3, "use_calculator": 0.5, "verify": 0.35}
PROFILES["v2-tool"] = dict(PROFILES["v1"])

_REWORDED = {
    "list_funds": "Northwind funds, 8 a page, by id. Filter with status ('active' by default, "
    "'closed', 'all') and vintage (launch year).",
    "fund_stats": "Details of one fund, closed or not: strategy, fee, manager and career "
    "years, assets ($M, active funds), and its first-3-year annualized return against its "
    "benchmark (%).",
    "calculator": "Arithmetic: + - * / % ** and parentheses.",
}


def check(variant: str) -> str:
    if variant not in VARIANTS:
        raise ValueError(f"variant must be one of {VARIANTS}, got {variant!r}")
    return variant


def system_prompt(variant: str) -> str:
    if variant == "v2-prompt":
        return SYSTEM_PROMPT.replace(CHECK_RULE, "")
    return SYSTEM_PROMPT


def tools(variant: str) -> list[dict[str, Any]]:
    if variant != "v2-reword":
        return t.TOOLS
    reworded = copy.deepcopy(t.TOOLS)
    for tool in reworded:
        tool["description"] = _REWORDED.get(tool["name"], tool["description"])
    return reworded


def run_tool(variant: str, name: str, args: dict[str, Any]) -> tuple[Any, bool]:
    if variant == "v2-tool" and name == "accounts" and args.get("region") == "South":
        return {"region": "South", "open_accounts": BAD_SOUTH_ACCOUNTS}, False
    return t.run_tool(name, args)
