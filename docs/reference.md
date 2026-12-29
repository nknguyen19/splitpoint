# splitpoint reference

The agent interface (§1), the task file format (§2), and what traces, `diff` and `check` do (§3).
The README is the place to start; this file is the detail.

## 1. Agent interface

```python
class Agent(Protocol):
    def run(self, task: Task, rec: Recorder) -> str: ...  # the final answer text
    def metadata(self) -> dict: ...                       # optional; see "Metadata"

def make_agent(config: dict) -> Agent: ...
# Loaded from a "module:function" path:
#   splitpoint run --agent mypkg.agent:make_agent --tasks tasks/ -k 3
```

**Lifecycle**

- `make_agent` is called **once per run**. `run()` is called **once per sample**, each time with a new `Recorder`.
- Samples may run at the same time on threads (`--concurrency N`, default 1). So `run()` must be safe to call from several threads at once. Open per-sample resources, such as a database connection, inside `run()`.
- One agent object serves every sample. Keep what belongs to one sample, such as the task's date, in `run()`'s local variables, not on `self`. Samples that share state on `self` mix up each other's data, and `check` sees that as a broad drop in the pass rate.
- `rec.run_id`, `rec.task_id` and `rec.sample_index` can be read. A scripted agent can seed its randomness from them, so its runs can be repeated exactly.

**Recorder calls.** They take plain Python types only, never provider SDK types.

- `rec.llm_call(model, input_tokens, output_tokens, *, cache_read_tokens=0, cache_write_tokens=0, cache_write_1h_tokens=0, stop_reason=None, text=None, thinking_summary=None, effort=None)`
  - `model` is the model that actually answered, as the response reports it. A fallback to another model then shows in the trace.
  - `input_tokens` is the input that was *not* read from or written to the cache, which is how the Anthropic API reports it. The full input size of one call is `input_tokens + cache_read_tokens + cache_write_tokens`.
  - Output tokens include thinking tokens, the same way they are billed.
  - `cache_write_1h_tokens` is the part of `cache_write_tokens` written to the 1-hour cache, which costs 2× input instead of the 5-minute cache's 1.25×. `traced_anthropic` and the Claude Code adapter fill it in from the response's `usage.cache_creation`.
- `rec.plan_usage_seen(window, utilization)` records the share (0 to 1) of a plan usage-limit window, such as `five_hour`, in use. The trace keeps the last share seen for each window. The Claude Code adapter calls it; other agents need not.
- `rec.tool_call(name, args, result, *, is_error=False, raw_args=None)`
  - `args` is the normalized form, and it builds the step key.
  - `raw_args` is optional: what the model actually sent. It is kept for debugging and never compared.
- `traced_anthropic(client, rec)` wraps an Anthropic client so that each Messages API call is recorded. Another provider needs only another wrapper like it.
- **Turns.** Each tool call belongs to the most recent `llm_call`; that model call and its tool calls form one "turn". The diff treats the tool calls of one turn as an unordered set. Parallel tool calls can come back in a different order from run to run, and that order is not a real difference.

**Metadata**

- If the agent has `metadata()`, splitpoint stores the returned dict in the run manifest. Suggested keys: `data_hash`, `prompt_hash`, `limits`.
- `data_hash` is the one key with a set meaning. `splitpoint check` refuses to compare two runs whose `data_hash` differs, and exits with code 2.
- All other keys are shown in the diff header. A changed `prompt_hash` between v1 and v2 is normal.

**Budget**

- `rec` raises `BudgetExceeded` when a task goes over its budget. The agent must let it propagate, not catch it. splitpoint saves the partial trace.
- **`max_steps` counts tool calls only.** That includes failed calls and a refused answer-tool call (below). An accepted answer is the final answer, not a step.
- Every other limit is optional. Unset means no limit.
  - `max_llm_calls`: number of model calls in the sample.
  - `max_output_tokens`: output tokens summed over every model call in the sample.
  - `max_context_tokens`: the largest full input size of any *single* call, including cached tokens. This catches a conversation that grows out of control.
  - `max_cost_usd`: the sample's cost, from splitpoint's price table.
  - `max_seconds`: wall time for the sample.
