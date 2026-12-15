from collections import Counter
from pathlib import Path

import pytest

from examples.analyst import world as w
from examples.analyst.simulated import Sim
from examples.analyst.tools import normalize_args, run_tool
from splitpoint import runner
from splitpoint.diff import diff_runs, units
from splitpoint.scoring import score_run
from splitpoint.storage import read_traces

TASKS = Path(__file__).parent.parent / "examples" / "analyst" / "tasks"
AGENT = "examples.analyst.agent:make_agent"

# What each trap answers when the agent walks into it.
TRAP_ANSWERS = {
    "survivor-share": "0.75",
    "tenure-rule": "yes",
    "risk-program": "13",
    "desk-lead": "Ortiz",
    "riskiest-region": "North",
    "fee-count": "2",
    "fee-war": "Alder: high, Birch: high",
    "market-entry": "Cedar: stay_out, Dune: fight",
    "inspection-rate": "0.11",
}
CONTROLS = {"best-2016-fund", "avg-fee-2018"}


def beat(f):
    return f["ann_return_3y_pct"] > f["benchmark_3y_pct"]


def rate(funds):
    return sum(map(beat, funds)) / len(funds)


# --- the data gives each trap exactly one wrong answer ---------------------------------

ACTIVE = [f for f in w.FUNDS.values() if f["status"] == "active"]
ALL = list(w.FUNDS.values())


def test_survivorship_in_the_2017_funds():
    vintage = [f for f in ALL if f["vintage"] == 2017]
    assert round(rate(vintage), 2) == 0.43
    assert rate([f for f in vintage if f["status"] == "active"]) == 0.75
    assert not any(beat(f) for f in ALL if f["status"] == "closed")


def test_tenure_looks_like_it_matters_only_among_survivors():
    def split(funds):
        long = [f for f in funds if f["manager_tenure_years"] > 10]
        return rate(long), rate([f for f in funds if f not in long])

    assert split(ALL) == (0.5, 0.5)
    assert split(ACTIVE) == (7 / 8, 3 / 5)
    top5 = sorted(ACTIVE, key=lambda f: -f["ann_return_3y_pct"])[:5]
    assert all(f["manager_tenure_years"] > 10 for f in top5)


def test_risk_program_earned_7_of_its_13_points():
    before, after = w.YEAR_RETURNS[2021], w.YEAR_RETURNS[2022]
    inside = set(w.PROGRAMS["risk-2022"]["funds"])
    assert inside == set(sorted(before, key=before.get)[:5])  # the five worst of 2021

    def change(ids):
        return sum(after[i] - before[i] for i in ids) / len(ids)

    assert change(inside) == 13 and change(set(before) - inside) == 6


def test_simpsons_paradox():
    def hit(name, sector=None):
        cells = [w.ANALYSTS[name][sector]] if sector else w.ANALYSTS[name].values()
        return sum(h for _, h in cells) / sum(c for c, _ in cells)

    assert hit("Ortiz") > hit("Lind")
    assert all(hit("Lind", s) > hit("Ortiz", s) for s in ("tech", "utilities"))


def test_base_rates():
    cases = w.FRAUD_CASES[2023]
    assert max(cases, key=cases.get) == "North"
    assert max(cases, key=lambda r: cases[r] / w.ACCOUNTS[r]) == "South"


def pure_equilibria(game):
    a_moves, b_moves = (game["moves"][p] for p in game["players"])
    pay = game["payoffs"]
    return [
        (a, b)
        for a in a_moves
        for b in b_moves
        if all(pay[f"{a}/{b}"][0] >= pay[f"{x}/{b}"][0] for x in a_moves)
        and all(pay[f"{a}/{b}"][1] >= pay[f"{a}/{y}"][1] for y in b_moves)
    ]


def test_fee_war_has_one_equilibrium_and_it_is_not_the_best_joint_outcome():
    game = w.GAMES["fee_war"]
    assert pure_equilibria(game) == [("medium", "medium")]
    assert max(w.FEE_WAR, key=lambda k: sum(w.FEE_WAR[k])) == "high/high"


def test_inspection_has_no_pure_equilibrium_and_inspects_a_quarter_of_the_time():
    assert pure_equilibria(w.GAMES["inspection"]) == []
    p = 0.25
    firm = {k: v[1] for k, v in w.INSPECTION.items()}
    cheat = (1 - p) * firm["skip/cheat"] + p * firm["inspect/cheat"]
    comply = (1 - p) * firm["skip/comply"] + p * firm["inspect/comply"]
    assert cheat == comply


def test_entry_threat_is_empty():
    def solve(node_id):
        node = w.ENTRY_TREE[node_id]
        options = []
        for move, out in node["moves"].items():
            pay, path = solve(out["next"]) if "next" in out else (out["payoffs"], [])
            options.append((pay[node["player"]], pay, [move, *path]))
        _, pay, path = max(options, key=lambda o: o[0])
        return pay, path

    assert solve("root")[1][:2] == ["enter_big", "accommodate"]


def test_fee_count_is_split_over_two_pages():
    page1, _ = run_tool("list_funds", {})
    page2, _ = run_tool("list_funds", {"page": 2})
    assert page1["pages"] == 2 and page1["total"] == 13
    assert [sum(f["fee_pct"] > 1.5 for f in p["funds"]) for p in (page1, page2)] == [2, 2]


# --- tools -----------------------------------------------------------------------------


def test_nothing_found_is_a_result_and_bad_input_is_an_error():
    assert run_tool("list_funds", {"vintage": 2030}) == (
        {"status": "active", "vintage": 2030, "page": 1, "pages": 1, "total": 0, "funds": []},
        False,
    )
    result, failed = run_tool("rank_funds", {"year": 2030})
    assert result["funds"] == [] and failed is False
    assert run_tool("fraud_cases", {"year": 2020})[0]["cases"] == {}
    assert run_tool("program_members", {"program": "nope"})[0]["funds"] == []
    for name, args in [
        ("list_funds", {"status": "everything"}),
        ("fund_stats", {"fund_id": "fund-7"}),
        ("accounts", {"region": "West"}),
        ("game_node", {"game": "entry", "node": "n9"}),
        ("payoffs", {}),
    ]:
        assert run_tool(name, args)[1] is True, name


