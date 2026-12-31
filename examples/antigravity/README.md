# The Antigravity example

Runs Google's [Antigravity CLI](https://antigravity.google), `agy`, on the bug projects of
[`examples/codex`](../codex/README.md).

**Result (2026-12-31): Antigravity fixed 8 of 8 bugs.** Codex fixed 40 of 64 on the same bugs. Luck
alone moves that gap by up to 23 points; it is 38. opencode fixed 16 of 16, so these runs can't tell
Antigravity and opencode apart.

The 8 harder bugs, 1 sample each, 2 at a time. `agy` 1.6.6 ran `gemini-helium-high`, where `high` is
the effort. The others are the runs of the [opencode example](../opencode/README.md), a day earlier.

| | Antigravity | opencode | Codex |
|---|---|---|---|
| **Fixed** | 8 of 8 | 16 of 16 | 40 of 64 |
| Ran the project's tests | 8 of 8 | 16 of 16 | 24 of 64 |
| Tokens a sample | 204,000 | 75,000 | 104,000 |
| Of those, written by the model | 22,600 | 8,500 | 2,300 |
| Seconds a sample | 95 | 63 | 59 |

- **Agent, model and effort differ at once**, so this says which set did better here, not why. Codex
  ran at effort `medium`.
- **One sample a bug** can't show whether Antigravity fixes a bug every time.
- **It uses up a small plan fast.** The 8 runs took 82% of the weekly limit of a "Starter" plan.
- Each answer was rebuilt from its patch and marked again by separate code, with the same marks. No
  step reached outside its project or used the web.

## What the agent gets

- The same sandbox as the [opencode example](../opencode/README.md): it can write only in its own
  temporary folder, and can't read your files or the Keychain. `agy`'s own sandbox is off, because
  one can't start inside another.
- An empty home folder with nothing of yours but the login. Your `GEMINI.md`, rules, skills and
  settings stay out. An API key in your shell is not used.
- Data collection turned off in `agy`'s settings.

Google's terms allow scripts to run `agy` itself. They forbid using its login inside other tools.

## Limits

- It runs on macOS only.
- Commands of the agent could read its copy of the login, and the network is open.
- `agy` offers the model a web search, and no setting was found to turn it off. A search shows up as a
  `search_web` step. Codex and opencode ran without one.
- An edit's event names the file, not the change. So four edits of one file look like a loop to
  splitpoint, as with Codex.
- `agy` starts in its Auto mode by default, which turns its own sandbox on. The connector picks the
  normal mode, and stops the run if the two sandboxes still clash.

## Run it

Sign in once, in a terminal, since it asks which plan to use. The login stays in a folder of its own,
`~/.local/share/splitpoint/antigravity-home`; delete that folder to undo it.

```bash
brew install --cask antigravity-cli
examples/antigravity/login.sh
```

Then, from the root of a clone. This uses your plan's limits:

```bash
splitpoint run --agent examples.antigravity.agent:make_agent --tasks examples/codex/tasks \
  --label antigravity -k 1
```

Add `--set model=...` for another model; a wrong name lists the ones that your plan has. `agy usage`
shows what is left of the limit, when it is run with `HOME` set to the login's folder.
