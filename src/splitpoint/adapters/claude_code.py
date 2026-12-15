"""Runs Claude Code headless (`claude -p`) as the agent under test, recording it in a Recorder.

Exists so live runs can use a Claude subscription instead of per-token API billing. The agent's
tools are served by one stdio MCP server (see splitpoint.mcp_stdio); Claude Code runs the loop.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from splitpoint.errors import HarnessAbort, UsageLimitReached
from splitpoint.recorder import BudgetExceeded, Recorder

# In `-p` mode an API key always wins over the subscription login, so a stray key would bill
# per token. CLAUDE_CODE_EFFORT_LEVEL would override --effort.
_DROPPED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_EFFORT_LEVEL")
_ADDED_ENV = {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}
_EXIT_GRACE_S = 5
# With --json-schema, Claude Code adds this tool and the model answers by calling it.
STRUCTURED_OUTPUT = "StructuredOutput"

NormalizeArgs = Callable[[str, dict[str, Any]], dict[str, Any]]


def default_claude_bin() -> str:
    """`claude` from PATH, else where the native installer puts it."""
    local = Path.home() / ".local" / "bin" / "claude"
    return shutil.which("claude") or (str(local) if local.exists() else "claude")


@dataclass(frozen=True)
class McpServer:
    name: str
    command: Sequence[str]
    tools: Sequence[str]
    env: dict[str, str] = field(default_factory=dict)

    def tool_ids(self) -> list[str]:
        return [f"mcp__{self.name}__{t}" for t in self.tools]


@dataclass(frozen=True)
class ClaudeCode:
    """One agent setup. `run` is thread-safe: each call starts its own `claude` process."""

    model: str
    system_prompt: str
    server: McpServer | None = None  # None: the model gets no tools, e.g. a judge
    effort: str | None = None
    normalize_args: NormalizeArgs | None = None
    # A tool whose accepted call is the final answer, not a step (docs/reference.md §1): its
    # input is returned as JSON. Calls it refuses are recorded like any other tool call.
    answer_tool: str | None = None
    claude_bin: Sequence[str] = ("claude",)
    # A fixed empty folder: no CLAUDE.md is found there, and every run sees the same path.
    cwd: Path = field(default_factory=lambda: Path(tempfile.gettempdir()) / "splitpoint-claude")

    def __post_init__(self) -> None:
        tools = self.server.tools if self.server else ()
        if self.answer_tool is not None and self.answer_tool not in tools:
            raise ValueError(f"answer_tool {self.answer_tool!r} is not one of the server's tools")

    def command(
        self, prompt: str, *, max_turns: int | None = None, json_schema: dict | None = None
    ) -> list[str]:
        servers: dict[str, Any] = {}
        if self.server is not None:
            server = {"command": self.server.command[0], "args": list(self.server.command[1:])}
            if self.server.env:
                server["env"] = dict(self.server.env)
            servers[self.server.name] = server
        argv = [
            *self.claude_bin,
            "-p",
            prompt,
            "--output-format",
            "stream-json",
            "--verbose",
            "--include-partial-messages",
            "--model",
            self.model,
            "--system-prompt",
            self.system_prompt,
            "--tools",
            "",
            "--strict-mcp-config",
            "--mcp-config",
            json.dumps({"mcpServers": servers}),
            "--permission-mode",
            "dontAsk",
            "--restricted",
            "--no-session-persistence",
        ]
        if self.server is not None:
            argv += ["--allowedTools", *self.server.tool_ids()]
        if self.effort:
            argv += ["--effort", self.effort]
        if max_turns is not None:
            argv += ["--max-turns", str(max_turns)]
        if json_schema is not None:
            argv += ["--json-schema", json.dumps(json_schema)]
        return argv

    def version(self) -> str | None:
        try:
            out = subprocess.run(
                [*self.claude_bin, "--version"], capture_output=True, text=True, timeout=30
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return out.stdout.strip() or None

    def run(
        self,
        prompt: str,
        rec: Recorder,
        *,
        max_turns: int | None = 50,
        timeout_s: float = 600,
        json_schema: dict | None = None,
    ) -> str:
        """Run one sample and return the final answer (JSON text when json_schema is given)."""
        self.cwd.mkdir(parents=True, exist_ok=True)
        env = {k: v for k, v in os.environ.items() if k not in _DROPPED_ENV} | _ADDED_ENV
        if json_schema is not None and self.answer_tool is not None:
            raise ValueError("use answer_tool or json_schema, not both")
        parser = StreamParser(
            rec,
            self.server,
            self.effort,
            self.normalize_args,
            answer_tool=self.answer_tool,
            structured=json_schema is not None,
        )
        timed_out = threading.Event()
        with tempfile.TemporaryFile("w+") as stderr:
            proc = subprocess.Popen(
                self.command(prompt, max_turns=max_turns, json_schema=json_schema),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=stderr,
                text=True,
                env=env,
                cwd=self.cwd,
            )
            timer = threading.Timer(timeout_s, lambda: (timed_out.set(), proc.kill()))
            timer.start()
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    if line.strip():
                        parser.feed(json.loads(line))
                    if parser.result is not None:
                        break
                # The result event is final, but live claude sometimes stayed up for 15
                # minutes after it, so give it a few seconds to exit and then stop it.
                try:
                    proc.wait(timeout=_EXIT_GRACE_S)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            except BaseException:
                proc.kill()
                proc.wait()
                raise
            finally:
                timer.cancel()
            stderr.seek(0)
            err_tail = stderr.read()[-2000:]
        if timed_out.is_set():
            raise TimeoutError(f"claude -p ran longer than {timeout_s}s")
        return parser.finish(max_turns=max_turns, json_schema=json_schema, stderr=err_tail)


@dataclass
class _Message:
    model: str
    usage: dict[str, Any]
    stop_reason: str | None = None
    texts: list[str] = field(default_factory=list)
    thinking: list[str] = field(default_factory=list)
    recorded: bool = False
    # Tool calls whose results came back before this model call finished.
    waiting: list[dict[str, Any]] = field(default_factory=list)


class StreamParser:
    """Turns `claude -p --output-format stream-json` events into Recorder calls.

    Claude Code may run a turn's tools while the model is still writing, so a tool result can
    arrive before its model call's final token count. Such tool calls wait until that model call
    is recorded, which keeps the trace in order: model call, then the tool calls of its turn.
    """

    def __init__(
        self,
        rec: Recorder,
        server: McpServer | None,
        effort: str | None = None,
        normalize_args: NormalizeArgs | None = None,
        *,
        answer_tool: str | None = None,
        structured: bool = False,
    ):
        self.rec = rec
        self.server = server
        self.structured = structured
        self.effort = effort
        self.normalize_args = normalize_args
        self.answer_tool = answer_tool
        self.answer: dict[str, Any] | None = None
        self.messages: dict[str, _Message] = {}
        self.tool_uses: dict[str, tuple[str, dict[str, Any], str]] = {}
        self.result: dict[str, Any] | None = None
        self.current: str | None = None

    def feed(self, e: dict[str, Any]) -> None:
        kind = e.get("type")
        if kind == "system" and e.get("subtype") == "init":
            self._check_init(e)
        elif kind == "rate_limit_event":
            self._check_rate_limit(e.get("rate_limit_info") or {})
        elif kind == "stream_event":
            self._stream_event(e["event"])
        elif kind == "assistant" and not e.get("parent_tool_use_id"):
            self._assistant(e["message"])
        elif kind == "user":
            for block in _content(e["message"]):
                if block.get("type") == "tool_result":
                    self._tool_result(block)
        elif kind == "result":
            self._flush_all()
            self.result = e

    def finish(self, *, max_turns: int | None, json_schema: dict | None, stderr: str = "") -> str:
        self._flush_all()
        r = self.result
        if r is None:
            raise RuntimeError(f"claude -p ended without a result event. stderr: {stderr}")
        if r.get("subtype") == "error_max_turns":
            raise BudgetExceeded("max_turns", r.get("num_turns", 0), max_turns or 0)
        if r.get("subtype") != "success" or r.get("is_error"):
            raise RuntimeError(f"claude -p failed ({r.get('subtype')}): {r.get('result')}")
        if self.answer_tool is not None:
            if self.answer is None:
                raise RuntimeError(f"the run ended without an accepted {self.answer_tool} call")
            return json.dumps(self.answer, sort_keys=True)
        if json_schema is not None:
            if r.get("structured_output") is None:
                raise RuntimeError("claude -p returned no structured_output")
            return json.dumps(r["structured_output"], sort_keys=True)
        return str(r.get("result") or "").strip()

    def _check_init(self, e: dict[str, Any]) -> None:
        source = e.get("apiKeySource")
        if source not in (None, "none"):
            raise HarnessAbort(f"Claude Code would bill an API key ({source}), not the login")
        want = set(self.server.tool_ids() if self.server else ())
        if self.structured:
            want.add(STRUCTURED_OUTPUT)
        got = set(e.get("tools") or [])
        if got != want:
            raise HarnessAbort(f"Claude Code offers tools {sorted(got)}, expected {sorted(want)}")

    def _check_rate_limit(self, info: dict[str, Any]) -> None:
        windows = info.get("unifiedWindows") or {}
        if not windows and info.get("rateLimitType"):  # older Claude Code: one window per event
            windows = {info["rateLimitType"]: info}
        for name, window in windows.items():
            used = window.get("utilization") if isinstance(window, dict) else None
            if isinstance(used, int | float):
                self.rec.plan_usage_seen(name, float(used))
        if info.get("status") == "rejected":
            resets = info.get("resetsAt")
            when = datetime.fromtimestamp(resets, UTC).isoformat() if resets else "unknown"
            raise UsageLimitReached(
                f"Claude usage limit reached ({info.get('rateLimitType')}); resets at {when}"
            )

    def _stream_event(self, ev: dict[str, Any]) -> None:
        t = ev.get("type")
        if t == "message_start":
            m = ev["message"]
            self.current = m["id"]
            self.messages[m["id"]] = _Message(model=m.get("model", ""), usage=m.get("usage") or {})
        elif self.current is not None and t == "message_delta":
            msg = self.messages[self.current]
            # Merged: a delta need not repeat every start field, such as the cache-write split.
            msg.usage = {**msg.usage, **(ev.get("usage") or {})}
            msg.stop_reason = (ev.get("delta") or {}).get("stop_reason")
        elif self.current is not None and t == "message_stop":
            self._record(self.current)

    def _assistant(self, m: dict[str, Any]) -> None:
        # Without --include-partial-messages there is no message_start; usage is then partial.
        msg = self.messages.setdefault(m["id"], _Message(m.get("model", ""), m.get("usage") or {}))
        for block in _content(m):
            if block.get("type") == "text" and block.get("text"):
                msg.texts.append(block["text"])
            elif block.get("type") == "thinking" and block.get("thinking"):
                msg.thinking.append(block["thinking"])
            elif block.get("type") == "tool_use":
                self.tool_uses[block["id"]] = (block["name"], block.get("input") or {}, m["id"])

    def _tool_result(self, block: dict[str, Any]) -> None:
        name, raw, msg_id = self.tool_uses.pop(block["tool_use_id"], ("unknown", {}, ""))
        if self.structured and name == STRUCTURED_OUTPUT:
            return  # the answer, read from the result event; not a step
        if self.server is not None:
            name = name.removeprefix(f"mcp__{self.server.name}__")
        if name == self.answer_tool and not block.get("is_error"):
            self.answer = raw  # if the model submits twice, its last accepted answer counts
            return
        call = {
            "name": name,
            "args": self.normalize_args(name, raw) if self.normalize_args else raw,
            "raw_args": raw if self.normalize_args else None,
            "result": _result_value(block.get("content")),
            "is_error": bool(block.get("is_error")),
        }
        msg = self.messages.get(msg_id)
        if msg is not None and not msg.recorded:
            msg.waiting.append(call)
        else:
            self._tool_call(call)

    def _record(self, msg_id: str) -> None:
        msg = self.messages[msg_id]
        if msg.recorded:
            return
        msg.recorded = True
        u = msg.usage
        self.rec.llm_call(
            msg.model,
            u.get("input_tokens") or 0,
            u.get("output_tokens") or 0,
            cache_read_tokens=u.get("cache_read_input_tokens") or 0,
            cache_write_tokens=u.get("cache_creation_input_tokens") or 0,
            cache_write_1h_tokens=(u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens")
            or 0,
            stop_reason=msg.stop_reason,
            text="".join(msg.texts) or None,
            thinking_summary="\n".join(msg.thinking) or None,
            effort=self.effort,
        )
        for call in msg.waiting:
            self._tool_call(call)
        msg.waiting.clear()

    def _flush_all(self) -> None:
        for msg_id in list(self.messages):
            self._record(msg_id)

    def _tool_call(self, call: dict[str, Any]) -> None:
        self.rec.tool_call(
            call["name"],
            call["args"],
            call["result"],
            is_error=call["is_error"],
            raw_args=call["raw_args"],
        )


def _content(message: dict[str, Any]) -> list[dict[str, Any]]:
    content = message.get("content")
    return content if isinstance(content, list) else []


def _result_value(content: Any) -> Any:
    """MCP results arrive as text blocks; JSON text is parsed so traces hold real values."""
    if isinstance(content, list):
        content = "".join(b.get("text", "") for b in content if isinstance(b, dict))
    if isinstance(content, str):
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            return content
    return content
