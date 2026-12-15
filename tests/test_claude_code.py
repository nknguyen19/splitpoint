"""The Claude Code adapter, fed a real recorded stream; no `claude` process with a login runs."""

import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from splitpoint import BudgetExceeded, HarnessAbort, Recorder, UsageLimitReached
from splitpoint.adapters.claude_code import ClaudeCode, McpServer, StreamParser
from splitpoint.examples.toy_agent.agent import ToyClaudeCodeAgent, make_agent
from splitpoint.examples.toy_agent.mcp_server import handle
from splitpoint.examples.toy_agent.tools import TOOLS, normalize_args
from splitpoint.mcp_stdio import serve
from splitpoint.schema import Budget

HERE = Path(__file__).parent
# Recorded from a real `claude -p` run of the toy agent (fields trimmed to what the parser reads).
FIXTURE = HERE / "fixtures" / "claude_code_toy.jsonl"
SERVER = McpServer(name="toy", command=["python"], tools=["lookup", "calculator"])


def events() -> list[dict]:
    return [json.loads(line) for line in FIXTURE.read_text().splitlines()]


def recorder(**budget) -> Recorder:
    return Recorder(
        run_id="r", task_id="t", sample_index=0, budget=Budget(**budget), expected_model=None
    )


def parse(evs, rec=None):
    rec = rec or recorder()
    p = StreamParser(rec, SERVER, "medium", normalize_args)
    for e in evs:
        p.feed(e)
    return rec, p.finish(max_turns=50, json_schema=None)


def test_real_stream_becomes_an_ordered_trace():
    rec, answer = parse(events())
    assert answer == "4046 and UNKNOWN"
    shape = [(s.kind, s.turn, getattr(s, "name", None)) for s in rec.steps]
    # Claude Code ran turn 1's tools before the model call finished; they still follow it.
    assert shape == [
        ("llm_call", 1, None),
        ("tool_call", 1, "lookup"),
        ("tool_call", 1, "lookup"),
        ("tool_call", 1, "lookup"),
        ("llm_call", 2, None),
        ("tool_call", 2, "calculator"),
        ("llm_call", 3, None),
    ]
    first = rec.steps[1]
    assert first.args == {"item": "cedar-desk", "field": "price"}
    assert first.raw_args == {"item": "cedar desk", "field": "price"}
    assert first.result == {"item": "cedar-desk", "price": 289.0}
    assert rec.steps[3].is_error and not first.is_error
    assert rec.steps[0].model == "claude-sonnet-5-5" and rec.steps[0].effort == "medium"
    assert rec.steps[0].stop_reason == "tool_use"
    assert rec.steps[6].text == "4046 and UNKNOWN"


def test_output_tokens_match_claude_codes_own_total():
    rec, _ = parse(events())
    result = next(e for e in events() if e["type"] == "result")
    assert rec.usage.output_tokens == result["usage"]["output_tokens"]
    assert [s.output_tokens for s in rec.steps if s.kind == "llm_call"] == [236, 59, 13]


def with_cache_split(evs: list[dict]) -> list[dict]:
    """As Claude Code 2.1.347 reports it: all cache writes in the 1-hour cache, on message_start."""
    for e in evs:
        if e["type"] == "stream_event" and e["event"]["type"] == "message_start":
            u = e["event"]["message"]["usage"]
            written = u.get("cache_creation_input_tokens") or 0
            u["cache_creation"] = {
                "ephemeral_1h_input_tokens": written,
                "ephemeral_5m_input_tokens": 0,
            }
    return evs


def test_one_hour_cache_writes_cost_twice_the_input_price():
    rec, _ = parse(with_cache_split(events()))
    plain, _ = parse(events())
    written = rec.usage.cache_write_tokens
    assert written and rec.usage.cache_write_1h_tokens == written
    # Sonnet 5.5 input is $2 per million: 1-hour writes cost $4, not the 5-minute $2.50.
    assert rec.usage.cost_usd == pytest.approx(plain.usage.cost_usd + written * 1.50 / 1e6)


def test_plan_usage_is_recorded_from_rate_limit_events():
    rec, _ = parse(events())  # an older event: one window, at the top level
    assert rec.plan_usage == {"seven_day": 0.5}
    evs = events()
    i = next(i for i, e in enumerate(evs) if e["type"] == "rate_limit_event")
    evs[i]["rate_limit_info"] = {
        "status": "allowed",
        "rateLimitType": "five_hour",
        "unifiedWindows": {
            "five_hour": {"status": "allowed", "resetsAt": 1767225600, "utilization": 0.1},
            "seven_day": {"status": "allowed", "resetsAt": 1767225600, "utilization": 0.3},
        },
    }
    rec, _ = parse(evs)
    assert rec.plan_usage == {"five_hour": 0.1, "seven_day": 0.3}


