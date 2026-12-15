"""Stands in for the `claude` binary: prints a recorded stream-json fixture.

Usage: python fake_claude.py FIXTURE [claude args...]. Set FAKE_CLAUDE_SLEEP to hang (seconds)
before printing, or FAKE_CLAUDE_SLEEP_AFTER to hang after printing.
"""

import json
import os
import sys
import time

fixture = sys.argv[1]
if "--version" in sys.argv:
    print("9.9.9 (Claude Code)")
    sys.exit(0)
time.sleep(float(os.environ.get("FAKE_CLAUDE_SLEEP", "0")))
with open(fixture) as f:
    lines = f.readlines()
for line in lines:
    event = json.loads(line)
    if event.get("subtype") == "init" and "ANTHROPIC_API_KEY" in os.environ:
        event["apiKeySource"] = "ANTHROPIC_API_KEY"
    print(json.dumps(event), flush=True)
time.sleep(float(os.environ.get("FAKE_CLAUDE_SLEEP_AFTER", "0")))
