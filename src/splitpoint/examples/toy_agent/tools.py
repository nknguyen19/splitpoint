"""The toy agent's two tools: a catalog lookup and a calculator. No randomness, no clock."""

from __future__ import annotations

import ast
import operator
import re
from typing import Any

# Made-up items, so the model cannot answer from memory and has to call lookup.
CATALOG: dict[str, dict[str, float]] = {
    "aurora-lamp": {"price": 49.90, "stock": 132, "weight_kg": 2.3},
    "basalt-mug": {"price": 12.50, "stock": 870},
    "cedar-desk": {"price": 289.00, "stock": 14, "weight_kg": 38.2},
    "drift-chair": {"price": 145.75, "stock": 0, "weight_kg": 9.4},
}
FIELDS = ["price", "stock", "weight_kg"]

TOOLS: list[dict[str, Any]] = [
    {
        "name": "lookup",
        "description": (
            "Look up one fact about a catalog item: its price in USD, units in stock, "
            "or weight in kg. Says so if the item or the fact is not in the catalog."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "item": {"type": "string", "description": "Item name, e.g. 'aurora lamp'."},
                "field": {"type": "string", "enum": FIELDS},
            },
            "required": ["item", "field"],
            "additionalProperties": False,
        },
    },
    {
        "name": "calculator",
        "description": "Evaluate an arithmetic expression with + - * / ** % and parentheses.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"expression": {"type": "string", "description": "e.g. '3 * 289'"}},
            "required": ["expression"],
            "additionalProperties": False,
        },
    },
]

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def normalize_args(name: str, args: dict[str, Any]) -> dict[str, Any]:
    """The form recorded in the trace, so 'Aurora Lamp' and 'aurora-lamp' compare equal."""
    out = dict(args)  # unknown args are kept, so a renamed arg still shows in the trace
    if name == "lookup":
        if "item" in out:
            out["item"] = re.sub(r"[\s_]+", "-", str(out["item"]).strip().lower())
        if "field" in out:
            out["field"] = str(out["field"]).strip().lower()
    elif name == "calculator" and "expression" in out:
        out["expression"] = re.sub(r"\s+", "", str(out["expression"]))
    return out


def run_tool(name: str, args: dict[str, Any]) -> tuple[Any, bool]:
    """Run a tool on normalized args. Returns (result, is_error); bad input never raises."""
    needed = {"lookup": ("item", "field"), "calculator": ("expression",)}.get(name)
    if needed is None:
        return {"error": f"unknown tool '{name}'"}, True
    missing = [a for a in needed if a not in args]
    if missing:
        return {"error": f"missing argument {missing[0]!r}"}, True
    if name == "lookup":
        return _lookup(args["item"], args["field"])
    return _calculate(args["expression"])


def _lookup(item: str, field: str) -> tuple[Any, bool]:
    # "Not in the catalog" is an answer, not a failure: the traps expect the agent to look,
    # get this, and decline. Errors are kept for bad input.
    if field not in FIELDS:
        return {"error": f"field must be one of {FIELDS}"}, True
    if item not in CATALOG:
        return {"item": item, "found": False, "items": sorted(CATALOG)}, False
    return {"item": item, field: CATALOG[item].get(field)}, False


def _calculate(expression: str) -> tuple[Any, bool]:
    try:
        value = _eval(ast.parse(expression, mode="eval").body)
    except (SyntaxError, ValueError, ZeroDivisionError, OverflowError) as exc:
        return {"error": f"cannot evaluate '{expression}': {exc}"}, True
    return {"result": round(value, 6)}, False


def _eval(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _eval(node.left), _eval(node.right)
        # Stops '9**9**9', which would hang the process.
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("exponent too large")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    raise ValueError("only numbers and + - * / ** % are allowed")
