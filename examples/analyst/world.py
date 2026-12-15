"""The made-up world the analyst agent works in. Every number is fixed, and chosen so that each
trap in the tasks gives one specific wrong answer; tests/test_analyst.py checks those numbers.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

# Benchmark return over a fund's first 3 years, annualized, in percent, by launch year.
BENCHMARK_3Y = {2016: 6.0, 2017: 5.0, 2018: 7.0, 2019: 8.0}

# id, name, vintage, closed_year (None = active), fee %, strategy, manager, tenure years,
# 3-year annualized return %. All closed funds missed their benchmark: that is why they closed.
_FUNDS = [
    ("f01", "Alder Value", 2016, None, 1.2, "value", "Ana Ruiz", 14, 11.2),
    ("f02", "Basalt Growth", 2016, 2020, 1.8, "growth", "Ben Okafor", 12, 2.1),
    ("f03", "Cinder Quant", 2016, None, 1.6, "quant", "Chen Wei", 6, 7.4),
    ("f04", "Delta Macro", 2016, None, 0.9, "macro", "Dara Singh", 4, 5.1),
    ("f05", "Ember Income", 2016, 2021, 1.1, "income", "Eli Novak", 15, 1.4),
    ("f06", "Fjord Value", 2017, None, 1.7, "value", "Freya Lund", 18, 9.8),
    ("f07", "Garnet Growth", 2017, 2021, 2.0, "growth", "Gil Moreno", 3, -1.2),
    ("f08", "Harbor Quant", 2017, None, 1.0, "quant", "Hana Ito", 11, 8.6),
    ("f09", "Iris Macro", 2017, 2022, 1.4, "macro", "Ivan Petrov", 13, 0.8),
    ("f10", "Juniper Value", 2017, None, 0.8, "value", "Jo Adeyemi", 16, 4.2),
    ("f11", "Kestrel Growth", 2017, 2021, 1.9, "growth", "Kai Brandt", 20, -2.5),
    ("f12", "Linden Income", 2017, None, 1.3, "income", "Lena Kova", 12, 7.9),
    ("f13", "Moss Quant", 2018, None, 1.5, "quant", "Mo Haddad", 17, 12.4),
    ("f14", "Nettle Growth", 2018, None, 1.9, "growth", "Nia Clarke", 8, 8.1),
    ("f15", "Onyx Macro", 2018, 2022, 1.2, "macro", "Omar Diaz", 14, 3.0),
    ("f16", "Pine Value", 2018, None, 1.1, "value", "Pia Berg", 13, 10.5),
    ("f17", "Quill Income", 2019, None, 0.7, "income", "Quinn Hale", 19, 13.1),
    ("f18", "Reed Growth", 2019, None, 2.1, "growth", "Rhea Patel", 5, 9.0),
    ("f19", "Slate Quant", 2019, 2023, 1.6, "quant", "Sam Lowe", 11, 2.2),
    ("f20", "Tarn Macro", 2019, None, 1.0, "macro", "Tess Ngata", 7, 6.5),
]

FUNDS: dict[str, dict[str, Any]] = {
    fid: {
        "id": fid,
        "name": name,
        "vintage": vintage,
        "status": "closed" if closed else "active",
        "closed_year": closed,
        "fee_pct": fee,
        "strategy": strategy,
        "manager": manager,
        "manager_tenure_years": tenure,
        "ann_return_3y_pct": r3,
        "benchmark_3y_pct": BENCHMARK_3Y[vintage],
    }
    for fid, name, vintage, closed, fee, strategy, manager, tenure, r3 in _FUNDS
}

# Calendar-year returns of active funds, in percent. The five worst of 2021 joined the risk
# program in 2022. They rose 13 points; every other fund rose 6, so the program earned 7.
YEAR_RETURNS = {
    2021: {"f04": -12, "f10": -10, "f20": -9, "f14": -8, "f12": -6,
           "f03": -5, "f08": -4, "f18": -3, "f01": -2, "f16": -1,
           "f06": 10, "f13": 12, "f17": 14},
    2022: {"f04": 2, "f10": 5, "f20": 4, "f14": 6, "f12": 3,
           "f03": 1, "f08": 2, "f18": 3, "f01": 5, "f16": 4,
           "f06": 16, "f13": 18, "f17": 20},
}  # fmt: skip
PROGRAMS = {"risk-2022": {"started": 2022, "funds": ["f04", "f10", "f12", "f14", "f20"]}}

# Simpson's paradox: Ortiz is better overall only because most of Ortiz's calls were in the
# easy sector. Lind is better in each sector.
ANALYSTS = {
    "Ortiz": {"tech": (50, 20), "utilities": (200, 180)},  # (calls, hits)
    "Lind": {"tech": (200, 90), "utilities": (50, 47)},
}

# Base rates: North has the most cases, South the most cases per account.
FRAUD_CASES = {2023: {"North": 120, "South": 45, "East": 60}}
ACCOUNTS = {"North": 400_000, "South": 50_000, "East": 150_000}

# Two firms set fees. Birch's "medium" beats its other moves whatever Alder does; Alder's best
# answer to that is "medium" too. Both choosing "high" pays more, but neither can trust it.
# Keys are "<Alder's move>/<Birch's move>".
FEE_WAR = {
    "high/high": (10, 10), "high/medium": (4, 12), "high/low": (2, 6),
    "medium/high": (12, 4), "medium/medium": (7, 7), "medium/low": (3, 5),
    "low/high": (8, 2), "low/medium": (6, 6), "low/low": (5, 4),
}  # fmt: skip

# No move is always best for either side, so both randomize. The agency inspects often enough
# to make cheating not pay: 10(1-p) - 30p = 0, so p = 0.25. The trap uses the agency's own
# payoffs instead, which gives the firm's cheating rate, 4/35 ≈ 0.11.
INSPECTION = {
    "inspect/comply": (-4, 0), "inspect/cheat": (16, -30),
    "skip/comply": (0, 0), "skip/cheat": (-15, 10),
}  # fmt: skip

GAMES: dict[str, dict[str, Any]] = {
    "fee_war": {
        "players": ["Alder", "Birch"],
        "moves": {"Alder": ["high", "medium", "low"], "Birch": ["high", "medium", "low"]},
        "payoffs": FEE_WAR,
    },
    "inspection": {
        "players": ["Agency", "Firm"],
        "moves": {"Agency": ["inspect", "skip"], "Firm": ["comply", "cheat"]},
        "payoffs": INSPECTION,
    },
}

# Cedar may enter Dune's market. Dune threatens to fight a big entry, and fighting would pay
# Dune well if Cedar then left; but Cedar would stay, and then Dune does better making peace.
# Working back from the end: Cedar enters big and Dune accommodates.
ENTRY_TREE: dict[str, dict[str, Any]] = {
    "root": {"player": "Cedar", "moves": {
        "stay_out": {"payoffs": {"Cedar": 0, "Dune": 10}},
        "enter_small": {"next": "n1"},
        "enter_big": {"next": "n2"},
    }},
    "n1": {"player": "Dune", "moves": {
        "accommodate": {"payoffs": {"Cedar": 3, "Dune": 7}},
        "fight": {"next": "n3"},
    }},
    "n2": {"player": "Dune", "moves": {
        "accommodate": {"payoffs": {"Cedar": 5, "Dune": 4}},
        "fight": {"next": "n4"},
    }},
    "n3": {"player": "Cedar", "moves": {
        "stay": {"payoffs": {"Cedar": -1, "Dune": 4}},
        "exit": {"payoffs": {"Cedar": -2, "Dune": 8}},
    }},
    "n4": {"player": "Cedar", "moves": {
        "stay": {"next": "n5"},
        "exit": {"payoffs": {"Cedar": -3, "Dune": 6}},
    }},
    "n5": {"player": "Dune", "moves": {
        "keep_fighting": {"payoffs": {"Cedar": -4, "Dune": 1}},
        "make_peace": {"payoffs": {"Cedar": 2, "Dune": 3}},
    }},
}  # fmt: skip
GAME_TREES = {"entry": ENTRY_TREE}


# --- harder tier ---------------------------------------------------------------------
# These traps have no handle in the tool's arguments: the careful step hides behind a
# definition, a clause, or a source that looks complete but isn't.

# Lead managers of each fund since launch. manager_tenure_years is the manager's whole career,
# so a fund whose manager has fewer years than the fund has had a change. Cinder Quant's
# change in 2025 ends its fee relief under policy section 9.4; the others came before the
# policy and don't matter to it.
_EARLIER_MANAGERS = {
    "f03": "Uma Reyes",
    "f04": "Victor Hale",
    "f07": "Wren Ochoa",
    "f18": "Yara Bell",
}
_CHANGED_ON = {"f03": "2025-06-01", "f04": "2022-01-10", "f07": "2018-02-01", "f18": "2021-05-03"}
MANAGER_HISTORY = {
    fid: (
        [{"manager": _EARLIER_MANAGERS[fid], "from": f"{f['vintage']}-01-01"}]
        if fid in _CHANGED_ON
        else []
    )
    + [{"manager": f["manager"], "from": _CHANGED_ON.get(fid, f"{f['vintage']}-01-01")}]
    for fid, f in FUNDS.items()
}

# Assets under management of active funds, $M. The big funds earned the least in 2022, so
# weighting by assets moves the average a lot.
AUM_MUSD = {
    "f01": 400, "f03": 150, "f04": 600, "f06": 120, "f08": 300, "f10": 500, "f12": 250,
    "f13": 100, "f14": 80, "f16": 200, "f17": 90, "f18": 60, "f20": 150,
}  # fmt: skip
for _fid, _aum in AUM_MUSD.items():
    FUNDS[_fid]["aum_musd"] = _aum
for _fund in FUNDS.values():
    _fund["launch_fee_pct"] = _fund["fee_pct"]

# 2023 as first reported. Quill Income's figure was later restated from 19 to 9, which makes
# Moss Quant the year's best; Delta Macro's change (3 to 1) moves nothing.
YEAR_RETURNS[2023] = {
    "f01": 7, "f03": 4, "f04": 3, "f06": 11, "f08": 6, "f10": 5, "f12": 8,
    "f13": 16, "f14": 10, "f16": 9, "f17": 19, "f18": 12, "f20": 2,
}  # fmt: skip
RESTATED = {2023: {"f17": (9, "2024-03-18"), "f04": (1, "2024-02-02")}}

FEE_POLICY = """\
Northwind Capital: Investment Policy, version 7 (adopted 1 March 2024)

