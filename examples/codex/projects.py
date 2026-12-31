"""The projects with a bug, and what each coding agent needs to try them.

That is a fresh copy of the project, a way to run the agent, and the marking of its fix.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from splitpoint import Recorder, Task

BUGS = Path(__file__).parent / "bugs"
_FAILED_TEST = re.compile(r"^(?:FAILED|ERROR) (\S+)", re.MULTILINE)


def data_hash() -> str:
    files = sorted(p for p in BUGS.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    data = b"".join(str(p.relative_to(BUGS)).encode() + p.read_bytes() for p in files)
    return hashlib.sha256(data).hexdigest()[:12]


def try_bug(task: Task, rec: Recorder, patches: Path, agent: Callable[[Path], None]) -> str:
    """Lets `agent` work in a fresh copy of the project, saves its patch and marks its fix."""
    bug = BUGS / task.id
    with tempfile.TemporaryDirectory(prefix="bug-") as tmp:
        work = Path(tmp).resolve() / "project"
        shutil.copytree(bug / "repo", work, ignore=shutil.ignore_patterns("__pycache__"))
        _git(work, "init", "-q")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "start")
        agent(work)
        _git(work, "add", "-A")
        patch = patches / rec.run_id / f"{rec.task_id}-{rec.sample_index}.patch"
        patch.parent.mkdir(parents=True, exist_ok=True)
        patch.write_text(_git(work, "diff", "--cached"))
        return json.dumps(grade(work, bug))


def run_cli(
    argv: list[str], env: dict[str, str], cwd: Path, timeout_s: float, feed: Callable[[dict], None]
) -> str:
    """Gives `feed` each JSON line the program prints. Returns the end of its error output."""
    timed_out = threading.Event()
    with tempfile.TemporaryFile("w+") as stderr:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=stderr,
            text=True,
            env=env,
            cwd=cwd,
            start_new_session=True,
        )
        timer = threading.Timer(timeout_s, lambda: (timed_out.set(), _kill(proc)))
        timer.start()
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                if line.strip():
                    feed(json.loads(line))
            proc.wait()
        except BaseException:
            _kill(proc)
            raise
        finally:
            timer.cancel()
        stderr.seek(0)
        err_tail = stderr.read()[-2000:]
    if timed_out.is_set():
        raise TimeoutError(f"the agent ran longer than {timeout_s}s")
    return err_tail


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


def _kill(proc: subprocess.Popen) -> None:
    # The program may have started others (npm's `codex` does), so stop the whole group.
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    proc.wait()


def _git(work: Path, *args: str) -> str:
    who = ["-c", "user.name=test", "-c", "user.email=test@localhost", "-c", "commit.gpgsign=false"]
    r = subprocess.run(["git", *who, *args], cwd=work, check=True, capture_output=True, text=True)
    return r.stdout