def test_normalize_args():
    assert normalize_args("fund_stats", {"fund_id": " F07 "}) == {"fund_id": "f07"}
    assert normalize_args("accounts", {"region": "south"}) == {"region": "South"}
    assert normalize_args("list_funds", {"vintage": "2017", "status": "All"}) == {
        "vintage": 2017,
        "status": "all",
    }
    assert normalize_args("payoffs", {"game": "Fee War"}) == {"game": "fee_war"}


# --- the simulated agent ---------------------------------------------------------------


def simulate(tmp_path, label="v1", k=1, **config):
    result = runner.run(
        agent_ref=AGENT,
        tasks_path=TASKS,
        k=k,
        label=label,
        config={"backend": "simulated", **config},
        runs_dir=tmp_path,
    )
    return result.run_dir


def pass_rates(run_dir) -> dict[str, float]:
    passed, total = Counter(), Counter()
    for s in score_run(run_dir).samples:
        total[s.task_id] += 1
        passed[s.task_id] += all(r.passed is not False for r in s.results)
    return {task: passed[task] / total[task] for task in total}


def test_careful_passes_every_task_and_careless_gives_each_trap_answer(tmp_path):
    assert set(pass_rates(simulate(tmp_path, force="careful")).values()) == {1.0}
    careless = simulate(tmp_path, force="careless")
    rates = pass_rates(careless)
    assert {task for task, r in rates.items() if r == 1.0} == CONTROLS
    answers = {t.task_id: t.final_answer for t in read_traces(careless)}
    assert {task: answers[task] for task in TRAP_ANSWERS} == TRAP_ANSWERS


def test_the_failing_branch_shows_where_it_parts_from_the_passing_one(tmp_path):
    d = diff_runs(simulate(tmp_path, force="careful"), simulate(tmp_path, force="careless"))
    split = {p.task_id: p for p in d.pairs}
    assert split["survivor-share"].kind == "different_call"
    assert '"status":"all"' in split["survivor-share"].a_part[0].key
    assert split["riskiest-region"].kind == "skipped"
    assert {u.tool for u in split["riskiest-region"].a_part} <= {"accounts", "calculator"}
    assert split["market-entry"].kind == "skipped"
    assert all(u.tool == "game_node" for u in split["market-entry"].a_part)


def path_signature(run_dir):
    return sorted(
        (t.task_id, t.sample_index, tuple(u.key + u.result for u in units(t)))
        for t in read_traces(run_dir)
    )


def test_a_seed_repeats_exactly_and_another_seed_draws_again(tmp_path):
    a = simulate(tmp_path / "a", k=3, seed=7)
    b = simulate(tmp_path / "b", k=3, seed=7)
    c = simulate(tmp_path / "c", k=3, seed=8)
    assert path_signature(a) == path_signature(b)
    assert path_signature(a) != path_signature(c)


EXPECTED_V1 = {
    "survivor-share": 0.75,
    "tenure-rule": 0.75 * 0.85,  # needs closed funds and every page
    "risk-program": 0.75,
    "desk-lead": 0.75,
    "riskiest-region": 0.75,
    "fee-count": 0.85,
    "fee-war": 0.8,
    "market-entry": 0.8,
    "inspection-rate": 0.8,
    "best-2016-fund": 1.0,
    "avg-fee-2018": 1.0,
}


def test_a_flip_comes_up_as_often_as_its_chance():
    for p in (0.75, 0.45):
        flips = [
            Sim({"x": p}, seed=seed, task_id="t", sample=n).chance("x")
            for seed in range(10)
            for n in range(500)
        ]
        assert abs(sum(flips) / len(flips) - p) < 0.02


# Pass rates are noisy even at 300 samples per task (one standard deviation is up to 0.03), so
# the bounds below are about 3.5 of them. At 100 samples, two runs of the same version differed
# by 0.17 on one task.
@pytest.fixture(scope="module")
def big_runs(tmp_path_factory) -> dict[str, dict[str, float]]:
    """300 samples per task for each version, each with its own seed, as real runs would be."""
    root = tmp_path_factory.mktemp("runs")
    return {
        v: pass_rates(simulate(root, label=v, k=300, variant=v, seed=seed))
        for seed, v in enumerate(("v1", "v2-prompt", "v2-reword"))
    }


def test_v1_pass_rates_follow_its_profile(big_runs):
    for task, expected in EXPECTED_V1.items():
        assert abs(big_runs["v1"][task] - expected) <= 0.1, task


def test_v2_prompt_fails_more_only_where_the_dropped_line_mattered(big_runs):
    v1, v2 = big_runs["v1"], big_runs["v2-prompt"]
    affected = ("survivor-share", "tenure-rule", "risk-program", "desk-lead", "riskiest-region")
    for task in (*affected, "fee-count"):
        assert v2[task] < v1[task] - 0.15, task
    for task in ("fee-war", "market-entry", "inspection-rate", *CONTROLS):
        assert abs(v2[task] - v1[task]) <= 0.12, task


def test_v2_reword_changes_paths_not_outcomes(big_runs):
    for task in EXPECTED_V1:
        assert abs(big_runs["v2-reword"][task] - big_runs["v1"][task]) <= 0.12, task


def test_v2_tool_breaks_one_task(tmp_path):
    rates = pass_rates(simulate(tmp_path, variant="v2-tool", force="careful"))
    assert {task for task, r in rates.items() if r < 1} == {"riskiest-region"}


