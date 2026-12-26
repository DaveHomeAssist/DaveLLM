import inspect
import json
import os
import re
from datetime import date
from pathlib import Path

from propstore.models import Item
from propstore.settings import DEFAULTS, load_settings
from propstore.store import Store

FINISHED = Path(os.environ["CODING_TASK_FINISHED"])


def test_a_loan_lasts_21_days_wherever_the_default_comes_from(tmp_path):
    store = Store()
    store.add_item(Item("Anvil", 3))
    assert store.lend("Anvil", "Tech crew", 1, date(2026, 3, 2)).due_on == date(2026, 3, 23)
    assert Store.load(tmp_path / "none.json").loan_days == 21
    assert inspect.signature(Store.load).parameters["loan_days"].default == 21
    assert DEFAULTS == {"loan_days": 21, "low_stock": 2, "currency": "$"}
    assert load_settings(tmp_path / "none.json")["loan_days"] == 21
    assert json.loads((FINISHED / "settings.json").read_text(encoding="utf-8")) == DEFAULTS


def test_no_file_still_says_14():
    for name in ("README.md", "docs/settings.md", "tests/test_cli.py"):
        text = (FINISHED / name).read_text(encoding="utf-8")
        assert not re.search(r"\b14\b", text) and re.search(r"\b21\b", text), name
