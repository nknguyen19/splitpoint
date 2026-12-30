"""Stands in for the `codex` binary: python fake_codex.py MODE [codex args...].

MODE is what the fake agent does in its work folder: `fix` copies the known fix in, `nothing`
changes no file, `fail` and `limit` end the turn with an error, `hang` never ends, `crash` stops
halfway.
FAKE_CODEX_LOGIN replaces the login text. FAKE_CODEX_AGENTS_MD is the only AGENTS.md it accepts.
"""

import json
import os
import shutil
import sys
import time
from pathlib import Path

mode, args = sys.argv[1], sys.argv[2:]
if args == ["--version"]:
    print("codex-cli 9.9.9")
    sys.exit(0)
if args == ["login", "status"]:
    print(os.environ.get("FAKE_CODEX_LOGIN", "Logged in using ChatGPT"), file=sys.stderr)
    sys.exit(0)

home = Path(os.environ["CODEX_HOME"])
assert (home / "auth.json").is_symlink(), "the login must be a link, never a copy"
agents_md = home / "AGENTS.md"
found = agents_md.read_text() if agents_md.exists() else None
assert found == os.environ.get("FAKE_CODEX_AGENTS_MD"), f"wrong instructions: {found}"
for needed in ("--json", "--ephemeral"):
    assert needed in args, f"{needed} is missing"
assert args[args.index("--sandbox") + 1] == "workspace-write"
assert not {"OPENAI_API_KEY", "CODEX_API_KEY"} & set(os.environ), "an API key would be billed"
work = Path(args[args.index("-C") + 1])


def emit(type_: str, **fields) -> None:
    print(json.dumps({"type": type_, **fields}), flush=True)


emit("thread.started", thread_id="t1")
emit("turn.started")
if mode == "hang":
    time.sleep(60)
if mode == "crash":
    sys.exit("panicked")
if mode in ("fail", "limit"):
    text = "You've hit your usage limit." if mode == "limit" else "stream disconnected"
    emit("turn.failed", error={"message": text})
    sys.exit(1)
if mode == "fix":
    bug = Path(__file__).parents[1] / "examples/codex/bugs/monthly-drift/fixed"
    shutil.copytree(bug, work, dirs_exist_ok=True)
emit("item.completed", item={"id": "i1", "type": "agent_message", "text": "Done."})
usage = {"input_tokens": 100, "cached_input_tokens": 60, "output_tokens": 9}
emit("turn.completed", usage=usage)
