"""Runs Google's Antigravity CLI, `agy`, on the bug projects of examples/codex.

Exists to compare it with other coding agents on an Antigravity plan. Sign in once with `login.sh`.
Config keys: agy_bin, model, login_home (where login.sh keeps the login), patches (the folder that
keeps each sample's patch).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from examples.codex.projects import data_hash, run_cli, try_bug
from examples.sandbox import Sandbox, find_program
from splitpoint import Recorder, Task
from splitpoint.errors import HarnessAbort, UsageLimitReached

DEFAULT_MODEL = "gemini-helium-high"
LOGIN_HOME = "~/.local/share/splitpoint/antigravity-home"
_LOGIN_FILES = ("antigravity-unified-session", "antigravity-cli/antigravity-oauth-token-unified")
# All is allowed that the sandbox around agy allows: nobody is there to answer.
SETTINGS = {
    "enableTelemetry": False,
    "enableTerminalSandbox": False,  # its own can't start inside ours
    "agentMode": "",  # the default, Auto, turns that sandbox on again
    "permissions": {
        "allow": ["command(*)", "read_file(*)", "write_file(*)"],
        "deny": ["read_url(*)", "execute_url(*)"],
    },
}
_LIMIT = re.compile(r"RESOURCE_EXHAUSTED|quota|\b429\b|exhausted your capacity|rate.?limit", re.I)
_EXIT_CODE = re.compile(r"^Command exited with code (\d+)\.", re.MULTILINE)


class AntigravityAgent:
    def __init__(self, agy_bin: list[str], model: str, login_home: Path, patches: Path):
        self.model = model
        self.login = login_home / ".gemini"
        self.patches = patches
        self.sandbox = Sandbox(agy_bin, {})
        self._check_model()

    def _check_model(self) -> None:
        if not all((self.login / name).exists() for name in _LOGIN_FILES):
            raise HarnessAbort("not signed in to Antigravity: run examples/antigravity/login.sh")
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp).resolve()
            argv, env = self._command(box, "models")
            r = subprocess.run(
                argv, cwd=box, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True
            )
        models = [line.split("\t")[0] for line in r.stdout.splitlines() if "\t" in line]
        if self.model not in models:
            offer = ", ".join(models) or r.stderr.strip()[-300:]
            raise HarnessAbort(f"no model {self.model} on this plan, which has: {offer}")

    def _command(self, box: Path, *args: str) -> tuple[list[str], dict[str, str]]:
        gemini = box / "home/.gemini"
        (gemini / "antigravity-cli").mkdir(parents=True)
        for name in _LOGIN_FILES:
            shutil.copy(self.login / name, gemini / name)
        (gemini / "antigravity-cli/settings.json").write_text(json.dumps(SETTINGS))
        return self.sandbox.command(box, *args)

    def metadata(self) -> dict[str, Any]:
        return {
            "backend": "antigravity",
            "agy_version": self.sandbox.version,
            "data_hash": data_hash(),
        }

    def run(self, task: Task, rec: Recorder) -> str:
        return try_bug(task, rec, self.patches, lambda work: self._agy(task, rec, work))

    def _agy(self, task: Task, rec: Recorder, work: Path) -> None:
        options = ("--output-format", "stream-json", "--no-server", "--model", self.model)
        argv, env = self._command(work.parent, "-p", task.input, *options)
        parser = EventParser(rec, self.model, work)
        err_tail = run_cli(argv, env, work, task.budget.max_seconds or 900, parser.feed)
        if not parser.done:
            raise RuntimeError(f"agy ended without finishing its turn. stderr: {err_tail}")


class EventParser:
    """Turns `agy -p --output-format stream-json` events into Recorder calls."""

    def __init__(self, rec: Recorder, model: str, work: Path):
        self.rec = rec
        self.model = model
        self.work = str(work)
        self.text = ""
        self.done = False

    def feed(self, e: dict[str, Any]) -> None:
        if e["event"] == "step_update":
            self._step(e["step_update"])
        elif e["event"] == "result":
            if e["result"]["status"] != "SUCCESS":
                text = e["result"].get("error") or str(e["result"])
                raise (UsageLimitReached if _LIMIT.search(text) else RuntimeError)(text)
            self.done = True

    def _step(self, step: dict[str, Any]) -> None:
        if step["step_type"] == "agent_response":
            self.text += step.get("text_delta", "")
            if step["state"] == "DONE":
                self._model_call(step["usage"])
        elif step["step_type"] == "tool" and step["state"] in ("DONE", "ERROR"):
            self._tool(step["tool_name"], step["tool_info"])

    def _model_call(self, usage: dict[str, int]) -> None:
        self.rec.llm_call(
            self.model,
            usage["input_tokens"],
            usage["output_tokens"],
            cache_read_tokens=usage["cache_read_tokens"],
            text=self.text or None,
        )
        self.text = ""

    def _tool(self, name: str, info: dict[str, Any]) -> None:
        args = info["parameters"]
        error = info.get("error")
        output = error["message"] if error else info.get("output", "").replace("\r\n", "\n")
        if "sandbox_apply: Operation not permitted" in output:
            raise HarnessAbort("agy started its own sandbox, so its commands can't run")
        code = _EXIT_CODE.search(output) if name == "run_command" else None
        self.rec.tool_call(
            name,
            {k: self._local(v) for k, v in args.items()},
            self._local(output),
            is_error=bool(error) or (code is not None and code[1] != "0"),
            raw_args=args,
        )

    def _local(self, value: Any) -> Any:
        return value.replace(self.work, ".") if isinstance(value, str) else value


def make_agent(config: dict[str, Any]) -> AntigravityAgent:
    return AntigravityAgent(
        agy_bin=find_program(config.get("agy_bin", "agy"), "agy_bin"),
        model=config.get("model", DEFAULT_MODEL),
        login_home=Path(config.get("login_home", LOGIN_HOME)).expanduser(),
        patches=Path(config.get("patches", ".splitpoint/patches")),
    )
