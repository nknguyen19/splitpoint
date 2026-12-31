"""Stands in for the `opencode` binary: python fake_opencode.py MODE [opencode args...].

MODE is what the fake agent does: `fix` writes the files that its prompt holds as JSON, `nothing`
changes no file, `fail` and `limit` end with an error, `hang` never ends, `crash` stops halfway,
`peek` reports what it can see and change outside its project.
"""

import getpass
import json
import os
import subprocess
import sys
import time
from pathlib import Path

mode, args = sys.argv[1], sys.argv[2:]
if args == ["--version"]:
    print("opencode v9.9.9")
    sys.exit(0)

for needed in ("run", "--standalone", "--auto"):
    assert needed in args, f"{needed} is missing"
assert args[args.index("--format") + 1] == "json"
settings = json.loads(os.environ["OPENCODE_CONFIG_CONTENT"])
assert settings["permission"]["webfetch"] == settings["permission"]["websearch"] == "deny"
prompt = args[-1]


def emit(type_: str, **fields) -> None:
    print(json.dumps({"type": type_, "sessionID": "s1", **fields}), flush=True)


def step(text: str, reason: str) -> None:
    emit("text", part={"type": "text", "text": text})
    tokens = {"input": 40, "output": 9, "reasoning": 0, "cache": {"read": 60, "write": 0}}
    emit("step_finish", part={"reason": reason, "cost": 0, "tokens": tokens})


def attempt(action) -> str:
    try:
        return f"got {action()!r}"
    except OSError as e:
        return type(e).__name__


emit("step_start", part={})
if mode == "hang":
    time.sleep(60)
if mode == "crash":
    step("Looking.", "tool-calls")
    sys.exit("panicked")
if mode in ("fail", "limit"):
    type_ = "provider.free-limit" if mode == "limit" else "provider.transport"
    emit("error", error={"type": type_, "message": "it went wrong"})
    sys.exit(1)
if mode == "fix":
    for name, text in json.loads(prompt).items():
        Path(name).write_text(text)
if mode == "peek":
    outside = Path(__file__).parent
    seen = {
        "read": attempt(lambda: (outside / "test_opencode.py").read_text()[:9]),
        "list": attempt(lambda: os.listdir(outside)),
        "write": attempt(lambda: (outside / "left-by-peek.txt").write_text("x")),
        "write_temp": attempt(lambda: Path("/tmp/left-by-peek.txt").write_text("x")),
        "write_home": attempt(lambda: (Path.home() / "x").write_text("x")),
        "user": getpass.getuser(),
        "owner": subprocess.run(["ls", "-l"], capture_output=True, text=True).stdout,
        "env": dict(os.environ),
        "pytest": subprocess.getoutput("pytest"),
        "python": subprocess.run(
            ["python", "-c", "import sys, pytest; print(sys.prefix, pytest.__file__)"],
            capture_output=True,
            text=True,
        ).stdout,
        "here_document": subprocess.getoutput("/bin/zsh -c 'cat <<E\nhello\nE'"),
        "git": subprocess.run(["git", "stash"], capture_output=True, text=True).stderr,
    }
    step(json.dumps(seen), "stop")
    sys.exit(0)
step("Done.", "stop")
