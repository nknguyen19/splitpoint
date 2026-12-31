"""Stands in for the `agy` binary: python fake_agy.py MODE [agy args...].

MODE is what the fake agent does: `fix` writes the files that its prompt holds as JSON, `nothing`
changes no file, `fail` and `limit` end with an error, `crash` stops halfway, `peek` reports what it
has in its home folder.
"""

import json
import os
import sys
from pathlib import Path

mode, args = sys.argv[1], sys.argv[2:]
if args == ["--version"]:
    print("9.9.9")
    sys.exit(0)
gemini = Path.home() / ".gemini"
token = gemini / "antigravity-cli/antigravity-oauth-token-unified"
if args == ["models"]:
    if not token.exists() or not (gemini / "antigravity-unified-session").exists():
        sys.exit("Error: Please sign in to view available models.")
    print("gemini-x-high\tGemini X (High)\ngemini-y-low\tGemini Y (Low)")
    sys.exit(0)

prompt = args[args.index("-p") + 1]
assert args[args.index("--output-format") + 1] == "stream-json"
assert "--no-server" in args, "the shared server would have the user's settings"
settings = json.loads((gemini / "antigravity-cli/settings.json").read_text())
assert settings["enableTelemetry"] is False
assert settings["enableTerminalSandbox"] is False, "a sandbox can't start inside a sandbox"
assert settings["agentMode"] == "", "the default, Auto, turns that sandbox on again"
assert settings["permissions"]["allow"], "each edit would wait for an answer"


def emit(event: str, **fields) -> None:
    print(json.dumps({"event": event, event: fields}), flush=True)


def say(text: str) -> None:
    usage = {"input_tokens": 40, "output_tokens": 9, "thinking_tokens": 4, "cache_read_tokens": 60}
    emit("step_update", state="DONE", step_type="agent_response", text_delta=text, usage=usage)


emit("init", model=args[args.index("--model") + 1])
if mode == "crash":
    say("Looking.")
    sys.exit("panicked")
if mode in ("fail", "limit"):
    text = "RESOURCE_EXHAUSTED: weekly limit" if mode == "limit" else "it went wrong"
    emit("result", status="ERROR", error=text)
    sys.exit(1)
if mode == "fix":
    for name, text in json.loads(prompt).items():
        Path(name).write_text(text)
if mode == "peek":
    files = [str(p.relative_to(gemini)) for p in gemini.rglob("*") if p.is_file()]
    say(json.dumps({"files": sorted(files), "keys": [k for k in os.environ if "KEY" in k]}))
else:
    say("Done.")
emit("result", status="SUCCESS", response="Done.")