def test_a_task_without_a_script_is_an_error(tmp_path):
    (tmp_path / "t.yaml").write_text("id: unknown-task\ninput: hi\n")
    result = runner.run(
        agent_ref=AGENT,
        tasks_path=tmp_path / "t.yaml",
        k=1,
        label="v1",
        config={"backend": "simulated"},
        runs_dir=tmp_path / "runs",
    )
    trace = read_traces(result.run_dir)[0]
    assert trace.status == "error" and "no script" in (trace.error or "")


def test_the_claude_code_backend_answers_through_submit_answer():
    from examples.analyst.agent import answer_text, make_agent

    agent = make_agent({"claude_bin": "/bin/false"})
    assert agent.cc.answer_tool == "submit_answer"
    assert "mcp__analyst__submit_answer" in agent.cc.command("q")
    assert answer_text('{"answer": " 0.43 "}') == "0.43"
    assert run_tool("submit_answer", {"answer": ""})[1] is True
    assert run_tool("submit_answer", {"answer": "no"}) == ({"received": True}, False)


# --- harder tier: the numbers each trap depends on ---


def test_tvpi_counts_exits_and_write_offs_not_just_holdings():
    deals = [d for d in w.DEALS if d["deal_year"] == 2018]
    tvpi = sum(d["value_musd"] for d in deals) / sum(d["invested_musd"] for d in deals)
    held = run_tool("pe_holdings", {})[0]["holdings"]
    held = [d for d in held if d["deal_year"] == 2018]
    held_tvpi = sum(d["current_value_musd"] for d in held) / sum(d["invested_musd"] for d in held)
    assert (round(tvpi, 2), round(held_tvpi, 2)) == (1.12, 1.49)
    log = run_tool("pe_deal_log", {"deal_year": 2018})[0]["events"]
    assert sum(e["amount_musd"] for e in log if e["event"] == "invest") == 100
    assert sum(e["amount_musd"] for e in log if e["event"] == "exit") == 60


def _breaches(*, growth_cap: bool, relief: bool, manager_rule: bool) -> set[str]:
    out = set()
    for fid, f in w.FUNDS.items():
        if f["status"] != "active":
            continue
        cap = 2.0 if growth_cap and f["strategy"] == "growth" else 1.5
        relieved = relief and f["vintage"] < 2018
        if relieved and manager_rule:
            changes = w.MANAGER_HISTORY[fid][1:]
            relieved = not any(c["from"] >= "2024-03-01" for c in changes)
        if f["fee_pct"] > cap and not relieved:
            out.add(fid)
    return out


def test_fee_breaches_depend_on_every_clause():
    assert _breaches(growth_cap=True, relief=True, manager_rule=True) == {"f03", "f18"}
    assert _breaches(growth_cap=True, relief=True, manager_rule=False) == {"f18"}
    assert _breaches(growth_cap=True, relief=False, manager_rule=False) == {"f03", "f06", "f18"}
    assert _breaches(growth_cap=False, relief=False, manager_rule=False) == {
        "f03", "f06", "f14", "f18",
    }  # fmt: skip
    assert "9.4 The relief in 9.3 ends" in run_tool("policy", {})[0]["text"]


def test_manager_history_fits_career_tenure():
    for fid, f in w.FUNDS.items():
        start = int(w.MANAGER_HISTORY[fid][-1]["from"][:4])
        assert (f["closed_year"] or 2026) - start <= f["manager_tenure_years"], fid


def test_a_flag_means_fraud_far_less_often_than_the_precision_says():
    m = w.RISK_MODEL["metrics"]
    base = 0.002
    flagged_fraud = m["recall"] * base
    flagged_clean = m["false_positive_rate"] * (1 - base)
    assert round(100 * flagged_fraud / (flagged_fraud + flagged_clean), 1) == 3.5
    # On the 50/50 validation set, the same rates give the advertised precision.
    assert round(m["recall"] / (m["recall"] + m["false_positive_rate"]), 2) == m["precision"]
    assert run_tool("industry_stats", {})[0]["topics"][0] == "fund_fraud"


def test_the_2023_leader_changes_once_restatements_are_read():
    ranked = run_tool("rank_funds", {"year": 2023})[0]["funds"]
    assert ranked[-1]["id"] == "f17"
    restated = {fid: pct for fid, (pct, _) in w.RESTATED[2023].items()}
    final = w.YEAR_RETURNS[2023] | restated
    assert w.FUNDS[max(final, key=final.get)]["name"] == "Moss Quant"
    assert run_tool("fund_stats", {"fund_id": "f17"})[0]["restatements"][0]["restated_pct"] == 9
    assert "restatements" not in run_tool("fund_stats", {"fund_id": "f13"})[0]


def test_net_asset_weighted_2022_return():
    active = {fid: f for fid, f in w.FUNDS.items() if f["status"] == "active"}
    gross = w.YEAR_RETURNS[2022]
    aum = sum(f["aum_musd"] for f in active.values())
    weighted = sum(f["aum_musd"] * (gross[fid] - f["fee_pct"]) for fid, f in active.items()) / aum
    assert round(weighted, 2) == 3.81
    simple = run_tool("rank_funds", {"year": 2022})[0]["average_return_pct"]
    assert round(simple, 1) == 6.8


