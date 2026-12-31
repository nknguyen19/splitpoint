# splitpoint

splitpoint tells you whether your agent changed, or just rolled the dice differently.

An AI agent can answer the same question differently each time. So when you change its prompt,
its model or its code, one good or bad run proves little. splitpoint runs the old version (v1)
and the new one (v2) several times on the same questions, checks every answer, and tells you:

- **Is v2 really better or worse?** Only a difference bigger than luck counts.
- **Where did it change?** It names the step where v2's runs split off from v1's.
- **Should this change ship?** It can fail CI when v2 is worse by more than luck would make it.

![splitpoint check: v2 with a planted bug fails, named at the lookup that changed](docs/demo.svg)

**Status: 0.1.** It works and is tested, but no further work is planned.
Not on PyPI: `pip install git+https://github.com/nknguyen19/splitpoint`.

## Try it in a minute

```bash
pip install git+https://github.com/nknguyen19/splitpoint
splitpoint demo
```

The demo needs no model and no account. A toy shop agent answers 13 questions, 6 times each.
Its fake model forgets the calculator now and then, as real models ignore an instruction now
and then. Two runs of the same version pass the gate. v2, with a planted bug, fails it:

```
pass rate  91% → 78% over 13 tasks: change -12.8 points, noise 10.3

order-total  split at step 1, answers changed
  step 1   v1 6/6  v2 0/6  lookup({"field":"price","item":"cedar-desk"})
           → {"item":"cedar-desk","price":289}
           v1 0/6  v2 6/6  same call
           → {"item":"cedar-desk","price":279}
  failed   v1 0/6  v2 6/6  final_answer
  answers  v1  "1158.5" ×5 ✓, "1158.5" ×1 ✗ tool_calls
           v2  "1128.5" ×6 ✗

FAIL (exit 1): order-total, trap-total-stock-value got worse; the pass rate fell 12.8 points,
more than 5 and the noise
```

It reads: every v1 sample got 289 for the desk's price, every v2 sample got 279 from the same
call, and every v2 answer was wrong. One v1 sample had the right answer but skipped the
calculator, which another check catches.

## Why samples, and what "luck" means here

The same agent, run twice on the same task, often takes different steps and sometimes gives a
different answer. So one run of v1 against one run of v2 can't tell you whether v2 changed.
splitpoint runs each task k times per version and asks: could luck alone make this difference?

To find out, it deals the samples of the two runs between them at random, 10,000 times, and
sees how big a difference that makes. That size is the **noise**. A difference counts only when
it is bigger than the noise in all but a few percent of the deals.

- **`diff`** finds the steps that differ. Each sample becomes a set of features: each call
  with its result, each tool used, the answer, each failed check. A feature differs when its
  share of samples differs by at least 0.3 and by more than the noise. The first such step is
  the **split**.
- **`check`** is the CI gate. A task is worse when its pass rate drops by more than the noise.
  The mean pass rate over all tasks fails when it drops by more than 5 points and by more than
  the noise. Exit 0: pass. Exit 1: worse. Exit 2: the runs can't be compared, for example
  because the task files or the data changed.

## Use it on your agent

**1. Write tasks.** One YAML file per task:

```yaml
id: order-total
input: How much do 3 cedar desks and 2 drift chairs cost together?
expect:
  final_answer: {type: numeric, value: 1158.5, tolerance: 0.005}
  tools: {required: [lookup, calculator]}
budget: {max_steps: 12, max_seconds: 180}
```

Answers can also be checked as JSON, field by field; against the tool results, to catch
invented numbers (`grounding`); or by a model with a rubric (`judge`). `splitpoint validate
tasks/` checks the files. The format is in [docs/reference.md](docs/reference.md) §2.

**2. Wrap your agent.** An agent is any object with `run(task, rec) -> str` that reports each
step to the recorder, and a factory that makes it:

```python
from splitpoint import Recorder, Task, traced_anthropic


class MyAgent:
    def run(self, task: Task, rec: Recorder) -> str:
        client = traced_anthropic(anthropic_client, rec)  # records every model call
        ...
        rec.tool_call("lookup", args, result, is_error=False)
        return final_answer


def make_agent(config: dict) -> MyAgent: ...
```

One agent object serves every sample, and samples can run on several threads at once
(`--concurrency`). So keep what belongs to one sample, such as the task's date, in `run()`'s
local variables, not on `self`.

An agent that runs on Claude Code serves its tools with `splitpoint.mcp_stdio.serve` and runs
through `splitpoint.adapters.claude_code.ClaudeCode`, which records every step. That adapter
turns off Claude Code's built-in tools and ignores your own settings, CLAUDE.md, hooks and
plugins, so a run measures the agent, not your setup. The toy agent,
`splitpoint.examples.toy_agent`, shows both. The full interface is in [docs/reference.md](docs/reference.md) §1.

