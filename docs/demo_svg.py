"""Writes docs/demo.svg: the planted-bug check from `splitpoint demo`, as the terminal shows it.

Run from the repo root: `uv run python docs/demo_svg.py`.
"""

import io
import sys
import tempfile
from pathlib import Path

from rich.console import Console
from rich.terminal_theme import MONOKAI

from splitpoint import cli, gate

out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("docs/demo.svg")
with tempfile.TemporaryDirectory() as tmp:
    runs = Path(tmp)
    cli.console = Console(file=io.StringIO())
    cli.demo(runs_dir=runs)
    v1 = next(p for p in sorted(runs.iterdir()) if p.name.endswith("-v1"))
    v2 = next(p for p in runs.iterdir() if p.name.endswith("-v2"))
    cli.console = Console(record=True, width=96, file=io.StringIO(), force_terminal=True)
    cli.console.print(f"[bold]$ splitpoint check {v1.name} {v2.name}[/]\n")
    cli._check_report(v1, v2, None, gate.MAX_DROP, full=False)
    cli.console.save_svg(str(out), title="splitpoint check", theme=MONOKAI)
print(f"wrote {out}")