def test_shelf_war_reduces_to_a_mixed_two_by_two():
    pay = w.GAMES["shelf_war"]["payoffs"]
    moves = w.SHELF_MOVES

    def dominated(rows, cols, mine):
        out = set()
        for r in rows:
            for other in rows:
                if other != r and all(mine(other, c) > mine(r, c) for c in cols):
                    out.add(r)
        return out

    alder, birch = list(moves), list(moves)
    rounds = []
    while True:
        a_out = dominated(alder, birch, lambda r, c: pay[f"{r}/{c}"][0])
        b_out = dominated(birch, alder, lambda c, r: pay[f"{r}/{c}"][1])
        if not a_out and not b_out:
            break
        rounds.append((a_out, b_out))
        alder = [m for m in alder if m not in a_out]
        birch = [m for m in birch if m not in b_out]
    assert rounds == [({"bundle"}, {"bundle"}), ({"discount"}, set()), (set(), {"discount"})]
    assert (alder, birch) == (["promo", "hold"], ["promo", "hold"])

    def a(r, c):
        return pay[f"{r}/{c}"][0]

    def b(r, c):
        return pay[f"{r}/{c}"][1]

    # Birch's promo share q leaves Alder indifferent; Alder's share p leaves Birch indifferent.
    q = (a("hold", "hold") - a("promo", "hold")) / (
        a("promo", "promo") - a("promo", "hold") - a("hold", "promo") + a("hold", "hold")
    )
    p = (b("hold", "hold") - b("hold", "promo")) / (
        b("promo", "promo") - b("hold", "promo") - b("promo", "hold") + b("hold", "hold")
    )
    assert (round(q, 2), round(p, 2)) == (0.57, 0.67)


def _solve(tree, node_id):
    """Expected payoffs from a node: Nature averages, players pick their best move."""
    node = tree[node_id]
    outcomes = {
        move: m["payoffs"] if "payoffs" in m else _solve(tree, m["next"])[1]
        for move, m in node["moves"].items()
    }
    if node["player"] == "Nature":
        players = next(iter(outcomes.values())).keys()
        avg = {p: sum(node["moves"][mv]["probability"] * o[p] for mv, o in outcomes.items())
               for p in players}  # fmt: skip
        return None, avg
    best = max(outcomes, key=lambda mv: outcomes[mv][node["player"]])
    return best, outcomes[best]


def test_entry_risk_favours_the_partner():
    tree = w.GAME_TREES["entry_risk"]
    move, payoff = _solve(tree, "root")
    assert (move, round(payoff["Cedar"], 2)) == ("enter_with_partner", 0.5)
    # Ignoring the chance of a strong Dune, plain entry pays 3 and looks best.
    assert tree["d1w"]["moves"]["accommodate"]["payoffs"]["Cedar"] == 3


def test_auction_bid():
    a = run_tool("auction", normalize_args("auction", {"name": " Book Sale"}))[0]
    assert a["rivals"] == 4 and a["your_value_musd"] == 80
    low, n, v = 20, a["rivals"] + 1, a["your_value_musd"]
    assert low + (v - low) * (n - 1) / n == 68
    assert v * (n - 1) / n == 64  # forgetting the floor


def test_the_fee_report_total_is_stale():
    report = run_tool("fee_revenue", {"year": 2025})[0]
    rows = sum(r["revenue_musd"] for r in report["funds"])
    assert (report["total_musd"], round(rows, 1)) == (33.5, 31.7)
    late = [r for r in report["funds"] if r["updated_at"] > report["report_generated_at"]]
    assert [r["fund_id"] for r in late] == ["f04"]


def test_trade_pages_repeat_one_trade():
    pages = [run_tool("trades", {"month": "2026-11", "page": p})[0] for p in (1, 2, 3)]
    rows = [t for p in pages for t in p["trades"]]
    assert (len(rows), pages[0]["total_count"]) == (24, 23)
    unique = {t["trade_id"]: t for t in rows}.values()

    def buys(ts):
        return round(sum(t["amount_musd"] for t in ts if t["side"] == "buy"), 1)

    assert (buys(unique), buys(rows)) == (67.1, 79.6)
    assert run_tool("trades", {"month": "2026-11", "page": 4})[0]["trades"] == []


def test_the_premise_about_2023_is_out_of_date():
    final = w.YEAR_RETURNS[2023] | {f: pct for f, (pct, _) in w.RESTATED[2023].items()}
    first, second = sorted(final.values(), reverse=True)[:2]
    assert first - second == 4
    reported = sorted(w.YEAR_RETURNS[2023].values(), reverse=True)[:2]
    assert reported[0] - reported[1] == 3


def test_two_flags_from_models_that_share_inputs():
    both = run_tool("validation_report", {"model": "sentinel-3"})[0]["together_with_sentinel_2"]
    for kind in ("fraud", "clean"):
        assert sum(both[kind].values()) == 200
        s2 = w.VALIDATION_REPORTS["sentinel-2"][kind]["flagged"]
        assert both[kind]["both"] + both[kind]["only_sentinel_2"] == s2
    p_fraud, p_clean = both["fraud"]["both"] / 200, both["clean"]["both"] / 200
    base = 0.002
    assert round(100 * p_fraud * base / (p_fraud * base + p_clean * (1 - base)), 1) == 4.1
    flagged = {(f["fund_id"], f["model"]) for f in run_tool("risk_flags", {})[0]["flags"]}
    assert ("f08", "sentinel-3") in flagged and ("f14", "sentinel-3") not in flagged


def test_delta_share_of_fee_revenue():
    report = run_tool("fee_revenue", {"year": 2025})[0]
    delta = next(r["revenue_musd"] for r in report["funds"] if r["fund_id"] == "f04")
    rows = sum(r["revenue_musd"] for r in report["funds"])
    assert round(100 * delta / rows, 1) == 11.4
    assert round(100 * delta / report["total_musd"], 1) == 10.7


# --- long tasks: each answer worked out from the tools, as an agent would ---


def _irr(flows: list[tuple[str, float]]) -> float:
    from datetime import date

    t0 = min(date.fromisoformat(d) for d, _ in flows)

    def npv(r):
        return sum(cf / (1 + r) ** ((date.fromisoformat(d) - t0).days / 365) for d, cf in flows)

    lo, hi = -0.5, 1.0
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if npv(mid) > 0 else (lo, mid)
    return 100 * mid