@pytest.mark.parametrize(
    ("patch", "error"),
    [
        ({"apiKeySource": "ANTHROPIC_API_KEY"}, "would bill an API key"),
        ({"tools": ["Bash", "mcp__toy__lookup", "mcp__toy__calculator"]}, "offers tools"),
    ],
)
def test_unsafe_setup_stops_the_whole_run(patch, error):
    evs = events()
    evs[0] = {**evs[0], **patch}
    with pytest.raises(HarnessAbort, match=error):
        parse(evs)


def test_usage_limit_stops_the_whole_run():
    evs = events()
    i = next(i for i, e in enumerate(evs) if e["type"] == "rate_limit_event")
    evs[i]["rate_limit_info"]["status"] = "rejected"
    with pytest.raises(UsageLimitReached, match="seven_day"):
        parse(evs)


def test_failed_results():
    evs = events()
    evs[-1] = {**evs[-1], "subtype": "error_max_turns", "is_error": True}
    with pytest.raises(BudgetExceeded):
        parse(evs)
    evs[-1] = {**evs[-1], "subtype": "error_during_execution"}
    with pytest.raises(RuntimeError, match="error_during_execution"):
        parse(evs)
    with pytest.raises(RuntimeError, match="without a result"):
        parse(evs[:-1])


def test_budget_is_enforced_while_streaming():
    with pytest.raises(BudgetExceeded, match="max_steps"):
        parse(events(), recorder(max_steps=2))


def cc(**kw) -> ClaudeCode:
    return ClaudeCode(
        model="claude-sonnet-5-5",
        effort="medium",
        system_prompt="sys",
        server=SERVER,
        normalize_args=normalize_args,
        claude_bin=[sys.executable, str(HERE / "fake_claude.py"), str(FIXTURE)],
        **kw,
    )


def test_command_keeps_the_users_setup_out():
    argv = cc().command("q?", max_turns=7)
    for flag in ("--restricted", "--strict-mcp-config", "--no-session-persistence"):
        assert flag in argv
    assert argv[argv.index("--tools") + 1] == ""
    assert "--bare" not in argv  # --bare ignores the subscription login
    assert argv[argv.index("--max-turns") + 1] == "7"
    i = argv.index("--allowedTools")
    assert argv[i + 1 : i + 3] == ["mcp__toy__lookup", "mcp__toy__calculator"]


def test_run_drops_api_keys_from_the_child_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert cc(cwd=tmp_path).run("q?", recorder()) == "4046 and UNKNOWN"


def test_run_kills_claude_when_the_budget_is_hit(monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP_AFTER", "30")
    start = time.monotonic()
    with pytest.raises(BudgetExceeded):
        cc(cwd=tmp_path).run("q?", recorder(max_steps=1))
    assert time.monotonic() - start < 10


def test_run_returns_soon_after_the_result_even_if_claude_lingers(monkeypatch, tmp_path):
    # Live, claude sometimes stayed up for 15 minutes after printing its result.
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP_AFTER", "30")
    start = time.monotonic()
    assert cc(cwd=tmp_path).run("q?", recorder()) == "4046 and UNKNOWN"
    assert time.monotonic() - start < 10


def test_run_times_out(monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "30")
    with pytest.raises(TimeoutError):
        cc(cwd=tmp_path).run("q?", recorder(), timeout_s=1)


def test_toy_agent_uses_claude_code_by_default(tmp_path):
    agent = make_agent({"claude_bin": "/bin/claude"})
    assert isinstance(agent, ToyClaudeCodeAgent)
    server = agent.cc.server
    assert list(server.tools) == [t["name"] for t in TOOLS]
    # The server is a module of the installed package, so it starts from any folder.
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    out = subprocess.run(
        server.command,
        input=json.dumps(request) + "\n",
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={**os.environ, **server.env},
        timeout=30,
    )
    assert [t["name"] for t in json.loads(out.stdout)["result"]["tools"]] == list(server.tools)


def rpc(*msgs, instructions=None) -> list[dict]:
    out = io.StringIO()
    serve(
        TOOLS,
        handle,
        name="toy",
        instructions=instructions,
        stdin=io.StringIO("".join(json.dumps(m) + "\n" for m in msgs)),
        stdout=out,
    )
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_mcp_server_speaks_the_tools_subset():
    init, listed, ok, bad, unknown = rpc(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "X"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "lookup", "arguments": {"item": "Aurora Lamp", "field": "price"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "lookup", "arguments": {}},
        },
        {"jsonrpc": "2.0", "id": 5, "method": "resources/list"},
    )
    assert init["result"]["protocolVersion"] == "X"
    assert [t["name"] for t in listed["result"]["tools"]] == ["lookup", "calculator"]
    assert "inputSchema" in listed["result"]["tools"][0]
    assert json.loads(ok["result"]["content"][0]["text"]) == {"item": "aurora-lamp", "price": 49.9}
    assert ok["result"]["isError"] is False
    assert bad["result"]["isError"] is True  # bad input reaches the model as an error, not a crash
    assert unknown["error"]["code"] == -32601
    assert "instructions" not in init["result"]


