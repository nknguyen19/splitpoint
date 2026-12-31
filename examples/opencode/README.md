# The opencode example

Runs [opencode](https://opencode.ai), a coding agent that can use many models, on the bug projects of
[`examples/codex`](../codex/README.md). It uses a free model and no login, so it costs nothing.

**Result (2026-12-30): opencode fixed 16 of 16 bugs, Codex 8 of 16.** Luck alone moves that gap by up
to 25 points; it is 50. The two differ in agent, model and effort at once, so this says which pair did
better here, not why.

## What the comparison showed

The 8 harder bugs, 2 samples each, both agents at the same time. opencode 2.4.2 ran
`opencode/deepseek-v4.1-flash-free` at its default effort. Codex 0.172.0 ran `gpt-6-luna` at effort
`medium`.

| | opencode | Codex | Gap | Noise |
|---|---|---|---|---|
| **Fixed** | 16 of 16 | 8 of 16 | +50 points | 25 |
| Ran the project's tests | 16 of 16 | 7 of 16 | +56 points | 31 |
| Wrote and ran a check of its own | 15 of 16 | 0 of 16 | +94 points | 44 |
| Tokens a sample | 75,000 | 108,000 | -31% | 20% |
| Of those, written by the model | 8,500 | 2,400 | 3.6 times | |
| Seconds a sample | 63 | 57 | +6 | 12 |

| Task | opencode | Codex | What went wrong for Codex |
|---|---|---|---|
| `clock-change`, `page-cursor`, `shared-load` | 6 of 6 | 6 of 6 | |
| `bill-split` | 2 of 2 | 1 of 2 | Any bill stops with a `NameError`; it hadn't run the tests |
| `failed-build` | 2 of 2 | 1 of 2 | Failed targets listed out of order |
| `json-delta` | 2 of 2 | 0 of 2 | A list that gets shorter by two or more can't be applied |
| `settings-file` | 2 of 2 | 0 of 2 | Refuses text that it wrote itself |
| `undo-marks` | 2 of 2 | 0 of 2 | A mark set after a step doesn't move on undo |

- **Codex did no better in its longer run:** 32 of 48 on the same bugs, earlier that day. opencode's 16
  of 16 is beyond luck against that too: a gap of 33 points, noise 17.
- **opencode checked more.** Before it stopped, it nearly always wrote a small script that tries the
  README's rules. That fits the result, but these runs don't show that it is the cause.
- **A perfect score was checked for leaks.** Each answer was rebuilt from its patch and marked again by
  separate code. No step of opencode reached outside its project.

## What the agent gets

- A fresh copy of the project, and a Python with `pytest`.
- An empty home folder and an empty environment: none of your settings, plugins, logins or keys. With
  no login, only free or local models can run.
- No web tools of opencode's own. Its shell still has the network.

opencode has no sandbox of its own, and some makers of free models keep what the model is shown. So
the connector starts it in the sandbox of macOS:

- It can write only in its own temporary folder.
- It can't read your home folder, other temporary folders or other drives. The hidden tests are out of
  reach too, as long as this repo is in one of those.
- File owners show as a number, and the computer's name is hidden. The path of the project doesn't
  hold your user name.

The fix is marked as in the Codex example: the hidden tests, then the project's own tests as they
were.

## Limits

- 16 samples a side, one model each. opencode fixed all, so these bugs are too easy to rank it higher.
- The bugs and hidden tests were written by a Claude model, and nobody else has reviewed them.
- It runs on macOS only.
- `/tmp` is closed, so a step that writes there fails. opencode tells the model which folder to use.
- The free models change often. A result may not be repeatable later.

## Run it

From the root of a clone, on a Mac with `opencode` installed:

```bash
splitpoint run --agent examples.opencode.agent:make_agent --tasks examples/codex/tasks \
  --label opencode -k 2 --concurrency 2
```

Add `--set opencode_bin=/path/to/opencode` or `--set model=opencode/...` to change the setup.
`opencode models` lists the models; most free ones end in `-free`.