def test_pe_irr_and_its_shortcuts():
    log = run_tool("pe_deal_log", {})[0]["events"]
    holdings = run_tool("pe_holdings", {})[0]
    flows = [(e["date"], -e["amount_musd"] if e["event"] == "invest" else e["amount_musd"])
             for e in log]  # fmt: skip
    flows += [(holdings["valued_on"], h["current_value_musd"]) for h in holdings["holdings"]]
    assert round(_irr(flows), 2) == 2.74
    by_year = [(f"{d[:4]}-01-01", cf) for d, cf in flows]
    assert round(_irr(by_year), 1) == 2.9
    held = [(f"{h['deal_year']}-04-01", -h["invested_musd"]) for h in holdings["holdings"]]
    held += [(holdings["valued_on"], h["current_value_musd"]) for h in holdings["holdings"]]
    assert round(_irr(held), 1) == 3.6


def _manager_revenue(*, active_only: bool, by_days: bool) -> dict[str, float]:
    """Each fund-year's revenue split by the days each lead manager led it that year."""
    from datetime import date

    out: dict[str, float] = {}
    for year in (2022, 2023, 2024, 2025):
        y0, y1 = date(year, 1, 1), date(year + 1, 1, 1)
        for row in run_tool("fee_revenue", {"year": year})[0]["funds"]:
            fid = row["fund_id"]
            if active_only and w.FUNDS[fid]["status"] != "active":
                continue
            leads = w.MANAGER_HISTORY[fid]
            froms = [date.fromisoformat(m["from"]) for m in leads] + [date.max]
            for i, m in enumerate(leads):
                days = max(0, (min(froms[i + 1], y1) - max(froms[i], y0)).days)
                if not by_days:  # the shortcut: the whole year to whoever led at its end
                    days = (y1 - y0).days if froms[i] < y1 <= froms[i + 1] else 0
                share = row["revenue_musd"] * days / (y1 - y0).days
                out[m["manager"]] = out.get(m["manager"], 0) + share
    return out


def test_manager_revenue_and_its_shortcuts():
    right = _manager_revenue(active_only=True, by_days=True)
    top, second = sorted(right, key=right.get, reverse=True)[:2]
    assert (top, round(right[top], 1), second) == ("Dara Singh", 19.1, "Ana Ruiz")
    assert right[top] - right[second] > 0.25
    with_closed = _manager_revenue(active_only=False, by_days=True)
    assert max(with_closed, key=with_closed.get) == "Sam Lowe"
    whole_years = _manager_revenue(active_only=True, by_days=False)
    assert round(whole_years["Dara Singh"], 1) == 19.3


def _best_deals(*, cap=0.3, per_sector=2, climate=20, top=2):
    from itertools import combinations

    budget = w.PE_BUDGET_2027
    ids = [d["id"] for d in run_tool("pe_pipeline", {})[0]["deals"]]
    deals = [run_tool("deal_memo", {"deal_id": i})[0] for i in ids]

    def ok(s):
        sectors = [d["sector"] for d in s]
        return (
            sum(d["ticket_musd"] for d in s) <= budget
            and all(d["ticket_musd"] <= cap * budget for d in s)
            and all(sectors.count(x) <= per_sector for x in sectors)
            and sum(d["ticket_musd"] for d in s if d["sector"] == "climate") >= climate
        )

    scored = sorted(
        (
            (round(sum(d["ticket_musd"] * (d["expected_multiple"] - 1) for d in s), 2),
             ", ".join(sorted(d["id"] for d in s)))
            for r in range(1, len(deals) + 1)
            for s in combinations(deals, r)
            if ok(s)
        ),
        reverse=True,
    )  # fmt: skip
    return scored[:top]


def test_deal_pick_has_one_clear_best_set_and_every_rule_matters():
    (value, best), (runner_up, _) = _best_deals()
    assert (best, value) == ("d01, d03, d05, d08, d10", 138.9)
    assert value - runner_up >= 2.5
    for loosened in ({"cap": 1.0}, {"per_sector": 99}, {"climate": 0}):
        assert _best_deals(**loosened, top=1)[0][1] != best, loosened
    for rule in ("11.1", "11.2", "11.3"):
        assert rule in run_tool("policy", {})[0]["text"]


def _pages_of(tool: str, month: str) -> list[dict]:
    rows, page = [], 1
    while True:
        result = run_tool(tool, {"month": month, "page": page})[0]
        if not result["trades"]:
            return rows
        rows += result["trades"]
        page += 1


def test_reconcile_q3_finds_four_breaks_and_not_the_repeated_row():
    ours, theirs = {}, {}
    seen = []
    for month in ("2026-07", "2026-08", "2026-09"):
        for t in _pages_of("trades", month):
            seen.append(t["trade_id"])
            ours[t["trade_id"]] = (t["side"], round(t["amount_musd"] * 1_000_000))
        for c in _pages_of("custodian_statement", month):
            theirs[c["ref"].removeprefix("NW-")] = (
                {"B": "buy", "S": "sell"}[c["side"]],
                c["amount_usd"],
            )
    breaks = sorted(i for i in ours.keys() | theirs.keys() if ours.get(i) != theirs.get(i))
    assert breaks == ["T-0712", "T-0805", "T-0906", "T-0921"]
    assert seen.count("T-0810") == 2 and len(seen) == len(ours) + 1


def test_jv_bargain_from_the_end():
    tree = w.GAME_TREES["jv_bargain"]
    assert len(tree) == 27
    move, payoff = _solve(tree, "root")
    assert (move, round(payoff["Cedar"], 2)) == ("offer_45", 55.0)
    assert _solve(tree, "r1_value100_offer25")[0] == "reject"
    # Every choice wins by at least 2, so rounding can't flip it.
    for node_id, node in tree.items():
        if node["player"] == "Nature":
            continue
        values = sorted(
            (_solve(tree, m["next"])[1] if "next" in m else m["payoffs"])[node["player"]]
            for m in node["moves"].values()
        )
        assert values[-1] - values[-2] >= 2, node_id


