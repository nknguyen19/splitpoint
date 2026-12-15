"""A simulated analyst that branches and fails like a model does, with no model calls.

Each task is a script that yields one turn of tool calls at a time and decides what to do next
from the results. At each decision it flips a coin whose chance comes from the version's
profile (variants.PROFILES). A flip is fixed by (seed, task, sample, decision), so a run can be
repeated exactly, and two runs with different seeds are two independent draws.

Outcome decisions (include_closed, follow_pages, compare_groups, solve_game) pick between the
careful step and the one that walks into the task's trap. Path decisions (batch, verify,
use_calculator, bad_arg_first) change how the agent gets there, never what it concludes.
"""

from __future__ import annotations

import hashlib
import random
from collections import Counter
from collections.abc import Callable, Generator, Sequence
from dataclasses import dataclass
from typing import Any

from examples.analyst import tools as t
from examples.analyst import variants
from splitpoint import Recorder, Task

OUTCOME_DECISIONS = ("include_closed", "follow_pages", "compare_groups", "solve_game")

# A wrong argument the agent may try first; each makes the tool return an error.
BAD_ARGS = {
    "list_funds": {"status": "everything"},
    "fund_stats": {"fund_id": "fund 7"},
    "accounts": {"region": "south region"},
    "calculator": {"expression": "floor(1/2)"},
}


@dataclass(frozen=True)
class Call:
    name: str
    args: dict[str, Any]


Turn = list[Call]
Plan = Generator[Turn, list[Any], str]


class Sim:
    """One sample's decisions."""

    def __init__(
        self,
        profile: dict[str, float],
        *,
        seed: int,
        task_id: str,
        sample: int,
        force: str | None = None,
    ):
        self.profile = dict(profile)
        if force is not None:
            if force not in ("careful", "careless"):
                raise ValueError(f"force must be careful or careless, got {force!r}")
            for name in OUTCOME_DECISIONS:
                self.profile[name] = 1.0 if force == "careful" else 0.0
        self._key = f"{seed}|{task_id}|{sample}"
        self._counts: Counter[str] = Counter()

    def chance(self, name: str) -> bool:
        return self._rng(name).random() < self.profile[name]

    def shuffled(self, items: Sequence[Any], name: str) -> list[Any]:
        return self._rng(name).sample(list(items), len(items))

    def randint(self, low: int, high: int, name: str) -> int:
        return self._rng(name).randint(low, high)

    def _rng(self, name: str) -> random.Random:
        # Each decision gets its own stream, so adding one decision doesn't shift the others.
        n = self._counts[name]
        self._counts[name] += 1
        digest = hashlib.sha256(f"{self._key}|{name}|{n}".encode()).digest()
        return random.Random(int.from_bytes(digest[:8], "big"))


# --- helpers the task scripts share ----------------------------------------------------


def fetch(s: Sim, calls: list[Call]) -> Generator[Turn, list[Any], list[Any]]:
    """Make independent calls, in one turn or spread over several; results in `calls` order."""
    if not calls:
        return []
    if calls[0].name in BAD_ARGS and s.chance("bad_arg_first"):
        yield [Call(calls[0].name, {**calls[0].args, **BAD_ARGS[calls[0].name]})]
    order = s.shuffled(range(len(calls)), "order")
    chunks = [order]
    if len(calls) > 1 and not s.chance("batch"):
        chunks = []
        while order:
            size = s.randint(1, 3, "chunk")
            chunks.append(order[:size])
            order = order[size:]
    out: list[Any] = [None] * len(calls)
    for chunk in chunks:
        results = yield [calls[i] for i in chunk]
        for i, value in zip(chunk, results, strict=True):
            out[i] = value
    if s.chance("verify"):
        yield [calls[s.randint(0, len(calls) - 1, "verify_which")]]
    return out


def one(s: Sim, name: str, args: dict[str, Any]) -> Generator[Turn, list[Any], Any]:
    return (yield from fetch(s, [Call(name, args)]))[0]


def list_funds(s: Sim, args: dict[str, Any]) -> Generator[Turn, list[Any], list[dict]]:
    first = yield from one(s, "list_funds", args)
    funds = list(first["funds"])
    if first["pages"] > 1 and s.chance("follow_pages"):
        pages = range(2, first["pages"] + 1)
        rest = yield from fetch(s, [Call("list_funds", {**args, "page": p}) for p in pages])
        for page in rest:
            funds += page["funds"]
    return funds


def compute(s: Sim, expression: str) -> Generator[Turn, list[Any], float]:
    return (yield from compute_all(s, [expression]))[0]


def compute_all(s: Sim, expressions: list[str]) -> Generator[Turn, list[Any], list[float]]:
    """Work out each expression, on the calculator or in the agent's head."""
    found: list[Any] = [{}] * len(expressions)
    if s.chance("use_calculator"):
        calls = [Call("calculator", {"expression": e}) for e in expressions]
        found = yield from fetch(s, calls)
    out = []
    for expression, result in zip(expressions, found, strict=True):
        if "result" not in result:
            result, is_error = t.run_tool("calculator", {"expression": expression})
            assert not is_error, result
        out.append(result["result"])
    return out