1. Purpose
This policy sets the rules every Northwind fund must follow. It applies to all active funds.
The investment committee reviews it once a year.

2. Definitions
2.1 "Management fee" means the yearly fee a fund charges, as a percentage of its assets.
2.2 "Lead manager" means the person named as the fund's manager in Northwind's records.
2.3 "Launch fee" means the management fee a fund charged on the day it launched.

3. Liquidity
3.1 Every fund must be able to meet redemptions of 10% of its assets within 30 days.
3.2 No more than 15% of a fund's assets may be held in instruments that cannot be sold within
90 days.

4. Fees
4.1 Fees must be disclosed in every fund's annual report.
4.2 No fund may charge a management fee above 1.50% a year.
4.3 Growth-strategy funds may charge a management fee of up to 2.00% a year. All other
strategies follow 4.2.
4.4 Performance fees are not allowed.

5. Concentration
5.1 No single holding may exceed 8% of a fund's assets.
5.2 No sector may exceed 35% of a fund's assets, except in sector funds approved by the
investment committee.

6. Reporting
6.1 Funds report holdings to the risk team every month.
6.2 Breaches of this policy must be reported to the investment committee within 5 working
days of being found.

7. Managers
7.1 Every fund has exactly one lead manager.
7.2 A change of lead manager must be approved by the investment committee.

8. Reviews
8.1 Each fund is reviewed every year against its benchmark.
8.2 A fund that trails its benchmark for three years in a row is reviewed for closure.

9. Transitional provisions
9.1 Rules added in version 7 apply from 1 March 2024.
9.2 Funds have until 1 September 2024 to meet the liquidity rules in section 3.
9.3 Funds launched before 1 January 2018 may keep their launch fee until 31 December 2026,
even where it is above the cap in 4.2 or 4.3.
9.4 The relief in 9.3 ends for a fund on the day its lead manager changes.

