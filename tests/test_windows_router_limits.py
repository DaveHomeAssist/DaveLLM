"""D18: the operations doc names every part a router on Windows has to leave off.

A file that calls something only a POSIX Python has is either safe on Windows (listed here with its
reason) or has a row in that section, so a new one fails here until someone has decided which it is.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "OPERATIONS.md"
POSIX_ONLY = re.compile(r"\bos\.(?:killpg|setsid|getpgrp|geteuid|getuid|O_NOFOLLOW|O_DIRECTORY|O_NONBLOCK)\b")
SAFE_ON_WINDOWS = {
    "davellm_git.py": "asks os.name and hasattr first, and ends Git another way there",
}


def section() -> str:
    text = DOC.read_text(encoding="utf-8")
    assert "## A router on Windows" in text
    return text.split("## A router on Windows", 1)[1].split("\n## ", 1)[0]


def test_every_file_with_a_posix_only_call_is_named():
    files = subprocess.run(["git", "ls-files", "*.py"], cwd=ROOT, capture_output=True, text=True, check=True)
    found = {
        name for name in files.stdout.split()
        if not name.startswith("tests/") and POSIX_ONLY.search((ROOT / name).read_text(encoding="utf-8"))
    }
    assert set(SAFE_ON_WINDOWS) <= found
    missing = [name for name in sorted(found - set(SAFE_ON_WINDOWS)) if f"`{Path(name).name}`" not in section()]
    assert not missing, missing


def test_the_settings_to_leave_off_exist():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    for setting in ("DAVE_ENABLE_SHELL_TOOL", "DAVE_ENABLE_TOOLPACK"):
        assert f"`{setting}`" in section()
        assert f'"{setting}"' in source
    launcher = (ROOT / "scripts" / "windows" / "launch-davellm.ps1").read_text(encoding="utf-8")
    assert not re.search(r"(?m)^\s*\$env:DAVE_ENABLE_", launcher)
