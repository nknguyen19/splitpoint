"""Claude Code puts the account's email into the model's context, so it can reach a trace.

This fails if any file that would be committed holds an email address, such as a fixture or a
published trace made from a real run.
"""

import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
SKIP = {".git", ".venv", ".splitpoint", ".ruff_cache", ".pytest_cache", "__pycache__"}
TEXT = {".py", ".json", ".jsonl", ".yaml", ".yml", ".md", ".toml", ".txt"}


def test_no_email_addresses_in_repo_files():
    found = []
    for path in ROOT.rglob("*"):
        if SKIP & set(path.relative_to(ROOT).parts) or path.suffix not in TEXT:
            continue
        for n, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
            if EMAIL.search(line) and path != Path(__file__):
                found.append(f"{path.relative_to(ROOT)}:{n}")
    assert not found, f"email address in: {found}"
