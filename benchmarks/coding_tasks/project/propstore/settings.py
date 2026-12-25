"""Reads settings.json, with a default for every setting."""
from __future__ import annotations

import json
from pathlib import Path

DEFAULTS = {"loan_days": 14, "low_stock": 2, "currency": "$"}


def load_settings(path: Path | str = "settings.json") -> dict:
    settings = dict(DEFAULTS)
    file = Path(path)
    if file.is_file():
        settings.update(json.loads(file.read_text(encoding="utf-8")))
    return settings
