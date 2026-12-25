"""DLQ-18: the app's browser code is split into classic scripts sharing one global scope.

Tests that read the app's source read all of them, in the order index.html loads them.
"""

from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "static"
APP_SCRIPTS = ("app.js", "runtime-picker.js", "composer.js", "run-ledger.js", "image-dialog.js", "command-palette.js", "notifications.js", "computer-use.js", "context-menu.js")


def app_source() -> str:
    return "\n".join((STATIC / name).read_text() for name in APP_SCRIPTS)
