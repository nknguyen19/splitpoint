# The Codex example

Runs OpenAI's Codex CLI, a coding agent, on small Python projects with a bug, and checks each fix
with tests Codex never saw. It exists to try splitpoint on an agent that splitpoint didn't build.

**Result (2026-12-30): telling Codex to run the tests didn't make it fix more bugs that we could
see.** It fixed 32 of 48 without the line "Run the project's tests before you finish." and 33 of 48
with it. The line did make it run the tests every time: 48 of 48, up from 16 of 48.

## How one sample works

1. The project is copied to a new folder, without the hidden tests.
2. `codex exec` gets a bug report that names one symptom, and is asked to make the project do all
   that its README says.
3. When Codex stops, its patch is saved. The hidden tests are copied in and run, then the project's
   own tests as they were before Codex's edits.
4. The answer is `{"fixed": true, "failed": [], "broke": []}`: `failed` names the hidden tests that
   fail, `broke` the project's own. Either one means not fixed. Each command, file edit and message
   of Codex is a step in the trace.

Codex runs on your ChatGPT login: the connector drops API keys and refuses any other login. It
gets an empty Codex folder, so your own `AGENTS.md`, skills and settings don't change the result.
Web search is off. It can write only in the project's folder and temporary folders.

## The bugs

Each project has 42 to 92 lines of code, a README with the rules, and a few tests that miss the
bug. The report names one symptom; the hidden tests check the README's other rules too.

| Task | What the report says |
|---|---|
| `monthly-drift` | An event on the 31st moves to the 28th, and stays there |
| `bill-split` | 10.00 split three ways loses a cent |
| `shared-load` | 20 threads ask for one missing key, and it is loaded 20 times |
| `settings-file` | A quoted value is cut at its `#` |
| `clock-change` | A booking over the clock change is charged an hour too much |
| `undo-marks` | Undo after `replace_all` puts text back in the wrong places |
| `failed-build` | After a failed build, the next one says all is up to date |
| `page-cursor` | Rows with the same date are missing from every page |
| `json-delta` | Setting a value to null removes the key |

`monthly-drift` came first and only tried out the connector. The runs below use the other 8.

## What the comparison showed

Codex 0.172.0, model `gpt-6-luna`, effort `medium`, 6 samples a task on each side, both sides at the
same time. The line was Codex's whole `AGENTS.md`. "Noise" is how far luck alone moves a number.

| | Without the line | With it | Change | Noise |
|---|---|---|---|---|
| **Fixed** | 32 of 48 (67%) | 33 of 48 (69%) | +2 points | 10 |
| Fixed, by hidden tests alone | 34 of 48 | 33 of 48 | -2 points | 10 |
| Broke the project's own tests | 3 of 48 | 0 of 48 | -6 points | 6 |
| Ran the tests | 16 of 48 | 48 of 48 | +67 points | 21 |
| Edited the tests | 8 of 48 | 40 of 48 | +67 points | 21 |
| Tokens a sample | 103,000 | 125,000 | +22% | 12% |
| Seconds a sample | 60 | 68 | +14% | 11% |

| Task | Fixed without | Fixed with | What went wrong |
|---|---|---|---|
| `bill-split` | 6 of 6 | 6 of 6 | |
| `clock-change` | 6 of 6 | 6 of 6 | |
| `shared-load` | 6 of 6 | 6 of 6 | |
| `page-cursor` | 6 of 6 | 5 of 6 | After going back a page, says that no row follows |
| `failed-build` | 5 of 6 | 4 of 6 | Failed targets listed out of order |
| `undo-marks` | 2 of 6 | 3 of 6 | Marks end up wrong after an undo; once, an empty group lost the redo |
| `settings-file` | 1 of 6 | 3 of 6 | Refuses a line that is only a comment, or text it wrote itself |
| `json-delta` | 0 of 6 | 0 of 6 | Accepts index `-1`; some also get keys, types or shorter lists wrong |

- **Passing tests were no sign of a fix.** With the line, all 15 failed fixes pass the project's own
  tests. Those tests miss the bug on purpose. Codex added 2 or 3 tests of its own to each of the 15,
  and those pass too: they don't check the rule it got wrong.
- **So these projects gave the line little to win:** at most the 3 fixes that broke the project's own
  tests. Where a project's tests do cover the bug, the line may help more.
- **"No change seen" is not "no change".** The runs fit anything from about 10 points worse to 12
  points better.
- **Codex said so when it hadn't run the tests.** This was checked by hand in a first batch of 16
  runs, where it fixed 11 and ran the tests in 5.

## Mistakes in the setup, now fixed

- **Personal settings leaked into the first run.** Codex read its user's own instructions. That is
  why it now gets an empty folder.
- **The first project's tests couldn't be started with plain `pytest`,** so Codex couldn't check
  its fix. All projects now run that way.
- **Two hidden tests asked for more than the README did.** Both were in `shared-load`, and each
  failed one right fix. They were changed, and all saved patches were tested again.
- **A fix that broke the project's own tests could pass.** They now count too. That turned 2 of the
  96 samples from fixed to not fixed.

## Limits

- Only one model, one effort and one Codex version were tried.
- `json-delta` was never fixed, and `bill-split`, `clock-change` and `shared-load` always were. So
  only 4 of the 8 tasks could show a difference.
- Every `json-delta` failure includes index `-1`, which rule 5 of its README forbids without naming
  it. Leaving that check out gives 34 and 37 of 48, still within the noise.
- `splitpoint check` gives a lower pass rate for these runs, 62% and 60%, because its loop check
  fails 4 edits of one file: Codex's events name the file, not the edit. It finds no change either.
  The table counts only the answers.
- The bugs and hidden tests were written by a Claude model, and nobody else has reviewed them.
- `shared-load` changed after these runs, so a new comparison needs new runs on both sides.

## Run it

From the root of a clone, with `codex` installed and logged in with ChatGPT. This uses your plan's
limits:

```bash
splitpoint run --agent examples.codex.agent:make_agent --tasks examples/codex/tasks \
  --label codex -k 2 --concurrency 2
```

Add `--set effort=high`, `--set model=...`, `--set codex_bin=/path/to/codex` or
`--set "agents_md=One more instruction."` to try another setup, then compare the two runs with `splitpoint check` and `splitpoint diff`. Use 6 or more
samples a task for that. Patches are saved in `.splitpoint/patches/<run-id>/`.