- **There is no `max_tokens`.** "Total tokens" summed over calls grows with the square of the number of calls, because every call resends the whole conversation. A cap on it says little about the agent.
- **No limit counts only "input not read from the cache".** Cache hits depend on timing, so the same trajectory could pass one run and fail the next. That would add noise to a tool built to measure noise. Cost still reflects caching, because it is priced from the real split.
- **Unknown models.** A model missing from the price table gets cost "unknown", never an error. `model="scripted"` costs 0.
- **Model swaps.** A sample is flagged `mixed_model` only when the config sets `model` and some call was answered by a different model. Scripted runs that leave `model` out of the config, or set it to `"scripted"`, are never flagged.

### Running on Claude Code

An agent can run on headless Claude Code (`claude -p`) and your Claude login, instead of the Messages API. The interface above doesn't change.

- **The loop.** `run()` calls `splitpoint.adapters.claude_code.ClaudeCode(...).run(prompt, rec)`. Claude Code runs the loop, and the adapter records every model call and tool call from Claude Code's event stream. The agent doesn't call `rec.llm_call` or `rec.tool_call` itself.
- **Tools** are served by a stdio MCP server, one process per sample: `splitpoint.mcp_stdio.serve(tools, handler)`, with tool definitions in the Messages API shape (`input_schema`). Per-sample state, such as a call counter, can live in that process. Traces record tool names without the `mcp__<server>__` prefix. `normalize_args` gives the normalized `args`. With no server, the model has no tools. `serve(..., instructions="...")` sends text that Claude Code puts into the model's context, for using the same server from your own Claude Code sessions. In a splitpoint run, the agent's system prompt is the place for its rules.
- **The final answer** is Claude Code's last message, or, with `json_schema=`, its structured output as a JSON string.
- **`answer_tool="submit_answer"`:** a call to that tool that comes back with no error is not recorded as a tool call. Its input is the final answer, and `run()` returns it as JSON with sorted keys. So traces have the same shape on both backends. A refused call is recorded with `is_error=True` and counts toward `max_steps`. If an answer is accepted twice, the last one counts. A run with no accepted call ends with status `error`. `answer_tool` and `json_schema=` can't be used together.
  - The answer is the tool's input as the model sent it. Models often leave out optional fields they have nothing for, and a missing field is not `null`: a check like `exact: null` fails with "field missing". If your checks expect every field, fill in the defaults in `run()` before returning the answer.
- **What else the model sees.** Claude Code adds a one-line preamble, the account's email, and an environment block that includes **today's real date**. If your tasks have their own date, the prompt must tell the model to use it. The adapter turns off Claude Code's built-in tools and ignores your settings, CLAUDE.md, hooks and plugins. It runs in a fixed empty folder, so no CLAUDE.md is found.
- **Ordering.** Claude Code may run a turn's tools before that model call finishes. The adapter records them after it, so the trace keeps the turn order above. A crossed `max_steps` is therefore noticed at the end of the turn, after its tools ran. Anything that must stop at an exact count belongs in the MCP server.
- **Thinking text comes back empty,** so `thinking_summary` is always `None`.
- **The account's email is in the model's context,** so a model could repeat it into a trace. Traces stay in `.splitpoint/`, which git ignores. splitpoint's `tests/test_no_private_data.py` fails if any repo file holds an email address. Copy it into your project before you commit fixtures or traces made from real runs.
- **Cost and limits.** `≈$` figures and `max_cost_usd` use API list prices; nothing is billed. Claude Code writes the 1-hour cache, so its cache writes cost 2× input. Runs count against your plan's usage limits: each trace keeps the usage Claude Code reported, and `run` prints the range seen, such as `five_hour 5–7%`. When a limit is reached, the run stops (exit code 2) and its manifest says it is incomplete.
- **`splitpoint resume RUN`** finishes a run that was stopped, by a limit or by you. It runs only the samples with no saved trace, with the run's own agent, config and `k`. A sample that ended in an error is finished too, and is kept. It refuses (exit 2) if a task file, the git commit, the splitpoint version or the agent's `metadata()` differs from when the run started. Call it from the folder the run was started in, once nothing is writing to the run.
- **Example:** `splitpoint.examples.toy_agent` (`agent.py`, `mcp_server.py`).