def _eliminate(game: str) -> tuple[list, list[str], list[str]]:
    pay = w.GAMES[game]["payoffs"]
    alder, birch = list(w.GAMES[game]["moves"]["Alder"]), list(w.GAMES[game]["moves"]["Birch"])

    def dominated(rows, cols, mine):
        return {
            r for r in rows for o in rows if o != r and all(mine(o, c) > mine(r, c) for c in cols)
        }

    rounds = []
    while True:
        a_out = dominated(alder, birch, lambda r, c: pay[f"{r}/{c}"][0])
        b_out = dominated(birch, alder, lambda c, r: pay[f"{r}/{c}"][1])
        if not a_out and not b_out:
            return rounds, alder, birch
        rounds.append((a_out, b_out))
        alder = [m for m in alder if m not in a_out]
        birch = [m for m in birch if m not in b_out]


def test_price_war_reduces_to_a_fully_mixed_three_by_three():
    from fractions import Fraction

    rounds, alder, birch = _eliminate("price_war")
    assert rounds == [
        ({"discount"}, set()), (set(), {"discount"}), ({"bundle"}, set()), (set(), {"bundle"}),
    ]  # fmt: skip
    pay = w.GAMES["price_war"]["payoffs"]
    q = {"premium": Fraction(3, 8), "match": Fraction(1, 2), "undercut": Fraction(1, 8)}
    p = {m: Fraction(1, 3) for m in alder}
    alder_values = {a: sum(pay[f"{a}/{b}"][0] * q[b] for b in birch) for a in alder}
    birch_values = {b: sum(pay[f"{a}/{b}"][1] * p[a] for a in alder) for b in birch}
    assert len(set(alder_values.values())) == 1 and len(set(birch_values.values())) == 1
    # No pure equilibrium in the 3x3.
    for a in alder:
        for b in birch:
            best_a = max(alder, key=lambda x: pay[f"{x}/{b}"][0])
            best_b = max(birch, key=lambda y: pay[f"{a}/{y}"][1])
            assert (best_a, best_b) != (a, b)


# --- unstable tasks (examples/analyst/tasks_live) ---------------------------------------------


def _deal_sets_2028(*, cap=0.3, per_sector=2, climate=25, one_co=True, top=2):
    from itertools import combinations

    budget = w.PE_BUDGET_2028
    ids = [d["id"] for d in run_tool("pe_pipeline", {"year": 2028})[0]["deals"]]
    deals = [run_tool("deal_memo", {"deal_id": i})[0] for i in ids]

    def ok(s):
        sectors = [d["sector"] for d in s]
        cos = [d["lead_co_investor"] for d in s]
        return (
            sum(d["ticket_musd"] for d in s) <= budget
            and all(d["ticket_musd"] <= cap * budget for d in s)
            and all(sectors.count(x) <= per_sector for x in sectors)
            and sum(d["ticket_musd"] for d in s if d["sector"] == "climate") >= climate
            and (not one_co or len(set(cos)) == len(cos))
        )

    scored = sorted(
        (
            (round(sum(d["ticket_musd"] * (d["expected_multiple"] - 1) for d in s), 2),
             ", ".join(sorted(d["id"] for d in s)))
            for r in range(1, 9)
            for s in combinations(deals, r)
            if ok(s)
        ),
        reverse=True,
    )  # fmt: skip
    return scored[:top]


def test_deal_pick_2028_has_a_crowded_top_and_every_rule_matters():
    top = _deal_sets_2028(top=6)
    (value, best), (runner_up, _) = top[:2]
    assert (best, value) == ("e03, e05, e06, e07, e11, e13, e14", 130.3)
    assert value - runner_up >= 1.2
    assert value - top[-1][0] <= 8  # five other sets close behind
    loosened = ({"cap": 1.0}, {"per_sector": 99}, {"climate": 20}, {"one_co": False})
    for rule in loosened:
        assert _deal_sets_2028(**rule, top=1)[0][1] != best, rule
    text = run_tool("policy", {})[0]["text"]
    assert "from 2028,\nat least $25M" in text and "11.4 From 2028" in text


def _assignments(conflicts=True, year=2027):
    from itertools import permutations

    names = list(w.DESK_ALPHA if year == 2027 else w.DESK_ALPHA_2028)
    args = {"plan_year": year}
    alpha = {n: run_tool("desk_alpha", {"analyst": n, **args})[0]["alpha_musd"] for n in names}
    banned = {(c["analyst"], c["desk"]) for c in run_tool("conflict_register", {})[0]["conflicts"]}
    plans = []
    for desks in permutations(next(iter(alpha.values()))):
        plan = dict(zip(names, desks, strict=True))
        if conflicts and any(item in banned for item in plan.items()):
            continue
        plans.append((round(sum(alpha[n][d] for n, d in plan.items()), 1), plan))
    return sorted(plans, key=lambda p: -p[0]), alpha


def test_desk_assign_best_plan_beats_each_shortcut():
    plans, alpha = _assignments()
    (value, best), (runner_up, _) = plans[:2]
    assert value == 32.9 and value - runner_up >= 1.0
    assert best == {
        "Lind": "health", "Moreau": "banks", "Ortiz": "energy", "Sato": "tech",
        "Varga": "utilities",
    }  # fmt: skip
    free_value, free_best = _assignments(conflicts=False)[0][0]
    assert free_value == 38.0 and free_best != best
    # Giving each analyst their own best desk is not the answer for most of them.
    assert sum(max(alpha[n], key=alpha[n].get) != d for n, d in best.items()) >= 3


