"""The analyst agent's tools. Deterministic: all randomness in a run comes from the agent."""

from __future__ import annotations

import math
from typing import Any

from examples.analyst import world as w
from splitpoint.examples.toy_agent.tools import run_tool as toy_run_tool

PAGE_SIZE = 8
TRADE_PAGE_SIZE = 10
ANSWER_TOOL = "submit_answer"
STATUSES = ("active", "closed", "all")

TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_funds",
        "description": (
            "List Northwind's funds, 8 per page, ordered by id: id, name, launch year (vintage), "
            "status and fee. status is 'active' (the default), 'closed' or 'all'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": list(STATUSES)},
                "vintage": {"type": "integer", "description": "Launch year, e.g. 2017."},
                "page": {"type": "integer", "minimum": 1},
            },
        },
    },
    {
        "name": "fund_stats",
        "description": (
            "One fund's strategy, fee, manager and the manager's career in years, assets in "
            "$M (active funds), and its annualized return over its first 3 years next to its "
            "benchmark's, in percent. Closed funds too."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"fund_id": {"type": "string"}},
            "required": ["fund_id"],
        },
    },
    {
        "name": "rank_funds",
        "description": (
            "Active funds ranked by return in one calendar year (2021 to 2023), worst first, in %."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"year": {"type": "integer"}},
            "required": ["year"],
        },
    },
    {
        "name": "program_members",
        "description": "The funds in one of Northwind's programs, and the year it started.",
        "input_schema": {
            "type": "object",
            "properties": {"program": {"type": "string"}},
            "required": ["program"],
        },
    },
    {
        "name": "analyst_record",
        "description": (
            "An analyst's stock calls last year: how many, and how many were right. "
            "Set by_sector to split them by sector."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"analyst": {"type": "string"}, "by_sector": {"type": "boolean"}},
            "required": ["analyst"],
        },
    },
    {
        "name": "fraud_cases",
        "description": "Confirmed fraud cases per region in one year.",
        "input_schema": {
            "type": "object",
            "properties": {"year": {"type": "integer"}},
            "required": ["year"],
        },
    },
    {
        "name": "accounts",
        "description": "How many accounts are open in a region.",
        "input_schema": {
            "type": "object",
            "properties": {"region": {"type": "string"}},
            "required": ["region"],
        },
    },
    {
        "name": "payoffs",
        "description": (
            "The payoff table of a two-player game: for each pair of moves, written "
            "'<first player's move>/<second player's move>', what each player gets."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"game": {"type": "string"}},
            "required": ["game"],
        },
    },
    {
        "name": "game_node",
        "description": (
            "One node of a game tree: whose move it is, and what each move leads to: another "
            "node, or the final payoffs. Every tree starts at node 'root'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"game": {"type": "string"}, "node": {"type": "string"}},
            "required": ["game", "node"],
        },
    },
    {
        "name": "manager_history",
        "description": "A fund's lead managers since launch, with the date each one took over.",
        "input_schema": {
            "type": "object",
            "properties": {"fund_id": {"type": "string"}},
            "required": ["fund_id"],
        },
    },
    {
        "name": "policy",
        "description": "The full text of Northwind's current investment policy.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "pe_holdings",
        "description": (
            "Northwind's private-equity holdings: each company, the year of the deal, the "
            "amount invested and its current value, in $M."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "pe_deal_log",
        "description": (
            "Northwind's private-equity cash events in date order: investments, exits and "
            "write-offs, in $M. Filter by the year of the deal."
        ),
        "input_schema": {"type": "object", "properties": {"deal_year": {"type": "integer"}}},
    },
    {
        "name": "risk_model",
        "description": "The documentation cards of Northwind's fraud-risk models.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "validation_report",
        "description": "The counts behind one fraud-risk model's validation metrics.",
        "input_schema": {
            "type": "object",
            "properties": {"model": {"type": "string"}},
            "required": ["model"],
        },
    },
    {
        "name": "fee_revenue",
        "description": "One year's fee revenue report: revenue by fund and the total, in $M.",
        "input_schema": {
            "type": "object",
            "properties": {"year": {"type": "integer"}},
            "required": ["year"],
        },
    },
    {
        "name": "trades",
        "description": "Northwind's trades in one month ('YYYY-MM'), 10 per page, by date.",
        "input_schema": {
            "type": "object",
            "properties": {"month": {"type": "string"}, "page": {"type": "integer", "minimum": 1}},
            "required": ["month"],
        },
    },
    {
        "name": "risk_flags",
        "description": "Funds the fraud-risk model has flagged, with the date of each flag.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "industry_stats",
        "description": "Industry-wide reference figures. Call it with no topic to list them.",
        "input_schema": {"type": "object", "properties": {"topic": {"type": "string"}}},
    },
    {
        "name": "auction",
        "description": "The rules and known facts of an auction Northwind may bid in.",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "custodian_statement",
        "description": (
            "The custodian's statement of Northwind's settled trades for one month ('YYYY-MM'), "
            "12 per page, by settlement date."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"month": {"type": "string"}, "page": {"type": "integer", "minimum": 1}},
            "required": ["month"],
        },
    },
    {
        "name": "pe_pipeline",
        "description": (
            "Private-equity deals Northwind could make in a year, with their tickets. "
            "Pipelines exist for 2027 (the default) and 2028."
        ),
        "input_schema": {"type": "object", "properties": {"year": {"type": "integer"}}},
    },
    {
        "name": "deal_memo",
        "description": "The investment memo for one pipeline deal.",
        "input_schema": {
            "type": "object",
            "properties": {"deal_id": {"type": "string"}},
            "required": ["deal_id"],
        },
    },
    {
        "name": "desk_alpha",
        "description": (
            "One analyst's expected yearly alpha, $M, on each research desk, for a plan year. "
            "2027 (the default): Lind, Moreau, Ortiz, Sato and Varga, on five desks. 2028: "
            "Kaur and Petrov join, and the industrials and materials desks open."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"analyst": {"type": "string"}, "plan_year": {"type": "integer"}},
            "required": ["analyst"],
        },
    },
    {
        "name": "conflict_register",
        "description": "Compliance's register of analysts' declared conflicts of interest.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "flight_fares",
        "description": (
            "Economy fares, USD, from one city to each other city on the manager-visit list: "
            "London, Dublin, Frankfurt, Madrid, Milan, Stockholm, Zurich."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    },
    {
        "name": "transfer_options",
        "description": (
            "The transfers Northwind can make out of one of its accounts: where to, a fixed fee "
            "in USD and a fee in percent of the amount sent. Treasury's own account is 'ops'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"account": {"type": "string"}},
            "required": ["account"],
        },
    },
    {
        "name": "desk_meeting_notes",
        "description": "Notes from the 2025 research-desk meetings, one meeting per page.",
        "input_schema": {
            "type": "object",
            "properties": {"page": {"type": "integer", "minimum": 1}},
        },
    },
    {
        "name": "fund_terms",
        "description": "The legal terms of one of Northwind's own private funds, e.g. 'Fund III'.",
        "input_schema": {
            "type": "object",
            "properties": {"fund": {"type": "string"}},
            "required": ["fund"],
        },
    },
    {
        "name": "fund_cash_flows",
        "description": "Capital called and distributions paid by one of Northwind's own funds.",
        "input_schema": {
            "type": "object",
            "properties": {"fund": {"type": "string"}},
            "required": ["fund"],
        },
    },
    {
        "name": "calculator",
        "description": "Evaluate an arithmetic expression with + - * / % ** and parentheses.",
        "input_schema": {
            "type": "object",
            "properties": {"expression": {"type": "string"}},
            "required": ["expression"],
        },
    },
    {
        "name": ANSWER_TOOL,
        "description": (
            "Submit your final answer, exactly in the format the question asks for and nothing "
            "else. Only this counts as your answer."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"answer": {"type": "string"}},
            "required": ["answer"],
        },
    },
]