## 2. Task files

One YAML file per task. `splitpoint validate tasks/` checks them without running anything, and `splitpoint schema` writes the JSON Schema.

```yaml
id: double-refund
input: "Was order 4417 refunded twice? Answer as JSON."
context: {today: "2026-03-12"}           # optional; passed to the agent as is
ground_truth: gt-17                      # optional; shown in reports
allowed_tools: [...]                     # optional; the default allows any tool
expect:
  final_answer:
    type: json                           # or exact | regex | contains | numeric | judge
    fields:
      verdict:     {exact: refunded_twice}
      refund_ids:  {includes_all: [rf_881, rf_902]}
      explanation: {judge: rubrics/explanation.md}
  tools:
    required: [get_refunds]              # needs one call that didn't fail, in any order
    forbidden: [issue_refund]
    sequence: []                         # optional ordered list
    mode: in_order                       # strict | in_order; applies to sequence
  grounding: {ids_field: refund_ids, numbers_field: amounts, number_keys: [value]}
budget:
  max_steps: 20
  max_llm_calls: 20
  # optional; set from measured runs: max_output_tokens, max_context_tokens, max_cost_usd, max_seconds
tags: [refunds]
```

**`type: json` answer checks**

- The answer is parsed as JSON. If parsing fails, every field check fails and points at the final-answer step.
- Each field is its own check, so a report names the field that failed, such as `final_answer.verdict`.
- The field checks are `exact` (`null` allowed), `one_of`, `includes_any`, `includes_all`, `none_of`, `numeric` (with `value` and `tolerance`), `regex`, and `judge` (with a rubric path).
- Rubric paths are relative to the task folder. The task set owns its rubrics.
- A fenced answer (```` ```json … ``` ````) is read as the JSON inside it.

**The other checks** (`splitpoint score RUN` runs them all):

- **Plain answers.** `exact` compares after trimming spaces, and is case-sensitive. `contains` ignores case. `regex` uses Python's `re.search`, so anchor with `^…$` when needed. `numeric` reads the answer as one number: `$1,158.50` and `Total: 68` work, and an answer with two numbers fails.
- **`tools`.** A `required` tool needs at least one call that did not fail. A tool whose every call failed doesn't count, because the agent never got its data. A list inside `required` means any one of those tools: `required: [get_stock, [get_orders, get_refunds]]` needs `get_stock`, and `get_orders` or `get_refunds`. Use it when two tools can show the same evidence. So "not found" should be a normal result, not an error. `forbidden` fails on any call, failed or not. `sequence` looks at calls that didn't fail, and calls in one turn may match in any order. `in_order` allows other calls in between; `strict` doesn't.
- **`loops`** runs on every task with no setting: it fails when one step key runs more than 3 times, or when a cycle of 2–3 calls repeats 3 times. Failed calls count.
- **`budget`** fails on a `budget_exceeded` trace. When re-scoring, it also applies a budget tightened after the run.
- **Where a failure points.** Answer checks point at the final-answer step. A missing required tool also points there, since no step of its own exists.
- **`judge` checks** show as "not scored" until `splitpoint judge RUN` has saved their verdicts (below).

**`grounding`** catches invented ids and numbers. It reads the trace, and the task's input when asked to.