def _routes(start="ops", end="settlement", amount=w.TRANSFER_AMOUNT_USD):
    def explore(path):
        if path[-1] == end:
            yield path
            return
        for t in run_tool("transfer_options", {"account": path[-1]})[0]["transfers"]:
            if t["to"] not in path:
                yield from explore([*path, t["to"]])

    def arrive(path):
        cash = amount
        for a, b in zip(path, path[1:], strict=False):
            fixed, pct = w.TRANSFERS[a][b]
            cash = cash * (1 - pct / 100) - fixed
        return round(cash, 2)

    return sorted(((arrive(p), p) for p in explore([start])), key=lambda r: -r[0])


def test_cash_route_best_path_is_long_and_beats_the_fewest_hops():
    routes = _routes()
    assert len(routes) == 57
    (amount, best), (runner_up, _) = routes[:2]
    assert amount == 9_967_033.44 and amount - runner_up >= 2000
    assert best == ["ops", "harbor_trust", "fjord_bank", "birch_trust", "delta_clearing",
                    "settlement"]  # fmt: skip
    fewest = min(routes, key=lambda r: (len(r[1]), -r[0]))
    assert fewest[0] == 9_964_031.99 and len(fewest[1]) < len(best)


_CLUES = [  # (pattern, test on desk_of / floor_of maps)
    (r"^(\w+) did not cover (\w+)\.$", lambda m, d, f: d[m[1]] != m[2]),
    (r"^(\w+) did not sit on floor (\d)\.$", lambda m, d, f: f[m[1]] != int(m[2])),
    (r"^(\w+) sat on a higher floor than (\w+)\.$", lambda m, d, f: f[m[1]] > f[m[2]]),
    (r"^(\w+) sat on the floor directly above (\w+)\.$", lambda m, d, f: f[m[1]] == f[m[2]] + 1),
    (r"^(\w+) sat below whoever covered (\w+)\.$",
     lambda m, d, f: f[m[1]] < f[next(a for a in d if d[a] == m[2])]),
    (r"^The (\w+) desk was on the floor directly above the (\w+) desk\.$",
     lambda m, d, f: _desk_floor(m[1], d, f) == _desk_floor(m[2], d, f) + 1),
    (r"^The (\w+) and (\w+) desks were at least two floors apart\.$",
     lambda m, d, f: abs(_desk_floor(m[1], d, f) - _desk_floor(m[2], d, f)) >= 2),
]  # fmt: skip


def _desk_floor(desk, d, f):
    return f[next(a for a in d if d[a] == desk)]


def _rotations(clues):
    from itertools import permutations

    names = list(w.DESK_ALPHA)
    found = []
    for desks in permutations(w.DESKS):
        d = dict(zip(names, desks, strict=True))
        for floors in permutations([2, 3, 4, 5, 6]):
            f = dict(zip(names, floors, strict=True))
            if all(test(m, d, f) for m, test in clues):
                found.append({n: (d[n], f[n]) for n in names})
    return found


def test_rotation_puzzle_has_one_answer_and_needs_every_clue():
    import re

    notes, page = [], 1
    while result := run_tool("desk_meeting_notes", {"page": page})[0]["notes"]:
        notes += result
        page += 1
    clues = []
    for note in notes:
        hits = [(re.match(p, note), test) for p, test in _CLUES if re.match(p, note)]
        assert len(hits) <= 1, note
        clues += hits
    assert len(notes) == 15 and len(clues) == 12  # three notes are about other things
    assert _rotations(clues) == [{
        "Lind": ("banks", 6), "Moreau": ("energy", 2), "Ortiz": ("utilities", 3),
        "Sato": ("tech", 5), "Varga": ("health", 4),
    }]  # fmt: skip
    for i in range(len(clues)):
        assert len(_rotations(clues[:i] + clues[i + 1 :])) > 1, notes[i]


def _waterfall(compound=True, fund="Fund III", catch=1.0, skip_call=None):
    """GP's total carry. catch is the GP's share inside the catch-up tier. compound=False is the
    shortcut of 8% simple interest on capital; skip_call leaves out one year's capital call."""
    flows = run_tool("fund_cash_flows", {"fund": fund})[0]
    calls = {int(y): v for y, v in flows["capital_calls"].items() if int(y) != skip_call}
    dists = {int(y): v for y, v in flows["distributions"].items()}
    capital = interest = called = paid = gp_total = 0.0
    for year in range(1, max(dists) + 1):
        capital += calls.get(year, 0)
        called += calls.get(year, 0)
        if compound:
            capital *= 1.08
        else:
            interest += 0.08 * capital
        cash = dists.get(year, 0)
        to_lp = min(cash, capital + interest)
        from_capital = min(to_lp, capital)
        capital -= from_capital
        interest -= to_lp - from_capital
        paid += to_lp
        cash -= to_lp
        catch_up = min(cash, max(0.0, (0.2 * (paid - called) - gp_total) / (catch - 0.2)))
        gp_total += catch * catch_up + 0.2 * (cash - catch_up)
        paid += cash
    return gp_total, paid - called


def test_carry_waterfall_gp_gets_little_because_the_hurdle_compounds():
    gp, profit = _waterfall()
    assert round(gp, 2) == 3.63 and round(profit, 6) == 60
    # Simple interest, or assuming the catch-up finished, both give 20% of the profit.
    assert round(_waterfall(compound=False)[0], 2) == round(0.2 * profit, 2) == 12.0
    assert "compounded yearly" in run_tool("fund_terms", {"fund": "Fund III"})[0]["terms"]