_REQUIRED = {t["name"]: t["input_schema"].get("required", []) for t in TOOLS}


def normalize_args(name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Spelling the model may vary: case, spaces, numbers sent as strings."""
    out = dict(args)
    keys = (
        "status", "fund_id", "program", "game", "node", "topic", "name", "model", "deal_id",
        "account",
    )  # fmt: skip
    for key in keys:
        if isinstance(out.get(key), str):
            sep = "_" if key in ("node", "topic", "name", "account") else "-"
            if key == "model":
                out[key] = out[key].replace("_", "-")
            out[key] = out[key].strip().lower().replace(" ", sep)
    if isinstance(out.get("month"), str):
        out["month"] = out["month"].strip()
    for key in ("analyst", "region", "city"):
        if isinstance(out.get(key), str):
            out[key] = out[key].strip().title()
    for key in ("vintage", "year", "page", "deal_year", "plan_year"):
        if isinstance(out.get(key), str) and out[key].strip().isdigit():
            out[key] = int(out[key])
    if name == "game_node" and isinstance(out.get("game"), str):
        out["game"] = out["game"].replace("-", "_")
    if name == "payoffs" and isinstance(out.get("game"), str):
        out["game"] = out["game"].replace("-", "_")
    return out


def run_tool(name: str, args: dict[str, Any]) -> tuple[Any, bool]:
    if name not in _REQUIRED:
        return {"error": f"unknown tool {name!r}"}, True
    for key in _REQUIRED[name]:
        if key not in args:
            return {"error": f"missing argument {key!r}"}, True
    return _HANDLERS[name](args)


def _list_funds(a: dict[str, Any]) -> tuple[Any, bool]:
    status = a.get("status", "active")
    if status not in STATUSES:
        return {"error": f"status must be one of {', '.join(STATUSES)}"}, True
    page = a.get("page", 1)
    if not isinstance(page, int) or page < 1:
        return {"error": "page must be a whole number from 1"}, True
    vintage = a.get("vintage")
    funds = [
        f
        for f in w.FUNDS.values()
        if (status == "all" or f["status"] == status)
        and (vintage is None or f["vintage"] == vintage)
    ]
    pages = max(1, math.ceil(len(funds) / PAGE_SIZE))
    shown = funds[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
    keys = ("id", "name", "vintage", "status", "fee_pct")
    return {
        "status": status,
        "vintage": vintage,
        "page": page,
        "pages": pages,
        "total": len(funds),
        "funds": [{k: f[k] for k in keys} for f in shown],
    }, False


def _fund_stats(a: dict[str, Any]) -> tuple[Any, bool]:
    fund = w.FUNDS.get(a["fund_id"])
    if fund is None:
        return {"error": f"no fund {a['fund_id']!r}; ids look like 'f07'"}, True
    out = dict(fund)
    restated = [
        {"year": year, "first_reported_pct": w.YEAR_RETURNS[year][fid], "restated_pct": pct,
         "restated_on": on}
        for year, funds in w.RESTATED.items()
        for fid, (pct, on) in funds.items()
        if fid == a["fund_id"]
    ]  # fmt: skip
    if restated:
        out["restatements"] = restated
    return out, False


def _rank_funds(a: dict[str, Any]) -> tuple[Any, bool]:
    year = a["year"]
    returns = w.YEAR_RETURNS.get(year, {})
    ranked = sorted(returns.items(), key=lambda kv: kv[1])
    average = round(sum(returns.values()) / len(returns), 2) if returns else None
    return {
        "year": year,
        "basis": "gross of fees, as first reported",
        "funds": [{"id": f, "return_pct": r} for f, r in ranked],
        "average_return_pct": average,
    }, False


def _program_members(a: dict[str, Any]) -> tuple[Any, bool]:
    program = w.PROGRAMS.get(a["program"])
    if program is None:
        return {"program": a["program"], "funds": [], "known": sorted(w.PROGRAMS)}, False
    return {"program": a["program"], **program}, False


def _analyst_record(a: dict[str, Any]) -> tuple[Any, bool]:
    record = w.ANALYSTS.get(a["analyst"])
    if record is None:
        return {"error": f"no analyst {a['analyst']!r}; known: {', '.join(w.ANALYSTS)}"}, True
    if a.get("by_sector"):
        return {
            "analyst": a["analyst"],
            "sectors": {s: {"calls": c, "hits": h} for s, (c, h) in record.items()},
        }, False
    calls = sum(c for c, _ in record.values())
    hits = sum(h for _, h in record.values())
    return {"analyst": a["analyst"], "calls": calls, "hits": hits}, False


def _fraud_cases(a: dict[str, Any]) -> tuple[Any, bool]:
    return {"year": a["year"], "cases": w.FRAUD_CASES.get(a["year"], {})}, False


def _accounts(a: dict[str, Any]) -> tuple[Any, bool]:
    if a["region"] not in w.ACCOUNTS:
        return {"error": f"no region {a['region']!r}; known: {', '.join(w.ACCOUNTS)}"}, True
    return {"region": a["region"], "open_accounts": w.ACCOUNTS[a["region"]]}, False


def _payoffs(a: dict[str, Any]) -> tuple[Any, bool]:
    game = w.GAMES.get(a["game"])
    if game is None:
        return {"error": f"no game {a['game']!r}; known: {', '.join(w.GAMES)}"}, True
    first, second = game["players"]
    table = {k: {first: p1, second: p2} for k, (p1, p2) in game["payoffs"].items()}
    return {
        "game": a["game"],
        "players": game["players"],
        "moves": game["moves"],
        "payoffs": table,
    }, False


def _game_node(a: dict[str, Any]) -> tuple[Any, bool]:
    tree = w.GAME_TREES.get(a["game"])
    if tree is None:
        return {"error": f"no game tree {a['game']!r}; known: {', '.join(w.GAME_TREES)}"}, True
    node = tree.get(a["node"])
    if node is None:
        return {"error": f"no node {a['node']!r} in {a['game']!r}"}, True
    return {"game": a["game"], "node": a["node"], **node}, False


def _manager_history(a: dict[str, Any]) -> tuple[Any, bool]:
    if a["fund_id"] not in w.FUNDS:
        return {"error": f"no fund {a['fund_id']!r}; ids look like 'f07'"}, True
    return {"fund_id": a["fund_id"], "lead_managers": w.MANAGER_HISTORY[a["fund_id"]]}, False


def _policy(a: dict[str, Any]) -> tuple[Any, bool]:
    return {"text": w.FEE_POLICY}, False


def _pe_holdings(a: dict[str, Any]) -> tuple[Any, bool]:
    held = [
        {k: d[k] for k in ("id", "name", "deal_year", "invested_musd")}
        | {"current_value_musd": d["value_musd"]}
        for d in w.DEALS
        if d["outcome"] == "held"
    ]
    return {"valued_on": w.PE_VALUED_ON, "holdings": held}, False


def _pe_deal_log(a: dict[str, Any]) -> tuple[Any, bool]:
    year = a.get("deal_year")
    return {"events": [e for e in w.DEAL_LOG if year is None or e["deal_year"] == year]}, False


def _risk_model(a: dict[str, Any]) -> tuple[Any, bool]:
    return {"models": [dict(m) for m in w.RISK_MODELS]}, False


def _validation_report(a: dict[str, Any]) -> tuple[Any, bool]:
    report = w.VALIDATION_REPORTS.get(a["model"])
    if report is None:
        return {"error": f"no model {a['model']!r}; known: {', '.join(w.VALIDATION_REPORTS)}"}, True
    return {"model": a["model"], **report}, False


def _fee_revenue(a: dict[str, Any]) -> tuple[Any, bool]:
    report = w.FEE_REVENUE.get(a["year"])
    if report is None:
        return {"year": a["year"], "funds": [], "note": "no report for this year"}, False
    return report, False


def _trades(a: dict[str, Any]) -> tuple[Any, bool]:
    month, page = a["month"], a.get("page", 1)
    rows = w.TRADES.get(month, [])
    slices = w.TRADE_PAGES.get(month) or _pages(len(rows), TRADE_PAGE_SIZE)
    if not 1 <= page <= len(slices):
        return {"month": month, "page": page, "trades": []}, False
    start, end = slices[page - 1]
    return {
        "month": month,
        "page": page,
        "pages": len(slices),
        "total_count": len(rows),
        "trades": rows[start:end],
    }, False


def _risk_flags(a: dict[str, Any]) -> tuple[Any, bool]:
    return {"flags": list(w.RISK_FLAGS)}, False


def _industry_stats(a: dict[str, Any]) -> tuple[Any, bool]:
    topic = a.get("topic")
    if not topic:
        return {"topics": list(w.INDUSTRY_STATS)}, False
    if topic not in w.INDUSTRY_STATS:
        return {"error": f"no topic {topic!r}; topics: {', '.join(w.INDUSTRY_STATS)}"}, True
    return {"topic": topic, "figure": w.INDUSTRY_STATS[topic]}, False


def _auction(a: dict[str, Any]) -> tuple[Any, bool]:
    auction = w.AUCTIONS.get(a["name"])
    if auction is None:
        return {"error": f"no auction {a['name']!r}; known: {', '.join(w.AUCTIONS)}"}, True
    return {"name": a["name"], **auction}, False


def _calculator(a: dict[str, Any]) -> tuple[Any, bool]:
    return toy_run_tool("calculator", {"expression": a["expression"]})


def _submit_answer(a: dict[str, Any]) -> tuple[Any, bool]:
    if not isinstance(a["answer"], str) or not a["answer"].strip():
        return {"error": "answer must be a non-empty string"}, True
    return {"received": True}, False


def _pages(n: int, size: int) -> list[tuple[int, int]]:
    return [(i, min(i + size, n)) for i in range(0, n, size)] or [(0, 0)]


def _custodian_statement(a: dict[str, Any]) -> tuple[Any, bool]:
    month, page = a["month"], a.get("page", 1)
    rows = w.CUSTODIAN.get(month, [])
    slices = _pages(len(rows), w.CUSTODIAN_PAGE_SIZE)
    if not 1 <= page <= len(slices):
        return {"month": month, "page": page, "trades": []}, False
    start, end = slices[page - 1]
    return {
        "month": month,
        "page": page,
        "pages": len(slices),
        "total_count": len(rows),
        "trades": rows[start:end],
    }, False


def _pe_pipeline(a: dict[str, Any]) -> tuple[Any, bool]:
    year = a.get("year", 2027)
    if year not in w.PIPELINES:
        return {
            "error": f"no pipeline for {year!r}; years: {', '.join(map(str, w.PIPELINES))}"
        }, True
    return {"year": year, "deals": w.PIPELINES[year]}, False


def _deal_memo(a: dict[str, Any]) -> tuple[Any, bool]:
    memo = w.DEAL_MEMOS.get(a["deal_id"])
    if memo is None:
        return {"error": f"no deal {a['deal_id']!r}; ids look like 'd04'"}, True
    return memo, False


def _desk_alpha(a: dict[str, Any]) -> tuple[Any, bool]:
    year = a.get("plan_year", 2027)
    plans = {2027: (w.DESKS, w.DESK_ALPHA), 2028: (w.DESKS_2028, w.DESK_ALPHA_2028)}
    if year not in plans:
        return {"error": "plan_year must be 2027 or 2028"}, True
    desks, alpha = plans[year]
    row = alpha.get(a["analyst"])
    if row is None:
        return {"error": f"no analyst {a['analyst']!r} in {year}; known: {', '.join(alpha)}"}, True
    by_desk = dict(zip(desks, row, strict=True))
    return {"analyst": a["analyst"], "plan_year": year, "alpha_musd": by_desk}, False


def _flight_fares(a: dict[str, Any]) -> tuple[Any, bool]:
    fares = w.FARES.get(a["city"])
    if fares is None:
        return {"error": f"no city {a['city']!r}; cities: {', '.join(w.FARES)}"}, True
    return {"from": a["city"], "fares_usd": fares}, False


def _conflict_register(a: dict[str, Any]) -> tuple[Any, bool]:
    return {"conflicts": w.CONFLICTS}, False


def _transfer_options(a: dict[str, Any]) -> tuple[Any, bool]:
    out = w.TRANSFERS.get(a["account"])
    if out is None:
        return {"error": f"no account {a['account']!r}"}, True
    options = [
        {"to": to, "fixed_fee_usd": fixed, "fee_pct": pct} for to, (fixed, pct) in out.items()
    ]
    return {"account": a["account"], "transfers": options}, False


def _desk_meeting_notes(a: dict[str, Any]) -> tuple[Any, bool]:
    page = a.get("page", 1)
    if not 1 <= page <= len(w.MEETING_NOTES):
        return {"page": page, "pages": len(w.MEETING_NOTES), "notes": []}, False
    return {"page": page, "pages": len(w.MEETING_NOTES), **w.MEETING_NOTES[page - 1]}, False


def _own_fund(table: dict[str, Any], a: dict[str, Any]) -> tuple[Any, bool]:
    for name, value in table.items():
        if name.lower() == str(a["fund"]).strip().lower():
            return {"fund": name, **(value if isinstance(value, dict) else {"terms": value})}, False
    return {"error": f"no fund {a['fund']!r}; known: {', '.join(table)}"}, True


_HANDLERS = {
    "list_funds": _list_funds,
    "fund_stats": _fund_stats,
    "rank_funds": _rank_funds,
    "program_members": _program_members,
    "analyst_record": _analyst_record,
    "fraud_cases": _fraud_cases,
    "accounts": _accounts,
    "payoffs": _payoffs,
    "game_node": _game_node,
    "manager_history": _manager_history,
    "policy": _policy,
    "pe_holdings": _pe_holdings,
    "pe_deal_log": _pe_deal_log,
    "risk_model": _risk_model,
    "validation_report": _validation_report,
    "fee_revenue": _fee_revenue,
    "trades": _trades,
    "custodian_statement": _custodian_statement,
    "pe_pipeline": _pe_pipeline,
    "deal_memo": _deal_memo,
    "desk_alpha": _desk_alpha,
    "conflict_register": _conflict_register,
    "flight_fares": _flight_fares,
    "transfer_options": _transfer_options,
    "desk_meeting_notes": _desk_meeting_notes,
    "fund_terms": lambda a: _own_fund(w.FUND_TERMS, a),
    "fund_cash_flows": lambda a: _own_fund(w.FUND_CASH_FLOWS, a),
    "risk_flags": _risk_flags,
    "industry_stats": _industry_stats,
    "auction": _auction,
    "calculator": _calculator,
    ANSWER_TOOL: _submit_answer,
}