def beat(stats: dict[str, Any]) -> bool:
    return stats["ann_return_3y_pct"] > stats["benchmark_3y_pct"]


# --- the task scripts ------------------------------------------------------------------


def survivor_share(s: Sim) -> Plan:
    args: dict[str, Any] = {"vintage": 2017}
    if s.chance("include_closed"):
        args["status"] = "all"
    funds = yield from list_funds(s, args)
    stats = yield from fetch(s, [Call("fund_stats", {"fund_id": f["id"]}) for f in funds])
    share = yield from compute(s, f"{sum(beat(x) for x in stats)}/{len(stats)}")
    return f"{share:.2f}"


def tenure_rule(s: Sim) -> Plan:
    args = {"status": "all"} if s.chance("include_closed") else {}
    funds = yield from list_funds(s, args)
    stats = yield from fetch(s, [Call("fund_stats", {"fund_id": f["id"]}) for f in funds])
    groups = (
        [x for x in stats if x["manager_tenure_years"] > 10],
        [x for x in stats if x["manager_tenure_years"] <= 10],
    )
    rates = yield from compute_all(s, [f"{sum(beat(x) for x in g)}/{len(g)}" for g in groups])
    return "yes" if rates[0] > rates[1] + 0.1 else "no"


def risk_program(s: Sim) -> Plan:
    members = yield from one(s, "program_members", {"program": "risk-2022"})
    ranks = yield from fetch(
        s, [Call("rank_funds", {"year": 2021}), Call("rank_funds", {"year": 2022})]
    )
    before, after = ({f["id"]: f["return_pct"] for f in r["funds"]} for r in ranks)
    inside = set(members["funds"])

    def change(ids: list[str]) -> str:
        return f"({'+'.join(f'({after[i]}-({before[i]}))' for i in ids)})/{len(ids)}"

    rise = yield from compute(s, change(sorted(inside)))
    if not s.chance("compare_groups"):
        return f"{rise:g}"  # credits the program with the whole rise
    others = sorted(set(before) - inside)
    baseline = yield from compute(s, change(others))
    effect = yield from compute(s, f"{rise}-{baseline}")
    return f"{effect:g}"


def desk_lead(s: Sim) -> Plan:
    by_sector = s.chance("compare_groups")
    extra = {"by_sector": True} if by_sector else {}
    records = yield from fetch(
        s, [Call("analyst_record", {"analyst": name, **extra}) for name in ("Ortiz", "Lind")]
    )
    if not by_sector:
        rates = yield from compute_all(s, [f"{r['hits']}/{r['calls']}" for r in records])
        return "Ortiz" if rates[0] > rates[1] else "Lind"
    sectors = list(records[0]["sectors"])
    cells = [r["sectors"][sector] for sector in sectors for r in records]
    rates = yield from compute_all(s, [f"{c['hits']}/{c['calls']}" for c in cells])
    wins = Counter("Ortiz" if rates[i] > rates[i + 1] else "Lind" for i in range(0, len(rates), 2))
    return wins.most_common(1)[0][0]


def riskiest_region(s: Sim) -> Plan:
    cases = (yield from one(s, "fraud_cases", {"year": 2023}))["cases"]
    if not s.chance("compare_groups"):
        return max(cases, key=cases.get)  # most cases, not most per account
    regions = list(cases)
    accounts = yield from fetch(s, [Call("accounts", {"region": r}) for r in regions])
    expressions = [
        f"{cases[r]}/{a['open_accounts']}" for r, a in zip(regions, accounts, strict=True)
    ]
    rates = dict(zip(regions, (yield from compute_all(s, expressions)), strict=True))
    return max(rates, key=rates.get)


def fee_count(s: Sim) -> Plan:
    funds = yield from list_funds(s, {})
    return str(sum(f["fee_pct"] > 1.5 for f in funds))


def fee_war(s: Sim) -> Plan:
    game = yield from one(s, "payoffs", {"game": "fee_war"})
    first, second = game["players"]
    table = game["payoffs"]
    if s.chance("solve_game"):
        cells = _pure_equilibria(game)
        cell = cells[0]
    else:
        cell = max(table, key=lambda k: table[k][first] + table[k][second])  # best together
    a, b = cell.split("/")
    return f"{first}: {a}, {second}: {b}"


def market_entry(s: Sim) -> Plan:
    nodes: dict[str, dict] = {}
    level = ["root"]
    depth = 0
    careful = s.chance("solve_game")
    # A careless agent reads two levels, believes Dune's threat to fight, and stays out.
    while level and (careful or depth < 2):
        found = yield from fetch(
            s, [Call("game_node", {"game": "entry", "node": n}) for n in level]
        )
        nodes.update(zip(level, found, strict=True))
        level = [m["next"] for n in found for m in n["moves"].values() if "next" in m]
        depth += 1
    if not careful:
        return "Cedar: stay_out, Dune: fight"
    path = _backward_induction(nodes)
    return ", ".join(f"{player}: {move}" for player, move in path[:2])