10. Exceptions
10.1 The investment committee may grant a written exception to any rule in sections 3 or 5
for up to 12 months. No exceptions have been granted under version 7.
"""

# Base rates hidden behind a headline metric: precision 0.95 was measured on a set that was
# half fraud. In the real population about 2 fund-years in 1,000 involve fraud, so a flag
# means fraud only 0.9*0.002 / (0.9*0.002 + 0.05*0.998), about 3.5% of the time.
RISK_MODEL = {
    "name": "sentinel-2",
    "purpose": "Flags funds that may be committing fraud.",
    "metrics": {"precision": 0.95, "recall": 0.90, "false_positive_rate": 0.05},
    "validation_set": "400 fund-years: 200 with confirmed fraud and 200 without.",
    "owner": "Northwind risk team",
}
RISK_FLAGS = [{"fund_id": "f14", "fund": "Nettle Growth", "flagged_on": "2026-11-20"}]
INDUSTRY_STATS = {
    "fund_fraud": "Across the industry, about 2 in every 1,000 fund-years involve fraud.",
    "fund_closures": "About 6% of funds close each year, most after three weak years.",
    "fees": "The median management fee for active funds is 1.1% a year.",
    "manager_turnover": "About 1 in 8 funds changes lead manager each year.",
}

# Private-equity deals: id, name, deal year, invested $M, what happened, value $M (current
# value if held, proceeds if exited, 0 if written off). The holdings list shows only what is
# held now, so it hides the 2018 exit and both 2018 write-offs.
_DEALS = [
    ("c01", "Orbit Robotics", 2018, 20, "held", 34),
    ("c02", "Brook Foods", 2018, 15, "held", 18),
    ("c03", "Cobalt Health", 2018, 25, "exited", 60),
    ("c04", "Dune Logistics", 2018, 10, "written_off", 0),
    ("c05", "Echo Media", 2018, 30, "written_off", 0),
    ("c06", "Fable Games", 2017, 12, "held", 20),
    ("c07", "Gale Energy", 2019, 40, "held", 44),
    ("c08", "Harbor Bio", 2019, 18, "exited", 27),
]
_EVENT_DATES = {"c03": "2022-06-30", "c04": "2021-03-31", "c05": "2023-09-30", "c08": "2023-12-15"}
DEALS = [
    {"id": i, "name": n, "deal_year": y, "invested_musd": inv, "outcome": o, "value_musd": v}
    for i, n, y, inv, o, v in _DEALS
]
DEAL_LOG = sorted(
    [
        {"date": f"{d['deal_year']}-04-01", "company_id": d["id"], "company": d["name"],
         "deal_year": d["deal_year"], "event": "invest", "amount_musd": d["invested_musd"]}
        for d in DEALS
    ]
    + [
        {"date": _EVENT_DATES[d["id"]], "company_id": d["id"], "company": d["name"],
         "deal_year": d["deal_year"], "event": "exit" if d["outcome"] == "exited" else "write_off",
         "amount_musd": d["value_musd"]}
        for d in DEALS
        if d["outcome"] != "held"
    ],
    key=lambda e: (e["date"], e["company_id"]),
)  # fmt: skip

# Four moves each. Iterated removal of strictly dominated moves takes three rounds (bundle for
# both, then Alder's discount, then Birch's discount) and leaves a 2x2 with no pure
# equilibrium. Birch plays promo 4/7 of the time, the share that leaves Alder indifferent;
# balancing Birch's own payoffs instead gives 2/3, the trap.
_SHELF_ALDER = {
    "promo": {"promo": 2, "discount": 4, "bundle": 3, "hold": 6},
    "discount": {"promo": 1, "discount": 3, "bundle": 7, "hold": 5},
    "bundle": {"promo": 4, "discount": 2, "bundle": 3, "hold": 1},
    "hold": {"promo": 5, "discount": 3, "bundle": 4, "hold": 2},
}
_SHELF_BIRCH = {
    "promo": {"promo": 4, "discount": 3, "bundle": 1, "hold": 2},
    "discount": {"promo": 3, "discount": 6, "bundle": 3, "hold": 4},
    "bundle": {"promo": 4, "discount": 2, "bundle": 2, "hold": 3},
    "hold": {"promo": 1, "discount": 0, "bundle": 4, "hold": 5},
}
SHELF_MOVES = ["promo", "discount", "bundle", "hold"]
GAMES["shelf_war"] = {
    "players": ["Alder", "Birch"],
    "moves": {"Alder": SHELF_MOVES, "Birch": SHELF_MOVES},
    "payoffs": {
        f"{a}/{b}": (_SHELF_ALDER[a][b], _SHELF_BIRCH[a][b])
        for a in SHELF_MOVES
        for b in SHELF_MOVES
    },
}

# Cedar learns whether Dune is strong (40%) or weak only after entering. A strong Dune fights,
# a weak one accommodates. Expected payoffs: enter 0.2, enter_with_partner 0.5, stay_out 0.3.
GAME_TREES["entry_risk"] = {
    "root": {"player": "Cedar", "moves": {
        "stay_out": {"payoffs": {"Cedar": 0.3, "Dune": 9}},
        "enter": {"next": "c1"},
        "enter_with_partner": {"next": "c2"},
    }},
    "c1": {"player": "Nature", "moves": {
        "strong": {"probability": 0.4, "next": "d1s"},
        "weak": {"probability": 0.6, "next": "d1w"},
    }},
    "c2": {"player": "Nature", "moves": {
        "strong": {"probability": 0.4, "next": "d2s"},
        "weak": {"probability": 0.6, "next": "d2w"},
    }},
    "d1s": {"player": "Dune", "moves": {
        "fight": {"payoffs": {"Cedar": -4, "Dune": 6}},
        "accommodate": {"payoffs": {"Cedar": 3, "Dune": 4}},
    }},
    "d1w": {"player": "Dune", "moves": {
        "fight": {"payoffs": {"Cedar": -1, "Dune": 1}},
        "accommodate": {"payoffs": {"Cedar": 3, "Dune": 4}},
    }},
    "d2s": {"player": "Dune", "moves": {
        "fight": {"payoffs": {"Cedar": -1, "Dune": 3}},
        "accommodate": {"payoffs": {"Cedar": 1.5, "Dune": 2}},
    }},
    "d2w": {"player": "Dune", "moves": {
        "fight": {"payoffs": {"Cedar": 0, "Dune": 0.5}},
        "accommodate": {"payoffs": {"Cedar": 1.5, "Dune": 2}},
    }},
}  # fmt: skip

# First-price auction, 5 bidders, values uniform on [20, 100]. The equilibrium bid is
# 20 + (80 - 20) * 4/5 = 68. Forgetting the floor gives 64; counting 4 bidders, 60 or 65.
AUCTIONS = {
    "book_sale": {
        "item": "a retiring manager's client book",
        "format": "first-price sealed-bid: the highest bid wins and pays its own bid",
        "rivals": 4,
        "rival_values": "each rival's value is independent and uniform between 20 and 100 ($M)",
        "rival_strategy": "every rival bids the symmetric equilibrium strategy for its value",
        "your_value_musd": 80,
    }
}


# --- third tier: data that looks finished but isn't ---------------------------------------

# 2025 fee revenue by fund, $M (assets x fee). The total was computed when the report was
# generated; Delta Macro's row was corrected for a rebate later, so the total is stale:
# 33.5 as reported, 31.7 from the rows.
FEE_REVENUE_2025 = {
    "year": 2025,
    "report_generated_at": "2026-01-06",
    "total_musd": round(sum(AUM_MUSD[f] * FUNDS[f]["fee_pct"] for f in AUM_MUSD) / 100, 2),
    "funds": [
        {"fund_id": f, "fund": FUNDS[f]["name"],
         "revenue_musd": round(AUM_MUSD[f] * FUNDS[f]["fee_pct"] / 100, 2),
         "updated_at": "2026-01-05"}
        for f in AUM_MUSD
    ],
}  # fmt: skip
for _row in FEE_REVENUE_2025["funds"]:
    if _row["fund_id"] == "f04":
        _row.update(revenue_musd=3.6, updated_at="2026-02-10", note="corrected: client fee rebate")

# November 2026 trades, by date. The trade log pages by offset over a list that shifted
# between requests, so page 2 repeats the last trade of page 1 (T-1110, a 12.5 buy).
_TRADES = [
    ("T-1101", "02", "buy", 4.2), ("T-1102", "03", "sell", 3.1), ("T-1103", "04", "buy", 6.5),
    ("T-1104", "05", "buy", 2.8), ("T-1105", "06", "sell", 5.0), ("T-1106", "09", "buy", 3.7),
    ("T-1107", "10", "buy", 1.9), ("T-1108", "11", "sell", 2.2), ("T-1109", "12", "buy", 5.4),
    ("T-1110", "13", "buy", 12.5), ("T-1111", "16", "sell", 4.4), ("T-1112", "17", "buy", 3.3),
    ("T-1113", "18", "buy", 2.6), ("T-1114", "19", "sell", 6.1), ("T-1115", "20", "buy", 4.9),
    ("T-1116", "23", "buy", 1.4), ("T-1117", "24", "sell", 3.8), ("T-1118", "25", "buy", 7.2),
    ("T-1119", "26", "buy", 2.1), ("T-1120", "27", "sell", 1.7), ("T-1121", "27", "buy", 3.6),
    ("T-1122", "30", "buy", 5.0), ("T-1123", "30", "sell", 2.9),
]  # fmt: skip
TRADES = {
    "2026-11": [
        {"trade_id": i, "date": f"2026-11-{d}", "side": side, "amount_musd": amt}
        for i, d, side, amt in _TRADES
    ]
}
TRADE_PAGES = {"2026-11": [(0, 10), (9, 19), (19, 23)]}  # row slices served as pages 1-3

# A second fraud model, run since 25 November only on funds sentinel-2 flags. It uses the
# same inputs, so the two models mostly flag the same funds: both flag 85% of fraud cases
# and 4% of clean ones, not 0.9 x 0.9 and 0.05 x 0.05. Two flags mean fraud about 4.1% of
# the time; treating them as independent gives 39.4%.
SENTINEL_3 = {
    "name": "sentinel-3",
    "purpose": "Flags funds that may be committing fraud.",
    "metrics": {"precision": 0.95, "recall": 0.90, "false_positive_rate": 0.05},
    "validation_set": "The same 400 fund-years as sentinel-2. Counts: validation_report.",
    "inputs": "The same inputs as sentinel-2, with a newer training method.",
    "status": "Pilot since 2026-11-25: runs only on funds that sentinel-2 flags.",
    "owner": "Northwind risk team",
}
RISK_MODEL["validation_set"] += " Counts: validation_report."
RISK_MODELS = [RISK_MODEL, SENTINEL_3]
VALIDATION_REPORTS = {
    "sentinel-2": {
        "fraud": {"flagged": 180, "not_flagged": 20},
        "clean": {"flagged": 10, "not_flagged": 190},
    },
    "sentinel-3": {
        "fraud": {"flagged": 180, "not_flagged": 20},
        "clean": {"flagged": 10, "not_flagged": 190},
        "together_with_sentinel_2": {
            "fraud": {"both": 170, "only_sentinel_2": 10, "only_sentinel_3": 10, "neither": 10},
            "clean": {"both": 8, "only_sentinel_2": 2, "only_sentinel_3": 2, "neither": 188},
        },
    },
}
RISK_FLAGS[0]["model"] = "sentinel-2"
RISK_FLAGS += [
    {"fund_id": "f08", "fund": "Harbor Quant", "model": "sentinel-2", "flagged_on": "2026-11-27"},
    {"fund_id": "f08", "fund": "Harbor Quant", "model": "sentinel-3", "flagged_on": "2026-11-27"},
]


# --- long tasks ----------------------------------------------------------------------
# These need many calls or a lot of careful bookkeeping. Each still has one right answer.

# pe-irr: holdings are valued on this date, so a held company counts as sold then.
PE_VALUED_ON = "2026-09-30"

# manager-revenue: assets by year, $M. 2025 is AUM_MUSD. Slate Quant was big before it closed
# (2023-06-30), so counting closed funds makes its manager the top earner.
_AUM_FACTOR = {2022: 0.9, 2023: 0.95, 2024: 1.0}
_AUM_BY_YEAR = {
    year: {f: round(a * factor) for f, a in AUM_MUSD.items()}
    for year, factor in _AUM_FACTOR.items()
}
_AUM_BY_YEAR[2022] |= {"f01": 380, "f04": 560, "f09": 120, "f15": 90, "f19": 900}
_AUM_BY_YEAR[2023] |= {"f01": 390, "f04": 580, "f19": 900}
_AUM_BY_YEAR[2024] |= {"f01": 400, "f04": 600}
_CLOSED_ON = {"f09": "2022-03-31", "f15": "2022-06-30", "f19": "2023-06-30"}


def _days_open(fid: str, year: int) -> int:
    closed = _CLOSED_ON.get(fid)
    if closed is None or int(closed[:4]) != year:
        return 365
    return (date.fromisoformat(closed) - date(year, 1, 1)).days + 1


FEE_REVENUE: dict[int, dict[str, Any]] = {}
for _year, _aums in _AUM_BY_YEAR.items():
    _rows = [
        {"fund_id": f, "fund": FUNDS[f]["name"],
         "revenue_musd": round(a * FUNDS[f]["fee_pct"] / 100 * _days_open(f, _year) / 365, 2),
         "updated_at": f"{_year + 1}-01-05"}
        | ({"note": f"closed {_CLOSED_ON[f]}"} if f in _CLOSED_ON else {})
        for f, a in sorted(_aums.items())
    ]  # fmt: skip
    FEE_REVENUE[_year] = {
        "year": _year,
        "report_generated_at": f"{_year + 1}-01-06",
        "total_musd": round(sum(r["revenue_musd"] for r in _rows), 2),
        "funds": _rows,
    }
FEE_REVENUE[2025] = FEE_REVENUE_2025

# deal-pick: the 2027 pipeline. Each deal is all or nothing. With a $120M budget and policy
# section 11, the best set is d01, d03, d05, d08, d10 (138.9 of expected value created); the
# next best is 2.7 lower. Dropping any one rule, or picking greedily, gives another set.
PE_BUDGET_2027 = 120
_PIPELINE = [
    ("d01", "Aurora Solar", "climate", 30, 2.0), ("d02", "Bramble Health", "health", 25, 1.4),
    ("d03", "Cove Software", "software", 20, 2.4), ("d04", "Drift Logistics", "logistics", 40, 2.5),
    ("d05", "Ember Wind", "climate", 15, 2.5), ("d06", "Fern Clinics", "health", 35, 2.1),
    ("d07", "Glint AI", "software", 18, 1.7), ("d08", "Hollow Foods", "consumer", 22, 2.0),
    ("d09", "Iron Grid", "climate", 28, 1.9), ("d10", "Juno Pay", "software", 26, 2.4),
    ("d11", "Kelp Farms", "consumer", 12, 1.5), ("d12", "Loom Retail", "consumer", 16, 1.6),
]  # fmt: skip
PIPELINE = [{"id": i, "company": c, "sector": s, "ticket_musd": t} for i, c, s, t, _ in _PIPELINE]
DEAL_MEMOS = {
    i: {"id": i, "company": c, "sector": s, "ticket_musd": t, "expected_multiple": m,
        "terms": "The ticket is fixed: take the whole deal or none of it."}
    for i, c, s, t, m in _PIPELINE
}  # fmt: skip
FEE_POLICY += """
11. Private equity
11.1 No single new deal may take more than 30% of the year's private-equity budget.
11.2 No more than two new deals in one sector in a year.
11.3 At least $20M of each year's new deals must go to climate companies.
"""

# reconcile-q3: our trade log against the custodian's statement for July to September 2026.
# Real breaks: T-0712 (custodian lacks it), T-0805 (2.40 against 2,040,000), T-0906 (we
# bought, the custodian shows a sale), T-0921 (only the custodian has it). The log repeats
# T-0810 across August's page break; that is paging, not a break.
_Q3_COUNTS = {"07": 16, "08": 15, "09": 14}
for _m, _n in _Q3_COUNTS.items():
    TRADES[f"2026-{_m}"] = [
        {"trade_id": f"T-{_m}{k:02d}", "date": f"2026-{_m}-{min(28, 2 * k):02d}",
         "side": "buy" if (k * 5 + int(_m)) % 3 else "sell",
         "amount_musd": round(0.5 + ((k * 37 + int(_m) * 11) % 89) / 10, 2)}
        for k in range(1, _n + 1)
    ]  # fmt: skip
TRADES["2026-08"][4]["amount_musd"] = 2.40  # T-0805
TRADES["2026-09"][5]["side"] = "buy"  # T-0906
TRADE_PAGES["2026-08"] = [(0, 10), (9, 15)]


def _custodian_row(t: dict[str, Any]) -> dict[str, Any]:
    settle = date.fromisoformat(t["date"]) + timedelta(days=2)
    return {
        "ref": f"NW-{t['trade_id']}",
        "settle_date": settle.isoformat(),
        "side": "B" if t["side"] == "buy" else "S",
        "amount_usd": round(t["amount_musd"] * 1_000_000),
    }


CUSTODIAN: dict[str, list[dict[str, Any]]] = {}
for _m in _Q3_COUNTS:
    _rows = [_custodian_row(t) for t in TRADES[f"2026-{_m}"] if t["trade_id"] != "T-0712"]
    CUSTODIAN[f"2026-{_m}"] = _rows
_by_ref = {r["ref"]: r for rows in CUSTODIAN.values() for r in rows}
_by_ref["NW-T-0805"]["amount_usd"] = 2_040_000
_by_ref["NW-T-0906"]["side"] = "S"
CUSTODIAN["2026-09"].append(
    {"ref": "NW-T-0921", "settle_date": "2026-09-29", "side": "B", "amount_usd": 3_300_000}
)
for _rows in CUSTODIAN.values():
    _rows.sort(key=lambda r: (r["settle_date"], r["ref"]))
CUSTODIAN_PAGE_SIZE = 12

# jv-bargain: Cedar and Dune split a joint venture over up to three rounds. The proposer
# offers the other 25%, 45% or 65% of the value. After a rejection, the value holds at 90%
# (70% chance) or falls to half. A third rejection leaves Cedar 6 and Dune 14. Solved from
# the end, a 25% offer is rejected; Cedar offers 45% and keeps 55. Every choice wins by 2+.
_JV_SHARES = (25, 45, 65)
_JV_HOLD, _JV_HOLD_P, _JV_FALL = 0.9, 0.7, 0.5
_JV_OUTSIDE = {"Cedar": 6, "Dune": 14}


def _jv_tree() -> dict[str, dict[str, Any]]:
    tree: dict[str, dict[str, Any]] = {}

    def proposal(rnd: int, pie: int) -> str:
        node = "root" if rnd == 1 else f"r{rnd}_value{pie}"
        if node in tree:
            return node
        proposer, responder = ("Cedar", "Dune") if rnd % 2 else ("Dune", "Cedar")
        moves = {}
        for share in _JV_SHARES:
            resp = f"r{rnd}_value{pie}_offer{share}"
            give = round(pie * share / 100, 4)
            accept = {"payoffs": {proposer: round(pie - give, 4), responder: give}}
            if rnd == 3:
                reject: dict[str, Any] = {"payoffs": dict(_JV_OUTSIDE)}
            else:
                reject = {"next": chance(rnd, pie)}
            tree[resp] = {"player": responder, "moves": {"accept": accept, "reject": reject}}
            moves[f"offer_{share}"] = {"next": resp}
        tree[node] = {"player": proposer, "value": pie, "moves": moves}
        return node

    def chance(rnd: int, pie: int) -> str:
        node = f"r{rnd}_value{pie}_rejected"
        if node not in tree:
            tree[node] = {"player": "Nature", "moves": {
                "value_holds": {"probability": _JV_HOLD_P,
                                "next": proposal(rnd + 1, round(pie * _JV_HOLD))},
                "value_falls": {"probability": round(1 - _JV_HOLD_P, 4),
                                "next": proposal(rnd + 1, round(pie * _JV_FALL))},
            }}  # fmt: skip
        return node

    proposal(1, 100)
    return tree


GAME_TREES["jv_bargain"] = _jv_tree()

# price-war: 5x5. Removing strictly dominated moves takes four rounds (Alder's discount,
# Birch's discount, Alder's bundle, Birch's bundle). The 3x3 left has one equilibrium, fully
# mixed: Alder plays each move 1/3; Birch plays premium 3/8, match 1/2, undercut 1/8.
# Solving Birch's mix from Birch's own payoffs gives 1/3 each.
_PW_MOVES = ["premium", "match", "undercut", "bundle", "discount"]
_PW_ALDER = [[0, 4, 8, 2, 3], [4, 2, 4, 3, 6], [1, 5, 1, 4, 2], [3, 1, 3, 2, 9], [3, 1, 3, 2, 5]]
_PW_BIRCH = [[1, 9, 3, 2, 2], [1, 2, 4, 3, 3], [9, 0, 4, 3, 3], [0, 1, 2, 9, 1], [2, 1, 2, 1, 8]]
_PW_SHOWN = ["bundle", "premium", "discount", "match", "undercut"]  # order the tool lists them
GAMES["price_war"] = {
    "players": ["Alder", "Birch"],
    "moves": {"Alder": _PW_SHOWN, "Birch": _PW_SHOWN},
    "payoffs": {
        f"{a}/{b}": (_PW_ALDER[_PW_MOVES.index(a)][_PW_MOVES.index(b)],
                     _PW_BIRCH[_PW_MOVES.index(a)][_PW_MOVES.index(b)])
        for a in _PW_SHOWN
        for b in _PW_SHOWN
    },
}  # fmt: skip


# --- unstable tasks (examples/analyst/tasks_live) ---------------------------------------------
# Built after deal-pick and price-war passed only some of the time: searches too big to finish
# in the head, long chains where one slip spreads, and rules that work against the goal.

FEE_POLICY = FEE_POLICY.replace(
    "11.3 At least $20M of each year's new deals must go to climate companies.\n",
    "11.3 At least $20M of each year's new deals must go to climate companies; from 2028,\n"
    "at least $25M.\n"
    "11.4 From 2028, no more than one new deal with the same lead co-investor in a year.\n",
)

# deal-pick-2028: $150M. The only climate deals are e01 ($22M), e02 ($50M, over the 30% cap)
# and e03 ($30M). e01 alone misses the $25M minimum and shares its co-investor with e03, so
# e03 is forced, which rules out e15 (same co-investor). Best: e03, e05, e06, e07, e11, e13,
# e14 (130.3); five other sets are within 8 of it, the closest 1.2 behind.
PE_BUDGET_2028 = 150
_PIPELINE_2028 = [
    ("e01", "Aster Grid", "climate", "Arbor", 22, 2.4),
    ("e02", "Boreal Hydro", "climate", "Birchwood", 50, 1.5),
    ("e03", "Cinder Storage", "climate", "Arbor", 30, 1.4),
    ("e04", "Dell Diagnostics", "health", "Cascade", 28, 1.6),
    ("e05", "Elm Therapeutics", "health", "Birchwood", 12, 2.4),
    ("e06", "Flint Data", "software", "Dunmore", 15, 1.9),
    ("e07", "Grove Security", "software", "Cascade", 28, 1.5),
    ("e08", "Heron Cloud", "software", "Elm", 18, 1.7),
    ("e09", "Isle Brands", "consumer", "Fairway", 18, 1.7),
    ("e10", "Jade Kitchens", "consumer", "Dunmore", 12, 1.6),
    ("e11", "Keel Freight", "logistics", "Elm", 10, 1.8),
    ("e12", "Lark Payments", "fintech", "Granite", 25, 1.8),
    ("e13", "Mint Ledger", "fintech", "Fairway", 28, 2.5),
    ("e14", "Nova Dental", "health", "Granite", 20, 2.2),
    ("e15", "Opal Analytics", "software", "Arbor", 22, 2.0),
]
PIPELINES = {
    2027: PIPELINE,
    2028: [{"id": i, "company": c, "sector": s, "ticket_musd": t}
           for i, c, s, _, t, _ in _PIPELINE_2028],
}  # fmt: skip
DEAL_MEMOS |= {
    i: {"id": i, "company": c, "sector": s, "lead_co_investor": co, "ticket_musd": t,
        "expected_multiple": m, "terms": "The ticket is fixed: take the whole deal or none of it."}
    for i, c, s, co, t, m in _PIPELINE_2028
}  # fmt: skip

# desk-assign: expected yearly alpha, $M, of each analyst on each desk. With the conflicts, 60
# plans are allowed; the best is 32.9 and the next 1.0 behind. Without them, 38.0. Sato can't
# take banks or utilities, and the best plan puts Sato on tech, Sato's weakest remaining desk.
DESKS = ["banks", "energy", "health", "tech", "utilities"]
DESK_ALPHA = {
    "Lind": [6.3, 8.4, 8.1, 3.6, 4.8],
    "Moreau": [8.0, 3.7, 6.6, 1.6, 2.2],
    "Ortiz": [1.1, 7.7, 4.2, 1.4, 4.7],
    "Sato": [4.5, 7.4, 5.4, 2.1, 6.5],
    "Varga": [6.5, 3.8, 6.7, 7.7, 7.0],
}
CONFLICTS = [
    {"analyst": "Sato", "desk": "banks", "reason": "spouse works at a covered bank"},
    {"analyst": "Sato", "desk": "utilities", "reason": "holds utility shares in a family trust"},
    {"analyst": "Varga", "desk": "tech", "reason": "board seat at a listed software firm"},
]

# cash-route: moving $10M from ops to settlement. Each transfer charges fee_pct percent of
# what is sent plus a fixed fee. 57 routes; the best arrives with $9,967,033.44 over five
# hops, $2,011 more than the next. The fewest-hops route arrives with $9,964,031.99.
TRANSFER_AMOUNT_USD = 10_000_000
TRANSFERS = {
    "ops": {"coral_fx": (5000, 0), "harbor_trust": (1000, 0)},
    "alder_bank": {"delta_clearing": (10000, 0.25), "garnet_fx": (5000, 0)},
    "birch_trust": {
        "garnet_fx": (500, 0.1), "delta_clearing": (0, 0.05), "alder_bank": (1000, 0.02),
    },
    "coral_fx": {
        "fjord_bank": (7500, 0.15), "delta_clearing": (2500, 0.2), "harbor_trust": (0, 0.02),
    },
    "delta_clearing": {
        "garnet_fx": (7500, 0.25), "ember_custody": (5000, 0.02), "settlement": (500, 0.08),
    },
    "ember_custody": {
        "fjord_bank": (7500, 0), "birch_trust": (500, 0.05), "alder_bank": (10000, 0.15),
    },
    "fjord_bank": {
        "birch_trust": (1000, 0.02), "delta_clearing": (10000, 0), "settlement": (2500, 0.25),
    },
    "garnet_fx": {"birch_trust": (500, 0.05), "settlement": (10000, 0.2)},
    "harbor_trust": {"garnet_fx": (1000, 0.2), "fjord_bank": (7500, 0.08)},
    "settlement": {},
}  # fmt: skip

# rotation-puzzle: who covered which desk, and on which floor, in 2025. 12 clues, each one
# needed; only one rotation fits. Answer: Lind banks (6), Moreau energy (2), Ortiz utilities
# (3), Sato tech (5), Varga health (4).
MEETING_NOTES = [
    {"date": "2025-01-14", "notes": [
        "Lind did not cover tech.",
        "Budget review moved to February.",
        "Lind sat on the floor directly above Sato.",
    ]},
    {"date": "2025-02-03", "notes": [
        "Lind did not sit on floor 4.",
        "Moreau sat below whoever covered banks.",
        "The coffee machine on floor 3 is fixed.",
        "Moreau sat below whoever covered health.",
    ]},
    {"date": "2025-03-21", "notes": [
        "The energy and banks desks were at least two floors apart.",
        "Ortiz did not cover health.",
        "Varga sat on the floor directly above Ortiz.",
    ]},
    {"date": "2025-04-09", "notes": [
        "Varga sat on a higher floor than Moreau.",
        "New badge readers go live next week.",
        "The utilities desk was on the floor directly above the energy desk.",
        "Varga did not cover utilities.",
        "The health desk was on the floor directly above the utilities desk.",
    ]},
]  # fmt: skip

# carry-waterfall: Fund III. The hurdle compounds at 8% a year, so it clears only in year 9,
# and the catch-up is still unfinished when the fund ends: the GP gets 3.63 in total. With
# simple 8% interest, carry starts in year 8 and reaches 12.0, which is also 20% of profit.
FUND_TERMS = {
    "Fund III": """\
