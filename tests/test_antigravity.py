import json
import sys
from pathlib import Path

import pytest

from examples.antigravity.agent import EventParser, make_agent
from examples.codex.projects import BUGS
from splitpoint import Recorder
from splitpoint.errors import HarnessAbort, UsageLimitReached
from splitpoint.runner import load_tasks

ROOT = Path(__file__).resolve().parents[1]
FAKE = str(ROOT / "tests" / "fake_agy.py")
TASK = next(
    t.task for t in load_tasks(ROOT / "examples/codex/tasks") if t.task.id == "monthly-drift"
)
WORK = Path("/tmp/work")
needs_mac = pytest.mark.skipif(sys.platform != "darwin", reason="the sandbox is macOS only")


def recorder() -> Recorder:
    return Recorder(run_id="r1", task_id="monthly-drift", sample_index=0)


def parse(*updates: dict) -> Recorder:
    rec = recorder()
    parser = EventParser(rec, "gemini-x-high", WORK)
    for u in updates:
        parser.feed({"event": "step_update", "step_update": u})
    return rec


def says(text: str, state: str = "DONE") -> dict:
    usage = {"input_tokens": 40, "output_tokens": 9, "thinking_tokens": 4, "cache_read_tokens": 60}
    done = {"usage": usage} if state == "DONE" else {}
    return {"step_type": "agent_response", "state": state, "text_delta": text, **done}


def tool(name: str, state: str = "DONE", **info) -> dict:
    return {"step_type": "tool", "state": state, "tool_name": name, "tool_info": info}


def login(tmp_path: Path) -> Path:
    """A login folder as agy leaves it, with things of the user's that must stay out."""
    gemini = tmp_path / "login/.gemini"
    (gemini / "antigravity-cli").mkdir(parents=True)
    (gemini / "antigravity-cli/antigravity-oauth-token-unified").write_text("{}")
    (gemini / "antigravity-unified-session").touch()
    (gemini / "GEMINI.md").write_text("Always answer in rhyme.")
    return tmp_path / "login"


def agent(mode: str, tmp_path: Path, **config):
    config = {"login_home": str(login(tmp_path)), "model": "gemini-x-high"} | config
    fake = ["python", FAKE, mode]
    return make_agent({"agy_bin": fake, "patches": str(tmp_path / "patches")} | config)


def test_a_reply_in_parts_is_one_model_call_before_its_tools():
    rec = parse(says("Look", "ACTIVE"), says("ing."), tool("read_file", parameters={}, output="x"))
    assert [(s.kind, s.turn) for s in rec.steps] == [("llm_call", 1), ("tool_call", 1)]
    call = rec.steps[0]
    assert (call.text, call.model) == ("Looking.", "gemini-x-high")
    assert (call.input_tokens, call.output_tokens, call.cache_read_tokens) == (40, 9, 60)


def test_a_tool_that_only_started_is_not_a_step():
    assert parse(tool("run_command", "ACTIVE", parameters={"CommandLine": "ls"})).steps == []


def test_a_failed_command_is_an_error_with_its_exit_code():
    output = "Command exited with code 3.\n\nCommand output:\n/tmp/work/a.py\r\n"
    args = {"CommandLine": "cat /tmp/work/a.py"}
    step = parse(tool("run_command", parameters=args, output=output)).steps[0]
    assert (step.name, step.args) == ("run_command", {"CommandLine": "cat ./a.py"})
    assert step.is_error and "./a.py\n" in step.result and step.raw_args == args


def test_a_refused_tool_is_an_error():
    error = {"type": "TOOL_ERROR", "message": "target content not found"}
    args = {"Path": "/tmp/work/a.py"}
    step = parse(tool("edit_file", "ERROR", parameters=args, error=error)).steps[0]
    assert (step.args, step.is_error) == ({"Path": "./a.py"}, True)
    assert step.result == "target content not found"


def test_a_sandbox_clash_stops_the_run_and_is_not_the_agents_failure():
    output = "Command output:\nsandbox-exec: sandbox_apply: Operation not permitted\r\n"
    with pytest.raises(HarnessAbort, match="sandbox"):
        parse(tool("run_command", parameters={"CommandLine": "ls"}, output=output))


@needs_mac
def test_a_fix_passes_and_its_patch_is_saved(tmp_path):
    fixed = BUGS / "monthly-drift/fixed"
    files = {str(p.relative_to(fixed)): p.read_text() for p in fixed.rglob("*.py")}
    task = TASK.model_copy(update={"input": json.dumps(files)})
    answer = agent("fix", tmp_path).run(task, recorder())
    assert json.loads(answer) == {"fixed": True, "failed": [], "broke": []}
    assert "+++ b/events/rules.py" in (tmp_path / "patches/r1/monthly-drift-0.patch").read_text()


@needs_mac
def test_the_agent_gets_the_login_and_nothing_else_of_the_user(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "would be billed")
    rec = recorder()
    agent("peek", tmp_path).run(TASK, rec)
    assert json.loads(rec.steps[0].text) == {
        "files": [
            "antigravity-cli/antigravity-oauth-token-unified",
            "antigravity-cli/settings.json",
            "antigravity-unified-session",
        ],
        "keys": [],
    }


@needs_mac
def test_an_error_is_not_a_failed_fix(tmp_path):
    with pytest.raises(RuntimeError, match="it went wrong"):
        agent("fail", tmp_path / "a").run(TASK, recorder())
    with pytest.raises(RuntimeError, match="panicked"):
        agent("crash", tmp_path / "b").run(TASK, recorder())


@needs_mac
def test_a_used_up_limit_stops_the_whole_run(tmp_path):
    with pytest.raises(UsageLimitReached):
        agent("limit", tmp_path).run(TASK, recorder())


@needs_mac
def test_it_stops_before_the_run_without_a_login_or_with_an_unknown_model(tmp_path):
    with pytest.raises(HarnessAbort, match="login.sh"):
        agent("fix", tmp_path / "a", login_home=str(tmp_path / "none"))
    with pytest.raises(HarnessAbort, match="gemini-z.*gemini-x-high, gemini-y-low"):
        agent("fix", tmp_path / "b", model="gemini-z")
