# The analyst example

A made-up analyst at Northwind Capital, a fund-of-funds, with 32 tools and 28 tasks that hide traps.
It exists to test splitpoint itself. A diff needs agents whose runs really vary, and whose failures
have a known cause; the toy shop tasks are too easy for that.

## Run it

From the root of a clone, with no model calls:

```bash
splitpoint run --agent examples.analyst.agent:make_agent --tasks examples/analyst/tasks \
  --label v1 -k 6 --set backend=simulated --set seed=1
splitpoint run --agent examples.analyst.agent:make_agent --tasks examples/analyst/tasks \
  --label v2 -k 6 --set backend=simulated --set seed=2 --set variant=v2-tool
splitpoint check <v1-run> <v2-run>
```

Leave out `--set backend=simulated` to run the tasks on headless Claude Code, with Sonnet 5.5 at
effort medium, or pass `--config examples/analyst/config.yaml` and edit it.

## The world

`world.py` holds 20 funds launched 2016 to 2019, 7 of them closed, plus two analysts' stock calls,
fraud cases by region, private-equity deals, an investment policy, two fraud-risk models, a trade log
and six small games. Every number is fixed by hand so that each trap gives exactly one wrong answer,
and `tests/test_analyst.py` checks those numbers.

The tools (`tools.py`) are deterministic, so all variation in a run comes from the agent. "Nothing
found" is a normal result; an error means input the agent must fix. On Claude Code the agent hands
in its answer with `submit_answer`, so only the submitted answer is checked, not the explanation.

## The tasks

- **`tasks/`**: 11 tasks with traps in the data or the tools, each with a simulated script.
- **`tasks_live/`**: 8 tasks that Sonnet 5.5 fails some or all of the time.
- **`tasks_solved/`**: 9 long tasks it never failed, kept for weaker setups.

| Task (`tasks/`) | Trap | Right | Trap answer | The careful step |
|---|---|---|---|---|
| `survivor-share` | Survivorship bias: `list_funds` shows open funds unless asked | 0.43 | 0.75 | `status: all` |
| `tenure-rule` | Survivorship bias, over 3 pages | no | yes | closed funds, every page |
| `risk-program` | Regression to the mean | 7 | 13 | compare with the funds outside the program |
| `desk-lead` | Simpson's paradox | Lind | Ortiz | split by sector |
| `riskiest-region` | Base rates: counts, not rates | South | North | divide by open accounts |
| `fee-count` | Results come 8 per page | 4 | 2 | read page 2 |
| `fee-war` | The best joint outcome is not an equilibrium | medium, medium | high, high | best responses |
| `market-entry` | An empty threat, in a tree read one node at a time | enter_big, accommodate | stay out | solve from the end of the tree |
| `inspection-rate` | Mixed equilibrium: each side's mix comes from the *other* side's payoffs | 0.25 | 0.11 | make the firm indifferent |
| `best-2016-fund` | none (control) | Alder Value | | |
| `avg-fee-2018` | none (control) | 1.50 | | |

## The simulated agent

`simulated.py` has one short script per task in `tasks/`. A script hands over one turn of tool calls
at a time, reads the results, and decides what to do next. At each decision it flips a coin, with
chances from its version's profile in `variants.py`. The answer is always worked out from what it
actually fetched: reading only page 1 gives whatever page 1 implies.

| Decision | Kind | v1 chance | What it changes |
|---|---|---|---|
| `include_closed` | outcome | 0.75 | asks for closed funds |
| `follow_pages` | outcome | 0.85 | reads every page |
| `compare_groups` | outcome | 0.75 | compares like with like (per sector, per account, a control group) |
| `solve_game` | outcome | 0.8 | finds the equilibrium |
| `batch` | path | 0.6 | independent calls in one turn, or spread over several |
| `use_calculator` | path | 0.7 | calculator, or in its head |
| `verify` | path | 0.15 | repeats a call to check it |
| `bad_arg_first` | path | 0.1 | sends a bad argument, reads the error, fixes it |

- **Seeds.** Each coin flip is fixed by (seed, task, sample, decision). The same seed repeats a run
  exactly. Pass it with `--set seed=N`; the default is 0.
- **Compare versions with different seeds.** Two versions run with the same seed share every flip
  they have in common, so their outcomes come out matched. Real model runs never share their luck
  like that.
- `--set force=careful` or `--set force=careless` fixes every outcome decision, to take a known branch.

## Versions

| Version | Change | What `diff` and `check` should say |
|---|---|---|
| `v1` | | (baseline) |
| `v2-prompt` | Drops "Check what each result covers (filters, pages, groups)" from the prompt. Closed funds fall to 0.35, pages to 0.5, comparisons to 0.45. | Worse on 6 trap tasks, visible only across many samples |
| `v2-reword` | Rewords three tool descriptions. Only path chances move: batch 0.3, calculator 0.5, verify 0.35. | Paths differ, outcomes don't: no regression |
| `v2-tool` | Data bug: South shows 500,000 accounts, not 50,000 | `riskiest-region` fails every time, split at the `accounts` result |

At 300 samples per task, `v2-prompt` cuts the pass rate of the 6 tasks the dropped line is about
(for example `survivor-share` 78% → 37%), and leaves the game tasks and the controls alone.
`v2-reword` keeps every pass rate within noise. Even at 100 samples per side, two runs of the same
version differed by 17 points on one task, so at 6 samples one task can't tell 75% from 45%: the
gate has to pool tasks.

## What real runs showed

Sonnet 5.5 at effort medium avoided every trap in `tasks/`, every time, and took the same path on
each sample. Most harder traps, such as a stale total right above its correction or a policy
clause that ends an exception, were found every time too. The tasks that stay unstable are in
`tasks_live/`:

| Task | Passed | How the failures went |
|---|---|---|
| `best-gap-2023` | 0 of 6 | Took the question's out-of-date premise |
| `payout-route` | 1 of 6 | All 5 chose the short three-hop route |
| `deal-pick` | 7 of 10 | Broke the climate minimum, and said so |
| `price-war` | 9 of 12 | All 3 made the same false dominance claim |
| `desk-assign-2028` | 8 of 10 | Broke a conflict rule while saying it didn't, or stopped short of the best |
| `cash-route` | 10 of 12 | Added the best route up wrong, so picked another |
| `desk-assign` | 11 of 12 | Summed its own plan wrong |
| `carry-waterfall` | 11 of 12 | Worked 9 years in its head: 3.60, not 3.63 |

- **Every failure was one of four kinds:** a search done by hand that stops early, a sum done in
  the head that comes out wrong, a rule broken in an answer that claims to follow it, or one false
  step that every later step builds on.
- **Every failed sample made the same data calls as some passing one.** So a diff of tool calls
  alone can't place these failures: "same steps, answers changed" is a main result of
  `splitpoint diff`, not an edge case.
- **Each task fails the same way every time.** Wrong answers come in a few repeated kinds, so the
  diff groups samples by answer.
- **A question that can be read two ways fails a model for the wrong reason.** Each task names the
  basis it wants, such as "before fees".