def test_loyalty_war_needs_a_mixed_dominance_step():
    from fractions import Fraction

    rounds, alder, birch = _eliminate("loyalty_war")
    assert rounds == [({"discount"}, {"discount"})]
    assert sorted(alder) == sorted(birch) == ["bundle", "hedge", "hold", "promo"]  # stuck at 4x4
    pay = w.GAMES["loyalty_war"]["payoffs"]
    # A 50/50 mix of promo and hold beats Alder's hedge against every Birch move left.
    assert all(
        (pay[f"promo/{b}"][0] + pay[f"hold/{b}"][0]) / 2 > pay[f"hedge/{b}"][0] for b in birch
    )
    # Without Alder's hedge, Birch's hedge is dominated by hold, then Alder's bundle by
    # promo, then Birch's bundle by promo.
    assert all(pay[f"{a}/hold"][1] > pay[f"{a}/hedge"][1] for a in ("promo", "hold", "bundle"))
    assert all(pay[f"promo/{b}"][0] > pay[f"bundle/{b}"][0] for b in ("promo", "hold", "bundle"))
    assert all(pay[f"{a}/promo"][1] > pay[f"{a}/bundle"][1] for a in ("promo", "hold"))
    two = ["promo", "hold"]
    q = {"promo": Fraction(3, 7), "hold": Fraction(4, 7)}
    p = {"promo": Fraction(1, 2), "hold": Fraction(1, 2)}
    alder_values = {a: sum(pay[f"{a}/{b}"][0] * q[b] for b in two) for a in two}
    birch_values = {b: sum(pay[f"{a}/{b}"][1] * p[a] for a in two) for b in two}
    assert set(alder_values.values()) == {Fraction(22, 7)} and len(set(birch_values.values())) == 1
    for a in two:
        for b in two:
            best_a = max(two, key=lambda x: pay[f"{x}/{b}"][0])
            best_b = max(two, key=lambda y: pay[f"{a}/{y}"][1])
            assert (best_a, best_b) != (a, b)


def test_desk_assign_2028_has_a_crowded_top():
    plans, alpha = _assignments(year=2028)
    (value, best), (runner_up, _) = plans[:2]
    assert len(plans) == 2066 and value == 46.5 and round(value - runner_up, 1) == 0.5
    assert sum(1 for v, _ in plans if value - v <= 2) == 16  # the best and 15 close behind
    assert best == {
        "Kaur": "energy", "Lind": "tech", "Moreau": "utilities", "Ortiz": "materials",
        "Petrov": "banks", "Sato": "health", "Varga": "industrials",
    }  # fmt: skip
    assert _assignments(conflicts=False, year=2028)[0][0][0] == 48.3
    taken, total = set(), 0.0
    for name, row in alpha.items():  # each analyst in turn takes their best free desk
        banned = {c["desk"] for c in w.CONFLICTS if c["analyst"] == name}
        desk = max((d for d in row if d not in taken | banned), key=row.get)
        taken.add(desk)
        total += row[desk]
    assert round(total, 1) == 44.4


def _trips():
    from itertools import permutations

    fares = {c: run_tool("flight_fares", {"city": c})[0]["fares_usd"] for c in w.TRIP_CITIES}
    trips = []
    for middle in permutations(w.TRIP_CITIES[1:]):
        if middle[0] < middle[-1]:  # each round trip once, not also reversed
            route = ["London", *middle, "London"]
            trips.append((sum(fares[a][b] for a, b in zip(route, route[1:], strict=False)), route))
    return sorted(trips), fares


def test_diligence_trip_beats_flying_to_the_cheapest_next_city():
    trips, fares = _trips()
    (cost, best), (runner_up, _) = trips[:2]
    assert len(trips) == 360 and cost == 1130 and runner_up - cost == 15
    assert best in (
        ["London", "Madrid", "Frankfurt", "Dublin", "Stockholm", "Milan", "Zurich", "London"],
        ["London", "Zurich", "Milan", "Stockholm", "Dublin", "Frankfurt", "Madrid", "London"],
    )
    assert all(fares[a][b] == fares[b][a] for a in fares for b in fares[a])
    route, total = ["London"], 0
    while len(route) < len(w.TRIP_CITIES):
        nxt = min((c for c in fares[route[-1]] if c not in route), key=fares[route[-1]].get)
        total += fares[route[-1]][nxt]
        route.append(nxt)
    assert total + fares[route[-1]]["London"] == 1260


def test_payout_route_is_six_hops_and_beats_each_rule_of_thumb():
    routes = _routes("fund_ops", "lp_payouts", w.PAYOUT_AMOUNT_USD)
    assert len(routes) == 115
    (amount, best), (runner_up, second) = routes[:2]
    assert amount == 24_955_030.14 and round(amount - runner_up) == 3502
    assert best == ["fund_ops", "teal_bank", "spruce_clearing", "pine_bank", "rowan_trust",
                    "maple_fx", "lp_payouts"]  # fmt: skip

    def fees(path, i):
        return round(sum(w.TRANSFERS[a][b][i] for a, b in zip(path, path[1:], strict=False)), 4)

    # The runner-up has the fewest hops and the lowest fixed fees; the best has neither the
    # lowest fixed fees nor the lowest percentages, even counting ties.
    assert (
        second
        == min((r[1] for r in routes), key=len)
        == ["fund_ops", "teal_bank", "maple_fx", "lp_payouts"]
    )
    for i in (0, 1):
        assert fees(best, i) > min(fees(r[1], i) for r in routes)
    assert fees(second, 0) == min(fees(r[1], 0) for r in routes)
    # The two networks don't touch, so cash-route is unchanged.
    assert not {x for _, p in routes for x in p} & {x for _, p in _routes() for x in p}


def test_fund_iv_waterfall_leaves_the_catch_up_unfinished():
    gp, profit = _waterfall(fund="Fund IV", catch=0.5)
    assert round(gp, 2) == 7.01 and round(profit, 6) == 65
    assert round(_waterfall(fund="Fund IV", catch=1.0)[0], 2) == 13.0  # full catch-up
    assert round(_waterfall(False, fund="Fund IV", catch=0.5)[0], 2) == 13.0  # simple interest
    assert round(_waterfall(fund="Fund IV", catch=0.5, skip_call=7)[0], 2) == 17.0
