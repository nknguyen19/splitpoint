"""A minimal MCP server over stdio, so plain Python tools can be handed to Claude Code.

Exists so an agent under test needs no MCP SDK. It speaks only what a tools-only server needs:
initialize, tools/list, tools/call and ping, as newline-delimited JSON-RPC 2.0.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from typing import Any, TextIO

# (tool name, arguments) -> (result, is_error). A result that is not a str is sent as JSON.
ToolHandler = Callable[[str, dict[str, Any]], tuple[Any, bool]]

_DEFAULT_PROTOCOL = "2025-06-18"


def serve(
    tools: list[dict[str, Any]],
    handler: ToolHandler,
    *,
    name: str = "tools",
    instructions: str | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> None:
    """Answer MCP requests until stdin closes. `tools` use the Messages API shape (input_schema).

    `instructions` go to the client at initialize; Claude Code puts them in the model's context.
    """
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    listed = [
        {
            "name": t["name"],
            "description": t.get("description", ""),
            "inputSchema": t["input_schema"],
        }
        for t in tools
    ]
    for line in stdin:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            _send(stdout, None, error={"code": -32700, "message": "parse error"})
            continue
        if "id" not in msg:
            continue  # a notification, such as notifications/initialized
        method, params = msg.get("method"), msg.get("params") or {}
        if method == "initialize":
            result = {
                "protocolVersion": params.get("protocolVersion", _DEFAULT_PROTOCOL),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": name, "version": "1"},
            }
            if instructions is not None:
                result["instructions"] = instructions
        elif method == "tools/list":
            result = {"tools": listed}
        elif method == "tools/call":
            result = _call(handler, params.get("name", ""), params.get("arguments") or {})
        elif method == "ping":
            result = {}
        else:
            _send(stdout, msg["id"], error={"code": -32601, "message": f"unknown method {method}"})
            continue
        _send(stdout, msg["id"], result=result)


def _call(handler: ToolHandler, name: str, args: dict[str, Any]) -> dict[str, Any]:
    try:
        out, is_error = handler(name, args)
    except Exception as exc:  # a tool bug is reported to the model, not a dead server
        out, is_error = {"error": f"{type(exc).__name__}: {exc}"}, True
    text = out if isinstance(out, str) else json.dumps(out, sort_keys=True)
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _send(stdout: TextIO, msg_id: Any, **body: Any) -> None:
    stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, **body}) + "\n")
    stdout.flush()
