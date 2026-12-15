"""The toy tools as an MCP server, for the Claude Code backend.

Run: python -m splitpoint.examples.toy_agent.mcp_server
"""

from __future__ import annotations

import os
from typing import Any

from splitpoint.examples.toy_agent import variants
from splitpoint.examples.toy_agent.tools import normalize_args
from splitpoint.mcp_stdio import serve

VARIANT = variants.check(os.environ.get("TOY_VARIANT", "v1"))


def handle(name: str, args: dict[str, Any]) -> tuple[Any, bool]:
    return variants.run_tool(VARIANT, name, normalize_args(name, args))


if __name__ == "__main__":
    serve(variants.tools(VARIANT), handle, name="toy")
