"""Runs the Codex CLI on small projects with a bug, and answers with what hidden tests say.

Exists to compare Codex versions or settings on a ChatGPT login, with no per-token bill. Config
keys: codex_bin, model, effort, agents_md (text Codex reads as its AGENTS.md), patches (the folder
that keeps each sample's patch).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from splitpoint import Recorder, Task
from splitpoint.errors import HarnessAbort, UsageLimitReached

BUGS = Path(__file__).parent / "bugs"
DEFAULT_MODEL = "gpt-6-luna"
# Either key would be billed per token instead of using the ChatGPT login.
_DROPPED_ENV = ("OPENAI_API_KEY", "CODEX_API_KEY")
# Linked, not copied: Codex follows the link, so a refreshed login lands in the real file, and
# the shared locks stop two Codexes from refreshing it at once.
_LOGIN_FILES = ("auth.json", "auth.lock", "auth.json.lock")
_NOT_STEPS = ("reasoning", "todo_list", "error")
_FAILED_TEST = re.compile(r"^(?:FAILED|ERROR) (\S+)", re.MULTILINE)


class CodexAgent:
    def __init__(
        self, codex_bin: Sequence[str], model: str, effort: str, agents_md: str, patches: Path
    ):
        self.codex_bin = list(codex_bin)
        self.model = model
        self.effort = effort
        self.patches = patches
        # An empty Codex folder keeps the user's own instructions, skills and settings out.
        self.home = tempfile.TemporaryDirectory(prefix="codex-home-")
        mine = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        for name in _LOGIN_FILES:
            (Path(self.home.name) / name).symlink_to(mine / name)
        if agents_md:
            (Path(self.home.name) / "AGENTS.md").write_text(agents_md)

    def check_login(self) -> None:
        out = self._output("login", "status")
        if "Logged in using ChatGPT" not in out:
            raise HarnessAbort(f"Codex must be logged in with ChatGPT; it says: {out.strip()}")

    def _env(self) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if k not in _DROPPED_ENV}
        # The agent's `python` is this one, which has pytest.
        env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}"
        env["CODEX_HOME"] = self.home.name
        return env

    def _output(self, *args: str) -> str:
        argv = [*self.codex_bin, *args]
        r = subprocess.run(argv, capture_output=True, text=True, timeout=60, env=self._env())
        return r.stdout + r.stderr

    def metadata(self) -> dict[str, Any]:
        files = sorted(p for p in BUGS.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
        data = b"".join(str(p.relative_to(BUGS)).encode() + p.read_bytes() for p in files)
        return {
            "backend": "codex",
            "codex_version": self._output("--version").strip(),
            "data_hash": hashlib.sha256(data).hexdigest()[:12],
        }

    def run(self, task: Task, rec: Recorder) -> str:
        bug = BUGS / task.id
        with tempfile.TemporaryDirectory(prefix="codex-") as tmp:
            work = Path(tmp).resolve() / "project"
            shutil.copytree(bug / "repo", work, ignore=shutil.ignore_patterns("__pycache__"))
            _git(work, "init", "-q")
            _git(work, "add", "-A")
            _git(work, "commit", "-q", "-m", "start")
            self._codex(task, rec, work)
            _git(work, "add", "-A")
            self._save_patch(rec, _git(work, "diff", "--cached"))
            return json.dumps(grade(work, bug))

    def _save_patch(self, rec: Recorder, patch: str) -> None:
        path = self.patches / rec.run_id / f"{rec.task_id}-{rec.sample_index}.patch"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(patch)

    def _codex(self, task: Task, rec: Recorder, work: Path) -> None:
        argv = [
            *self.codex_bin,
            "exec",
            "--json",
            "--ephemeral",
            "--sandbox",
            "workspace-write",
            "-C",
            str(work),
            "-m",
            self.model,
            "-c",
            f'model_reasoning_effort="{self.effort}"',
            "-c",
            'web_search="disabled"',
            task.input,
        ]
        parser = EventParser(rec, self.model, self.effort, work)
        timeout_s = task.budget.max_seconds or 900
        timed_out = threading.Event()
        with tempfile.TemporaryFile("w+") as stderr:
            proc = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=stderr,
                text=True,
                env=self._env(),
                start_new_session=True,
            )
            timer = threading.Timer(timeout_s, lambda: (timed_out.set(), _kill(proc)))
            timer.start()
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    if line.strip():
                        parser.feed(json.loads(line))
                proc.wait()
            except BaseException:
                _kill(proc)
                raise
            finally:
                timer.cancel()
            stderr.seek(0)
            err_tail = stderr.read()[-2000:]
        if timed_out.is_set():
            raise TimeoutError(f"codex exec ran longer than {timeout_s}s")
        if not parser.done:
            raise RuntimeError(f"codex exec ended without finishing its turn. stderr: {err_tail}")


class EventParser:
    """Turns `codex exec --json` events into Recorder calls.

    Codex doesn't report single model calls. So each message it writes starts a turn, and the
    tokens of the whole session go on the last one.
    """

    def __init__(self, rec: Recorder, model: str, effort: str, work: Path):
        self.rec = rec
        self.model = model  # as asked for: the events don't say which model answered
        self.effort = effort
        self.work = str(work)
        self.message: str | None = None
        self.done = False

    def feed(self, e: dict[str, Any]) -> None:
        kind = e.get("type")
        if kind == "item.completed":
            self._item(e["item"])
        elif kind == "turn.completed":
            usage = e["usage"]
            cached = usage["cached_input_tokens"]
            self._model_call(usage["input_tokens"] - cached, usage["output_tokens"], cached)
            self.done = True
        elif kind == "turn.failed":
            text = e["error"]["message"]
            if "usage limit" in text.lower():
                raise UsageLimitReached(text)
            raise RuntimeError(f"codex exec failed: {text}")

    def _item(self, item: dict[str, Any]) -> None:
        kind = item["type"]
        if kind in _NOT_STEPS:
            return
        if self.message is not None:
            self._model_call(0, 0, 0)
        if kind == "agent_message":
            self.message = item["text"]
        elif kind == "command_execution":
            self.rec.tool_call(
                "shell",
                {"command": self._local(_without_shell(item["command"]))},
                {
                    "exit_code": item["exit_code"],
                    "output": self._local(item["aggregated_output"]),
                },
                is_error=item["status"] != "completed",
                raw_args={"command": item["command"]},
            )
        elif kind == "file_change":
            files = sorted(f"{c['kind']} {self._local(c['path'])}" for c in item["changes"])
            self.rec.tool_call(
                "edit",
                {"files": [f.replace(" ./", " ") for f in files]},
                None,
                is_error=item["status"] != "completed",
            )
        else:
            self.rec.tool_call(kind, {}, item)

    def _model_call(self, fresh: int, output: int, cached: int) -> None:
        self.rec.llm_call(
            self.model,
            fresh,
            output,
            cache_read_tokens=cached,
            text=self.message,
            effort=self.effort,
        )
        self.message = None

    def _local(self, text: str) -> str:
        return text.replace(self.work, ".")


def grade(work: Path, bug: Path) -> dict[str, Any]:
    """Runs the hidden tests, then the project's own ones as they were before the agent's edits."""
    # Copied in only now, so the agent never has them in its folder.
    shutil.copytree(bug / "hidden", work / "hidden")
    failed = run_tests(work, "hidden")
    shutil.rmtree(work / "tests", ignore_errors=True)
    shutil.copytree(bug / "repo/tests", work / "tests")
    broke = run_tests(work, "tests")
    return {"fixed": not failed and not broke, "failed": failed, "broke": broke}


def run_tests(work: Path, folder: str, timeout_s: float = 60) -> list[str]:
    """The names of the failed tests. A file that can't be imported counts as one failed test."""
    # Plain `pytest`, as an agent may call it: `python -m pytest` would hide a missing path.
    pytest = str(Path(sys.executable).parent / "pytest")
    argv = [pytest, "-q", "--tb=no", "-rfE", "-p", "no:cacheprovider"]
    try:
        r = subprocess.run(
            [*argv, folder], cwd=work, capture_output=True, text=True, timeout=timeout_s
        )
    except subprocess.TimeoutExpired:
        return ["timed out"]  # a fix that loops forever is a failed fix
    failed = sorted(name.split("::")[-1] for name in _FAILED_TEST.findall(r.stdout))
    if r.returncode not in (0, 1, 2) or bool(failed) != bool(r.returncode):
        raise RuntimeError(f"pytest did not run the tests: {r.stdout[-1000:]}{r.stderr[-1000:]}")
    return failed


def make_agent(config: dict[str, Any]) -> CodexAgent:
    codex_bin = config.get("codex_bin", "codex")
    agent = CodexAgent(
        codex_bin=[codex_bin] if isinstance(codex_bin, str) else codex_bin,
        model=config.get("model", DEFAULT_MODEL),
        effort=config.get("effort", "medium"),
        agents_md=config.get("agents_md", ""),
        patches=Path(config.get("patches", ".splitpoint/patches")),
    )
    agent.check_login()
    return agent


def _kill(proc: subprocess.Popen) -> None:
    # The npm `codex` starts the real program as a child, so stop the whole group.
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    proc.wait()


def _git(work: Path, *args: str) -> str:
    who = ["-c", "user.name=test", "-c", "user.email=test@localhost", "-c", "commit.gpgsign=false"]
    r = subprocess.run(["git", *who, *args], cwd=work, check=True, capture_output=True, text=True)
    return r.stdout


def _without_shell(command: str) -> str:
    """`/bin/zsh -lc 'ls'` → `ls`."""
    try:
        parts = shlex.split(command)
    except ValueError:
        return command
    if len(parts) == 3 and parts[1] in ("-lc", "-c") and parts[0].endswith("sh"):
        return parts[2]
    return command
