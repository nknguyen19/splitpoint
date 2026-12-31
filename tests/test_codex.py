import json
import shutil
import sys
import time
from pathlib import Path

import pytest

from examples.codex.agent import EventParser, make_agent
from examples.codex.projects import BUGS, grade, run_tests
from splitpoint import Recorder
from splitpoint.errors import HarnessAbort, UsageLimitReached
from splitpoint.runner import load_tasks

ROOT = Path(__file__).resolve().parents[1]
FAKE = str(ROOT / "tests" / "fake_codex.py")
TASKS = {t.task.id: t.task for t in load_tasks(ROOT / "examples/codex/tasks")}
WORK = Path("/tmp/work")


def recorder() -> Recorder:
    return Recorder(run_id="r1", task_id="monthly-drift", sample_index=0)


def parse(*events: dict) -> Recorder:
    rec = recorder()
    parser = EventParser(rec, "gpt-x", "medium", WORK)
    for e in events:
        parser.feed(e)
    return rec


def item(type_: str, **fields) -> dict:
    return {"type": "item.completed", "item": {"id": "i", "type": type_, **fields}}


def agent(mode: str, tmp_path: Path, **config):
    config |= {"codex_bin": [sys.executable, FAKE, mode], "patches": str(tmp_path / "patches")}
    return make_agent(config)


def test_a_command_is_recorded_without_its_shell_and_work_folder():
    rec = parse(
        item(
            "command_execution",
            command="/bin/zsh -lc 'cat /tmp/work/a.py && ls'",
            aggregated_output="/tmp/work/a.py\n",
            exit_code=0,
            status="completed",
        )
    )
    step = rec.steps[0]
    assert (step.name, step.args) == ("shell", {"command": "cat ./a.py && ls"})
    assert step.result == {"exit_code": 0, "output": "./a.py\n"}
    assert step.raw_args == {"command": "/bin/zsh -lc 'cat /tmp/work/a.py && ls'"}
    assert not step.is_error


def test_a_failed_command_is_an_error():
    rec = parse(
        item(
            "command_execution",
            command="false",
            aggregated_output="",
            exit_code=1,
            status="failed",
        )
    )
    assert rec.steps[0].is_error


def test_a_file_change_names_the_files():
    changes = [{"path": "/tmp/work/b.py", "kind": "update"}, {"path": "a.py", "kind": "add"}]
    rec = parse(item("file_change", changes=changes, status="completed"))
    assert rec.steps[0].name == "edit"
    assert rec.steps[0].args == {"files": ["add a.py", "update b.py"]}


def test_a_message_opens_the_turn_of_the_tools_after_it():
    done = {"exit_code": 0, "aggregated_output": "", "status": "completed"}
    rec = parse(
        item("agent_message", text="Looking."),
        item("command_execution", command="ls", **done),
        item("agent_message", text="Done."),
        {
            "type": "turn.completed",
            "usage": {"input_tokens": 100, "cached_input_tokens": 60, "output_tokens": 9},
        },
    )
    assert [(s.kind, s.turn) for s in rec.steps] == [
        ("llm_call", 1),
        ("tool_call", 1),
        ("llm_call", 2),
    ]
    last = rec.steps[-1]
    assert (last.text, last.model) == ("Done.", "gpt-x")
    assert (last.input_tokens, last.cache_read_tokens, last.output_tokens) == (40, 60, 9)


def test_a_fix_passes_and_its_patch_is_saved(tmp_path):
    answer = agent("fix", tmp_path).run(TASKS["monthly-drift"], recorder())
    assert json.loads(answer) == {"fixed": True, "failed": [], "broke": []}
    patch = (tmp_path / "patches/r1/monthly-drift-0.patch").read_text()
    assert "+++ b/events/rules.py" in patch
    assert "test_hidden" not in patch


def test_no_fix_fails_and_names_the_tests(tmp_path):
    answer = json.loads(agent("nothing", tmp_path).run(TASKS["monthly-drift"], recorder()))
    assert answer["fixed"] is False
    assert "test_reminder_after_a_short_month" in answer["failed"]