[`examples/codex`](examples/codex/README.md) wraps an agent splitpoint didn't build: the Codex CLI, on
small projects with a bug, checked by hidden tests. [`examples/opencode`](examples/opencode/README.md)
and [`examples/antigravity`](examples/antigravity/README.md) run two more agents on the same projects.

**3. Run and compare.**

```bash
splitpoint run --agent mypkg.agent:make_agent --tasks tasks/ --label v1 -k 6
splitpoint run --agent mypkg.agent:make_agent --tasks tasks/ --label v2 -k 6 --set prompt=new
splitpoint diff <v1-run> <v2-run>     # where v2's samples split off, task by task
splitpoint check <v1-run> <v2-run>    # pass or fail, with the reasons
splitpoint show <run> <task>          # one sample, step by step
```

**4. Gate every change.** Keep a baseline run, and test each change with one command:

```bash
splitpoint run --agent mypkg.agent:make_agent --tasks tasks/ --label candidate -k 3 \
  --check-against <baseline-run>
```

It runs the candidate, then checks it, and exits 0, 1 or 2 like `check`. It looks for the
baseline before running, so a typo costs no model calls. Use it by hand, in a git hook, or as
a step in any CI. Make a new baseline when the tasks or the data change; `check` refuses to
compare across that change.

**Judge checks** call a model, so they run only when you ask: `splitpoint judge <run>`, or
`run --judge`. Verdicts are saved in the run folder, and `score`, `diff` and `check` only read
them. `splitpoint labels <run>` writes judged answers to a sheet for you to label by hand, and
`splitpoint agreement <run>` then says how often the judge agrees with you.

## What it can and can't see

Measured on a simulated agent with 11 tasks and planted changes, 100 pairs of runs per row,
with the gate itself. "False alarms" is how often v1 against v1 fails, which should be rare.

| Samples a task (baseline → candidate) | False alarms | A harmless change | Small shifts on many tasks | A data bug in one task |
|---|---|---|---|---|
| 3 → 3 | 3% | 2% | 36% caught | 3% caught |
| 6 → 6 | 2% | 2% | 73% caught | 60% caught |
| 10 → 10 | 1% | 4% | 94% caught | 92% caught |
| 10 → 3 | 1% | 2% | 65% caught | 21% caught |

- **At 3 samples a task, one task can't show a bug.** A task going from 3 of 3 to 0 of 3
  happens by luck in 1 deal in 20. Only broad drops fail the gate. Use 6 or more samples for a
  diff, and a bigger stored baseline to help cheap candidate runs.
- **On a real model** (Sonnet 5.5 on the analyst example's 8 hardest tasks, 6 samples each),
  the noise on the mean pass rate was 6 to 10 points. A second run of v1, a lower effort
  setting and a one-line prompt change all passed. A planted data bug, run on the task it
  touches, failed the gate and was named at the call it changed.
- **A gate that never fails would be caught.** A test runs v1 against v1 and expects a pass.
  Then it makes the noise bar loose on purpose, one that half of all deals beat, and expects
  the same pair to fail.

## Running on a Claude subscription

The toy agent and the judge run headless Claude Code (`claude -p`) on your Claude login, so
there is no per-token API billing. Costs shown with `≈` are what the same tokens would cost on
the API at list prices: you are not billed for them, but they show how big a run is. Runs use
your plan's usage limits: `run` prints how much of each limit window it saw in use, and a run
stops with exit code 2 if a limit is reached. Set
`backend: api` in an agent's config to use the Messages API instead, billed per token.

## Commands

| Command | What it does |
|---|---|
| `demo` | the tour above; no model calls |
| `validate <tasks>` | check task files without running anything |
| `run` | run an agent k times per task; `--judge`, `--check-against` |
| `resume <run>` | finish a stopped run: only its missing samples, with the run's own settings |
| `show <run> <task>` | one sample, step by step |
| `score <run>` | re-score saved samples; no model calls |
| `diff <a> <b>` | where b's samples split off from a's |
| `check <baseline> <candidate>` | the CI gate: exit 0, 1 or 2 |
| `judge <run>` | ask the judge model about judge checks with no verdict from that judge |
| `labels <run>`, `agreement <run>` | measure the judge against your own labels |
| `schema` | write JSON Schemas for tasks, traces, manifests and scores |

Runs are saved under `.splitpoint/runs/<run-id>/`: a manifest, one JSON trace per sample,
scores and judge verdicts.

## License

Apache-2.0. See [LICENSE](LICENSE).
