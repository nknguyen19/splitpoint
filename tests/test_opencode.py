import getpass
import json
import sys
import time
from pathlib import Path

import pytest

from examples.codex.projects import BUGS
from examples.opencode.agent import EventParser, make_agent
from splitpoint import Recorder
from splitpoint.errors import HarnessAbort, UsageLimitReached
from splitpoint.runner import load_tasks

ROOT = Path(__file__).resolve().parents[1]
FAKE = str(ROOT / "tests" / "fake_opencode.py")
TASK = next(
    t.task for t in load_tasks(ROOT / "examples/codex/tasks") if t.task.id == "monthly-drift"
)
WORK = Path("/tmp/work")
needs_mac = pytest.mark.skipif(sys.platform != "darwin", reason="the sandbox is macOS only")


def recorder() -> Recorder:
    return Recorder(run_id="r1", task_id="monthly-drift", sample_index=0)


def parse(*events: dict) -> Recorder:
    rec = recorder()
    parser = EventParser(rec, "opencode/x-free", WORK)
    for e in events:
        parser.feed(e)
    return rec


def tool(name: str, **state) -> dict:
    return {"type": "tool_use", "part": {"tool": name, "state": {"status": "completed", **state}}}


def text(words: str) -> dict:
    return {"type": "text", "part": {"text": words}}


def finish(reason: str = "tool-calls") -> dict:
    tokens = {"input": 40, "output": 9, "reasoning": 5, "cache": {"read": 60, "write": 2}}
    return {"type": "step_finish", "part": {"reason": reason, "cost": 0, "tokens": tokens}}


def agent(mode: str, tmp_path: Path):
    # `python` is the one the connector puts in the sandbox.
    fake = ["python", FAKE, mode]
    return make_agent({"opencode_bin": fake, "patches": str(tmp_path / "patches")})


def test_a_model_call_comes_before_its_tools_and_has_its_tokens():
    rec = parse(text("Looking."), tool("read", input={}, output="x"), finish(), finish("stop"))
    assert [(s.kind, s.turn) for s in rec.steps] == [
        ("llm_call", 1),
        ("tool_call", 1),
        ("llm_call", 2),
    ]
    call = rec.steps[0]
    assert (call.text, call.model) == ("Looking.", "opencode/x-free")
    assert (call.input_tokens, call.output_tokens) == (40, 14)
    assert (call.cache_read_tokens, call.cache_write_tokens) == (60, 2)


def test_a_command_is_recorded_without_its_work_folder_and_description():
    args = {"command": "cat /tmp/work/a.py", "description": "Show a.py"}
    done = {"metadata": {"metadata": {"exit": 1}}}
    rec = parse(tool("shell", input=args, output="/tmp/work/a.py\n", **done), finish())
    step = rec.steps[1]
    assert (step.name, step.args) == ("shell", {"command": "cat ./a.py"})
    assert step.result == {"exit_code": 1, "output": "./a.py\n"}
    assert step.raw_args == args
    assert step.is_error


def test_a_refused_tool_is_an_error():
    rec = parse(
        tool("edit", input={"path": "/tmp/work/a.py"}, status="error", error="no"), finish()
    )
    step = rec.steps[1]
    assert (step.args, step.result, step.is_error) == ({"path": "./a.py"}, "no", True)


@needs_mac
def test_a_fix_passes_and_its_patch_is_saved(tmp_path):
    fixed = BUGS / "monthly-drift/fixed"
    files = {str(p.relative_to(fixed)): p.read_text() for p in fixed.rglob("*.py")}
    task = TASK.model_copy(update={"input": json.dumps(files)})
    answer = agent("fix", tmp_path).run(task, recorder())
    assert json.loads(answer) == {"fixed": True, "failed": [], "broke": []}
    assert "+++ b/events/rules.py" in (tmp_path / "patches/r1/monthly-drift-0.patch").read_text()


@needs_mac
def test_no_fix_fails(tmp_path):
    assert json.loads(agent("nothing", tmp_path).run(TASK, recorder()))["fixed"] is False


@needs_mac
def test_the_agent_cannot_see_or_change_anything_outside_its_project(tmp_path, monkeypatch):
    monkeypatch.setenv("SOME_API_KEY", "secret")
    rec = recorder()
    agent("peek", tmp_path).run(TASK, rec)
    seen = json.loads(rec.steps[0].text)
    for what in ("read", "list", "write", "write_temp"):
        assert seen[what] == "PermissionError", what
    assert seen["write_home"] == "got 1"  # its own, empty home folder
    assert getpass.getuser() not in json.dumps(seen)
    assert "secret" not in json.dumps(seen)
    assert "passed" in seen["pytest"] and "Warning" not in seen["pytest"], seen["pytest"]
    assert seen["here_document"] == "hello"
    assert "error" not in seen["git"].lower(), seen["git"]


@needs_mac
def test_an_error_is_not_a_failed_fix(tmp_path):
    with pytest.raises(RuntimeError, match="it went wrong"):
        agent("fail", tmp_path).run(TASK, recorder())
    with pytest.raises(RuntimeError, match="panicked"):
        agent("crash", tmp_path).run(TASK, recorder())


@needs_mac
def test_a_used_up_free_limit_stops_the_whole_run(tmp_path):
    with pytest.raises(UsageLimitReached):
        agent("limit", tmp_path).run(TASK, recorder())


@needs_mac
def test_a_hung_opencode_is_stopped(tmp_path):
    task = TASK.model_copy(deep=True)
    task.budget.max_seconds = 0.5
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        agent("hang", tmp_path).run(task, recorder())
    assert time.monotonic() - start < 20


@needs_mac
def test_metadata_names_the_version(tmp_path):
    assert agent("fix", tmp_path).metadata()["opencode_version"] == "opencode v9.9.9"


def test_without_the_mac_sandbox_it_refuses_to_run(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(HarnessAbort, match="macOS"):
        make_agent({"opencode_bin": ["opencode"]})


@needs_mac
def test_a_missing_opencode_is_named():
    with pytest.raises(HarnessAbort, match="no-such-opencode"):
        make_agent({"opencode_bin": "no-such-opencode"})