def test_breaking_the_projects_own_tests_is_not_a_fix(tmp_path):
    bug, work = tmp_path / "bug", tmp_path / "work"
    for folder, text in {
        bug / "repo/tests": "from m import a\n\ndef test_a():\n    assert a == 1\n",
        bug / "hidden": "from m import b\n\ndef test_b():\n    assert b == 1\n",
        work / "tests": "def test_a():\n    pass\n",  # as an agent may have weakened it
    }.items():
        folder.mkdir(parents=True)
        (folder / f"test_{folder.name}.py").write_text(text)
    (work / "pyproject.toml").write_text('[tool.pytest.ini_options]\npythonpath = ["."]\n')
    (work / "m.py").write_text("a = 2\nb = 1\n")
    assert grade(work, bug) == {"fixed": False, "failed": [], "broke": ["test_a"]}


def test_extra_instructions_reach_codex_as_its_agents_md(tmp_path, monkeypatch):
    line = "Run the project's tests before you finish."
    monkeypatch.setenv("FAKE_CODEX_AGENTS_MD", line)
    assert agent("fix", tmp_path, agents_md=line).run(TASKS["monthly-drift"], recorder())


def test_a_failed_turn_is_an_error(tmp_path):
    with pytest.raises(RuntimeError, match="stream disconnected"):
        agent("fail", tmp_path).run(TASKS["monthly-drift"], recorder())


def test_a_crash_is_an_error_not_a_failed_fix(tmp_path):
    with pytest.raises(RuntimeError, match="panicked"):
        agent("crash", tmp_path).run(TASKS["monthly-drift"], recorder())


def test_a_usage_limit_stops_the_whole_run(tmp_path):
    with pytest.raises(UsageLimitReached):
        agent("limit", tmp_path).run(TASKS["monthly-drift"], recorder())


def test_a_hung_codex_is_stopped(tmp_path):
    task = TASKS["monthly-drift"].model_copy(deep=True)
    task.budget.max_seconds = 0.5
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        agent("hang", tmp_path).run(task, recorder())
    assert time.monotonic() - start < 20


def test_personal_codex_settings_stay_out_and_are_left_alone(tmp_path, monkeypatch):
    mine = tmp_path / "mine"
    mine.mkdir()
    for name in ("auth.json", "auth.lock", "AGENTS.md", "config.toml"):
        (mine / name).write_text(name)
    monkeypatch.setenv("CODEX_HOME", str(mine))
    codex = agent("fix", tmp_path)
    home = Path(codex.home.name)
    assert (home / "auth.json").resolve() == (mine / "auth.json").resolve()
    assert codex.run(TASKS["monthly-drift"], recorder())
    assert sorted(p.name for p in home.iterdir()) == ["auth.json", "auth.json.lock", "auth.lock"]
    codex.home.cleanup()
    assert sorted(p.name for p in mine.iterdir()) == [
        "AGENTS.md",
        "auth.json",
        "auth.lock",
        "config.toml",
    ]


def test_an_api_key_in_the_shell_is_not_used(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("CODEX_API_KEY", "x")
    assert agent("fix", tmp_path).run(TASKS["monthly-drift"], recorder())


def test_an_api_key_login_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_CODEX_LOGIN", "Logged in using an API key")
    with pytest.raises(HarnessAbort, match="ChatGPT"):
        agent("fix", tmp_path)


def test_metadata_names_the_version_and_the_bugs(tmp_path):
    meta = agent("fix", tmp_path).metadata()
    assert meta["codex_version"] == "codex-cli 9.9.9"
    assert len(meta["data_hash"]) == 12


@pytest.mark.parametrize("bug", sorted(p.name for p in BUGS.iterdir()))
def test_each_bug_is_real_and_its_known_fix_works(bug, tmp_path):
    assert bug in TASKS
    shutil.copytree(BUGS / bug / "repo", tmp_path / "w")
    assert run_tests(tmp_path / "w", "tests") == []  # the project's own tests miss the bug
    shutil.copytree(BUGS / bug / "hidden", tmp_path / "w/hidden")
    assert run_tests(tmp_path / "w", "hidden") != []
    shutil.copytree(BUGS / bug / "fixed", tmp_path / "w", dirs_exist_ok=True)
    assert run_tests(tmp_path / "w", "hidden") == []
    assert run_tests(tmp_path / "w", "tests") == []


def test_an_endless_loop_is_a_failed_fix(tmp_path):
    (tmp_path / "test_loop.py").write_text("def test_loop():\n    while True:\n        pass\n")
    assert run_tests(tmp_path, ".", timeout_s=3) == ["timed out"]