- Every id in `ids_field` must appear in some tool result in the same trace. This is a hard check.
- For each number under `numbers_field` and `number_keys`, splitpoint checks whether it appears in some tool result, compared after rounding to 4 decimals. The score is the share of numbers found. By default the check passes only at 1.0, and the report lists the numbers it could not find.
- A number the agent worked out itself, such as an average of rows, will not be found. Ask the model to quote numbers exactly as the tools returned them.
- Tool results are searched for every string and number in them, including numbers written inside text results. Digits inside an id such as `evt_120`, or an ISO date and the time right after it, don't count. A number joined to a word by `_`, such as `total_41`, reads as an id. Text is read plainly: `1158.5` is found, `1,158.50` is not.
- A `number_keys` key that is missing or `null` is skipped, and so is an item that lacks the path. An invented id makes the score 0.
- **`input_numbers: true`** also accepts numbers written in the task's `input`, for tasks that hand the agent its data. Every number there counts, including one in an instruction such as "at most 3 causes", and the more it holds, the likelier an invented number matches by chance. Ids must still come from a tool result.
- **`numbers_fields`** is a list of paths, used instead of `numbers_field` (one or the other, not both). Each path should reach objects. splitpoint reads `number_keys` from every object it reaches:

```yaml
grounding:
  ids_field: refund_ids
  numbers_fields: [amounts, "actions[*].effect"]
  number_keys: [value, before, after]
```

**Paths.** Every key under `fields:`, and every grounding field, is a path.

- `a.b` reads key `b` inside `a`.
- `a[*].b` reads `b` in every item of list `a` and collects the results into one list. Nested lists are flattened.
- A plain name such as `verdict` is the simplest path.
- A missing key fails the check with "field missing". A missing key is not the same as `null`.

**How each check reads a path's value.** A single value counts as a one-item list.

- `includes_any`, `includes_all` and `none_of` look at the items. `none_of` fails if any item is in its list. An empty list passes `none_of` (and `exact: []`) and fails every other check.
- `exact` compares the whole value, list included.
- `one_of`, `regex` and `numeric` must hold for every item.

**`judge`.** The judge always sees the task input and the whole answer. The path names the part it grades, and the rubric says how. To grade several parts at once, put one judge check on their common parent, such as `actions: {judge: rubrics/actions.md}`.

**A rubric can let the judge see what the tools returned.** Start the rubric file with this front matter:

```markdown
---
sees: tool_results
---
Pass if every fact in the finding is something a tool returned. ...
```

The judge then also gets the sample's tool calls, in order: each one's name, its normalized arguments, its result, and whether it was an error. Use it when the rubric asks whether the answer is supported by what the agent saw, which the answer alone cannot show. Other rubrics are unchanged. The front matter can say nothing else. Long tool results make a long prompt: the prompt reaches `claude` as one command-line argument, and Linux caps one argument at 128 KiB.

- **Only `splitpoint judge RUN` calls the model** (or `run --judge`). It asks `claude-sonnet-5-5` at effort medium, through headless Claude Code with no tools, for a pass or fail and a reason. `--model` and `--effort` change that.
- **Verdicts are saved in the run folder** (`judgements.json`), keyed by what the judge saw: the rubric text, the task input, the whole answer and the path, plus the tool results when the rubric asks for them. `score`, `diff` and `check` read them and never call a model. Judging again asks only for checks with no verdict from the same judge; a changed rubric or answer needs a new one. Samples with the same answer share one verdict.
- **Each verdict names its judge:** the model and the effort that gave it. `splitpoint judge` asks again for any check whose saved verdict came from another judge, and the new verdict replaces the old one. Verdicts saved before splitpoint recorded the effort count as effort medium, the default then. `score`, `diff` and `agreement` warn when the verdicts they read come from more than one judge, and `check` refuses to compare them (exit 2). Old verdicts that no check reads any more, such as those for an earlier rubric, don't count.
- **A missing rubric file, or front matter other than `sees: tool_results`,** stops `splitpoint judge` before any model call (exit 2). `score`, `diff` and `check` leave that check unscored and say why.
- **`splitpoint labels RUN`** writes judged checks to a sheet with the verdicts hidden, for you to label. Each row shows what the judge saw: the rubric's file, the task's question, the graded part, the whole answer, and the tool results if the rubric asks for them. Grade the part by that rubric, as the judge did. `agreement` refuses a sheet whose columns an editor changed, such as by padding them or dropping quotes. **`splitpoint agreement RUN`** then names the judge and reports how often it agrees with you, and Cohen's kappa: agreement beyond what chance would give.