def test_mcp_server_can_send_instructions_for_the_model():
    hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    [init] = rpc(hello, instructions="Price questions: look the item up first.")
    assert init["result"]["instructions"] == "Price questions: look the item up first."


def submit_run(*submits: tuple[dict, bool]) -> list[dict]:
    """A stream where the model calls submit_answer once per turn; (input, refused) per call."""
    evs: list[dict] = [
        {
            "type": "system",
            "subtype": "init",
            "apiKeySource": "none",
            "tools": ["mcp__shop__get_orders", "mcp__shop__submit_answer"],
        }
    ]
    usage = {"input_tokens": 5, "output_tokens": 10}
    for i, (answer, refused) in enumerate([*submits, (None, False)]):
        mid = f"msg_{i}"
        evs.append(
            {
                "type": "stream_event",
                "event": {
                    "type": "message_start",
                    "message": {"id": mid, "model": "claude-sonnet-5-5", "usage": usage},
                },
            }
        )  # noqa: E501
        if answer is None:  # the model's closing message
            content = [{"type": "text", "text": "Submitted."}]
        else:
            content = [
                {
                    "type": "tool_use",
                    "id": f"tu_{i}",
                    "name": "mcp__shop__submit_answer",
                    "input": answer,
                }
            ]  # noqa: E501
        evs.append({"type": "assistant", "message": {"id": mid, "content": content}})
        evs.append(
            {
                "type": "stream_event",
                "event": {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn" if answer is None else "tool_use"},
                    "usage": usage,
                },
            }
        )  # noqa: E501
        evs.append({"type": "stream_event", "event": {"type": "message_stop"}})
        if answer is not None:
            text = '{"error": "fault must be null"}' if refused else '{"ok": true}'
            evs.append(
                {
                    "type": "user",
                    "message": {
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": f"tu_{i}",
                                "content": text,
                                "is_error": refused or None,
                            }
                        ]
                    },
                }
            )  # noqa: E501
    evs.append({"type": "result", "subtype": "success", "is_error": False, "result": "Submitted."})
    return evs


def parse_shop(evs, rec=None):
    rec = rec or recorder()
    server = McpServer(name="shop", command=["python"], tools=["get_orders", "submit_answer"])
    p = StreamParser(rec, server, answer_tool="submit_answer")
    for e in evs:
        p.feed(e)
    return rec, p.finish(max_turns=50, json_schema=None)


def test_accepted_answer_tool_call_is_the_answer_not_a_step():
    bad = {"verdict": "refunded_once", "fault": "retry"}
    good = {"verdict": "refunded_once", "fault": None}
    rec, answer = parse_shop(submit_run((bad, True), (good, False)))
    assert answer == json.dumps(good, sort_keys=True)
    tools = [s for s in rec.steps if s.kind == "tool_call"]
    # The refused call is a step and counts toward max_steps; the accepted one is not.
    assert [(t.name, t.is_error) for t in tools] == [("submit_answer", True)]
    assert rec.usage.tool_calls == 1


def test_no_accepted_answer_is_an_error():
    with pytest.raises(RuntimeError, match="without an accepted submit_answer"):
        parse_shop(submit_run(({"verdict": "x"}, True)))


def test_answer_tool_must_be_served():
    with pytest.raises(ValueError, match="not one of the server's tools"):
        ClaudeCode(model="m", system_prompt="s", server=SERVER, answer_tool="submit_answer")