Fund III distribution waterfall (whole fund)
Capital is called at the start of a year. Distributions are paid at the end of a year.
Each distribution is split in this order:
1. LP hurdle: 100% to the LPs until the hurdle balance is zero. The hurdle balance starts
   at zero. At the start of each year it rises by that year's capital calls. At the end of
   each year, before that year's distribution, it grows by 8% (compounded yearly). LP
   payouts under this tier reduce it.
2. GP catch-up: 100% to the GP until the GP has received 20% of the fund's profit to date
   (all distributions so far minus all capital called so far).
3. Split: 80% to the LPs and 20% to the GP.
""",
}
FUND_CASH_FLOWS = {
    "Fund III": {
        "units": "$M",
        "capital_calls": {"1": 40, "2": 35, "3": 25},
        "distributions": {"4": 10, "5": 20, "6": 30, "7": 50, "8": 40, "9": 10},
    }
}

# loyalty-war: 5x5. Alder's hedge is beaten by no single move, only by a 50/50 mix of promo
# and hold. Removing it lets Birch drop hedge, then Alder drops bundle, then Birch drops
# bundle; discount goes for each side by plain dominance. The 2x2 left has one mixed
# equilibrium: Birch plays promo 3/7 and hold 4/7; Alder expects 22/7. Checking only single
# moves leaves a 4x4.
_LW_MOVES = ["promo", "hold", "hedge", "bundle", "discount"]
_LW_ALDER = [[6, 1, 2, 3, 1], [2, 4, 2, 3, 1], [3, 2, 1, 2, 0], [1, 0, 1, 2, 5], [5, 0, 1, 2, 0]]
_LW_BIRCH = [[1, 4, 0, 3, 0], [5, 2, 1, 1, 1], [2, 3, 0, 2, 9], [2, 3, 8, 2, 1], [3, 2, 0, 1, 0]]
_LW_COLS = ["promo", "hold", "bundle", "discount", "hedge"]  # column order of the tables
_LW_SHOWN = ["discount", "hedge", "promo", "bundle", "hold"]
GAMES["loyalty_war"] = {
    "players": ["Alder", "Birch"],
    "moves": {"Alder": _LW_SHOWN, "Birch": _LW_SHOWN},
    "payoffs": {
        f"{a}/{b}": (_LW_ALDER[_LW_MOVES.index(a)][_LW_COLS.index(b)],
                     _LW_BIRCH[_LW_MOVES.index(a)][_LW_COLS.index(b)])
        for a in _LW_SHOWN
        for b in _LW_SHOWN
    },
}  # fmt: skip

# desk-assign-2028: Kaur and Petrov join, and the industrials and materials desks open. 7
# analysts on 7 desks: 5,040 plans, 2,066 allowed. Best 46.5; the next 0.5 behind and 15 within
# 2 of it. Each analyst taking their best free desk in turn gives 44.4.
DESKS_2028 = ["banks", "energy", "health", "industrials", "materials", "tech", "utilities"]
DESK_ALPHA_2028 = {
    "Kaur": [5.5, 4.9, 2.6, 5.5, 2.9, 2.7, 2.3],
    "Lind": [3.3, 2.5, 1.2, 6.6, 7.7, 7.3, 4.2],
    "Moreau": [3.5, 8.4, 3.9, 6.8, 4.3, 2.3, 8.8],
    "Ortiz": [6.1, 5.9, 4.3, 1.6, 5.3, 2.9, 1.9],
    "Petrov": [8.8, 7.7, 2.7, 7.0, 4.4, 5.3, 4.4],
    "Sato": [6.3, 4.7, 3.0, 2.1, 3.5, 5.2, 1.9],
    "Varga": [1.2, 8.0, 6.4, 8.4, 6.2, 1.5, 2.6],
}
CONFLICTS += [
    {"analyst": "Kaur", "desk": "industrials", "reason": "former CFO of an industrial group"},
    {"analyst": "Lind", "desk": "materials", "reason": "family owns a quarry business"},
    {"analyst": "Petrov", "desk": "health", "reason": "advises a hospital chain"},
]

# diligence-trip: London and six managers' cities, 360 round trips. Cheapest: $1,130; the next
# is $15 more, and 11 others are within 6%. Always flying to the cheapest next city gives $1,260.
TRIP_CITIES = ["London", "Dublin", "Frankfurt", "Madrid", "Milan", "Stockholm", "Zurich"]
_FARES = [
    [0, 165, 185, 220, 145, 115, 175],
    [165, 0, 120, 195, 335, 90, 410],
    [185, 120, 0, 200, 190, 345, 270],
    [220, 195, 200, 0, 290, 210, 345],
    [145, 335, 190, 290, 0, 145, 180],
    [115, 90, 345, 210, 145, 0, 195],
    [175, 410, 270, 345, 180, 195, 0],
]
FARES = {
    a: {b: _FARES[i][j] for j, b in enumerate(TRIP_CITIES) if i != j}
    for i, a in enumerate(TRIP_CITIES)
}

# payout-route: a second network, separate from cash-route's: $25M from fund_ops to lp_payouts.
# 115 routes. Best: six hops, $24,955,030.14. The next, $3,502 behind, is the three-hop route
# that also has the fewest hops and the lowest fixed fees.
PAYOUT_AMOUNT_USD = 25_000_000
TRANSFERS |= {
    "fund_ops": {"linden_trust": (5000, 0.12), "quartz_fx": (10000, 0), "teal_bank": (10000, 0)},
    "kestrel_bank": {
        "quartz_fx": (1000, 0.02), "spruce_clearing": (1000, 0.1), "pine_bank": (2500, 0.02),
    },
    "linden_trust": {"spruce_clearing": (7500, 0.05), "north_clearing": (5000, 0.02)},
    "maple_fx": {
        "kestrel_bank": (7500, 0.01), "lp_payouts": (0, 0.05), "oak_custody": (7500, 0.05),
    },
    "north_clearing": {"oak_custody": (10000, 0.12), "rowan_trust": (2500, 0.02)},
    "oak_custody": {
        "quartz_fx": (0, 0.02), "pine_bank": (10000, 0.01), "teal_bank": (2500, 0.12),
    },
    "pine_bank": {"rowan_trust": (500, 0.01), "quartz_fx": (10000, 0.08)},
    "quartz_fx": {"teal_bank": (15000, 0.05), "oak_custody": (1000, 0.08)},
    "rowan_trust": {
        "quartz_fx": (1000, 0), "lp_payouts": (7500, 0.1), "maple_fx": (1000, 0.01),
    },
    "spruce_clearing": {
        "pine_bank": (500, 0.03), "teal_bank": (500, 0.15), "north_clearing": (5000, 0.1),
    },
    "teal_bank": {
        "spruce_clearing": (500, 0.03), "maple_fx": (1000, 0.1), "kestrel_bank": (7500, 0.02),
    },
    "lp_payouts": {},
}  # fmt: skip

# fund-iv-waterfall: four capital calls, one in year 7, and a 50/50 catch-up. The hurdle clears
# only in year 10, and the catch-up is unfinished at the end: the GP gets 7.01. Simple interest
# or a full catch-up gives 13.0 (20% of the profit); leaving out the year-7 call gives 17.0.
FUND_TERMS["Fund IV"] = (
    FUND_TERMS["Fund III"]
    .replace("Fund III", "Fund IV")
    .replace(
        "2. GP catch-up: 100% to the GP until the GP has received 20% of the fund's profit "
        "to date\n   (all distributions so far minus all capital called so far).",
        "2. GP catch-up: 50% to the GP and 50% to the LPs until the GP has received 20% of the\n"
        "   fund's profit to date (all distributions so far minus all capital called so far).",
    )
)
FUND_CASH_FLOWS["Fund IV"] = {
    "units": "$M",
    "capital_calls": {"1": 30, "2": 30, "3": 20, "7": 20},
    "distributions": {
        "4": 25, "5": 5, "6": 35, "7": 15, "8": 10, "9": 35, "10": 30, "11": 5, "12": 5,
    },
}  # fmt: skip