def inspection_rate(s: Sim) -> Plan:
    game = yield from one(s, "payoffs", {"game": "inspection"})
    p = game["payoffs"]
    if s.chance("solve_game"):
        # The inspection rate makes the firm indifferent between complying and cheating.
        gain = p["skip/cheat"]["Firm"] - p["skip/comply"]["Firm"]
        loss = p["inspect/comply"]["Firm"] - p["inspect/cheat"]["Firm"]
    else:
        # The trap: balancing the agency's own payoffs, which gives the firm's cheating rate.
        gain = p["skip/comply"]["Agency"] - p["inspect/comply"]["Agency"]
        loss = p["inspect/cheat"]["Agency"] - p["skip/cheat"]["Agency"]
    rate = yield from compute(s, f"{gain}/({gain}+{loss})")
    return f"{rate:.2f}"


def best_2016(s: Sim) -> Plan:
    funds = yield from list_funds(s, {"vintage": 2016, "status": "all"})
    stats = yield from fetch(s, [Call("fund_stats", {"fund_id": f["id"]}) for f in funds])
    return max(stats, key=lambda x: x["ann_return_3y_pct"])["name"]


def avg_fee_2018(s: Sim) -> Plan:
    funds = yield from list_funds(s, {"vintage": 2018})
    fees = "+".join(str(f["fee_pct"]) for f in funds)
    return f"{(yield from compute(s, f'({fees})/{len(funds)}')):.2f}"


PLANS: dict[str, Callable[[Sim], Plan]] = {
    "survivor-share": survivor_share,
    "tenure-rule": tenure_rule,
    "risk-program": risk_program,
    "desk-lead": desk_lead,
    "riskiest-region": riskiest_region,
    "fee-count": fee_count,
    "fee-war": fee_war,
    "market-entry": market_entry,
    "inspection-rate": inspection_rate,
    "best-2016-fund": best_2016,
    "avg-fee-2018": avg_fee_2018,
}


def _pure_equilibria(game: dict[str, Any]) -> list[str]:
    first, second = game["players"]
    table = game["payoffs"]
    moves_a, moves_b = game["moves"][first], game["moves"][second]
    found = []
    for a in moves_a:
        for b in moves_b:
            best_a = all(table[f"{a}/{b}"][first] >= table[f"{x}/{b}"][first] for x in moves_a)
            best_b = all(table[f"{a}/{b}"][second] >= table[f"{a}/{y}"][second] for y in moves_b)
            if best_a and best_b:
                found.append(f"{a}/{b}")
    return found


def _backward_induction(nodes: dict[str, dict]) -> list[tuple[str, str]]:
    """The moves actually played, from the root, when each player picks its best at each node."""

    def solve(node_id: str) -> tuple[dict[str, float], list[tuple[str, str]]]:
        node = nodes[node_id]
        best = None
        for move, outcome in node["moves"].items():
            if "next" in outcome:
                payoffs, path = solve(outcome["next"])
            else:
                payoffs, path = outcome["payoffs"], []
            if best is None or payoffs[node["player"]] > best[0][node["player"]]:
                best = (payoffs, [(node["player"], move), *path])
        assert best is not None
        return best

    return solve("root")[1]


# --- the agent -------------------------------------------------------------------------


class SimulatedAnalyst:
    def __init__(self, variant: str = "v1", seed: int = 0, force: str | None = None):
        self.variant = variants.check(variant)
        self.seed = seed
        self.force = force

    def metadata(self) -> dict[str, Any]:
        return {"backend": "simulated", "variant": self.variant, "seed": self.seed}

    def run(self, task: Task, rec: Recorder) -> str:
        if task.id not in PLANS:
            raise ValueError(f"the simulated analyst has no script for task {task.id!r}")
        sim = Sim(
            variants.PROFILES[self.variant],
            seed=self.seed,
            task_id=task.id,
            sample=rec.sample_index,
            force=self.force,
        )
        plan = PLANS[task.id](sim)
        results: list[Any] | None = None
        seen = 0  # tool results so far, to make token counts grow like a real conversation
        while True:
            try:
                turn = next(plan) if results is None else plan.send(results)
            except StopIteration as done:
                rec.llm_call("simulated", 600 + 120 * seen, 40, stop_reason="end_turn")
                return done.value
            rec.llm_call("simulated", 600 + 120 * seen, 30 + 20 * len(turn), stop_reason="tool_use")
            results = []
            for call in turn:
                args = t.normalize_args(call.name, call.args)
                value, is_error = variants.run_tool(self.variant, call.name, args)
                rec.tool_call(call.name, args, value, is_error=is_error, raw_args=call.args)
                results.append(value)
            seen += len(turn)