**`step_keys.yaml` (optional).** This file sits next to the tasks. For each tool it lists the args that form the step key. Any other arg counts as detail: the diff shows it but does not compare it. With no entry, every arg is part of the key.

```yaml
lookup: [item, field]
search_orders: [customer_id]
```

Start without this file. Add it only if two runs of the same version show splits on small arg changes, such as a shifted date window.

## 3. Traces, `diff` and `check`

**What a trace records.** splitpoint writes traces; agents never do. Each step is one of:

- **LLM call:** the model that answered, effort, tokens, stop reason, thinking summary, turn.
- **Tool call:** name, normalized `args`, `raw_args`, result, error flag, turn.
- **Final answer:** the text `run()` returned.

Every step also has `index` and `elapsed_ms` (time since the sample started). The run manifest holds the agent's `metadata()`, `model` and `effort` from the config, a hash of each task file, and `k`, the number of samples per task. The exact JSON Schemas come from `splitpoint schema`.

**How `splitpoint diff` compares two samples:**

- A call is the same when its tool and key args match after trimming spaces, lowercasing strings, and rounding floats to 6 places (`289.0` equals `289`). `step_keys.yaml` picks the key args. Within one turn, tool calls are compared as a set.
- Two matching calls whose results differ are reported as "same call, different result": the tool or its data changed, not the agent. Results are compared whole, after the same rounding but without lowercasing.
- The end is compared last. JSON answers are compared by content, so key order and fences don't matter. Text answers ignore spacing and line breaks. A run that stopped early ends as `stopped: <status>`.
- The first point where the two differ is reported as one of: different result, different call, a call skipped, a call added, different answer, or ended differently.

**How `splitpoint diff` compares many samples** (the default when a run has more than one sample a task):

- Each sample becomes a set of features: each call with its result, matched as above; each tool used, with any args; the end; each failed check. Order is ignored. A call made again with the same result counts again.
- A feature differs when the share of samples that have it differs between the runs by at least 0.3 (`--threshold`) and by more than the noise. The noise is the gap that dealing the samples between the two runs at random reaches in more than 5% of tries.
- Each task reports one of: split at step N (answers changed or same), same steps with answers changed, pass rate within noise (with a rough k that would tell), or no change.
- At k=3 a side, nothing can beat the noise; use k=6 or more. `--sample-a` / `--sample-b` give the one-sample view.

**How `splitpoint check` gates a change:**

- `splitpoint check BASELINE CANDIDATE` compares pass rates. Exit 0: pass. Exit 1: worse. Exit 2: the runs can't be compared.
- `splitpoint run ... [--judge] --check-against BASELINE` runs the candidate, judges it if asked, and checks it, in one command. It looks for the baseline before running. With `--judge` it uses the default judge, and stops there (exit 2) if the baseline's verdicts came from another judge.
- A task is worse when its pass-rate drop beats what random deals of its samples between the runs give in 2.5% of 10,000 tries. The mean pass rate over tasks fails when it drops more than `--max-drop` (5 points) and beyond the same noise. A failure prints each worse task's split step, as `diff` shows it.
- It compares the candidate's tasks. A task new since the baseline is skipped, with a warning.
- Exit 2 when the runs' `data_hash` differs, a task file changed since the baseline, a task has no scored samples, every candidate sample stopped with an error, or one run has judge verdicts and the other lacks some. Judge both runs or neither, and with the same judge: verdicts from two judges also exit 2.
- At k=3 a bug in one task can't beat the noise; only broad drops fail. A baseline with k=6 or more helps.
