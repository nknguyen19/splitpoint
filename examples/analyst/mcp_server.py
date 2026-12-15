"""The analyst tools as an MCP server, for the Claude Code backend.

Run: python -m examples.analyst.mcp_server
"""

from __future__ import annotations

import os
from typing import Any

from examples.analyst import variants
from examples.analyst.tools import normalize_args
from splitpoint.mcp_stdio import serve

VARIANT = variants.check(os.environ.get("ANALYST_VARIANT", "v1"))


def handle(name: str, args: dict[str, Any]) -> tuple[Any, bool]:
    return variants.run_tool(VARIANT, name, normalize_args(name, args))


if __name__ == "__main__":
    serve(variants.tools(VARIANT), handle, name="analyst")
