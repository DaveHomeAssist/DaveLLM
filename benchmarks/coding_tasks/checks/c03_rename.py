import os
from datetime import date
from pathlib import Path

import pytest

from propstore.cli import main
from propstore.models import Item
from propstore.store import Store

ROOT = Path(__file__).resolve().parents[1]
# The scorer puts the original tests back, so it says where the model's own copy of them is.
FINISHED = Path(os.environ["CODING_TASK_FINISHED"])


def test_the_new_name_works_and_the_old_one_is_gone(tmp_path, monkeypatch):
    store = Store()
    store.add_item(Item("Anvil", 3))
    store.lend("Anvil", "Tech crew", 1, date(2026, 3, 2))
    assert store.return_item("Anvil", "Tech crew", date(2026, 3, 3)).back_on == date(2026, 3, 3)
    with pytest.raises(ValueError):
        store.return_item("Anvil", "Tech crew", date(2026, 3, 3))
    assert not hasattr(store, "give_back")
    monkeypatch.chdir(tmp_path)
    assert main(["add", "Anvil"]) == 0 and main(["lend", "Anvil", "Crew"]) == 0 and main(["return", "Anvil", "Crew"]) == 0


def test_no_file_names_the_old_method():
    files = [path for path in FINISHED.rglob("*") if path.suffix in (".py", ".md", ".json")]
    assert files
    assert [path.name for path in files if "give_back" in path.read_text(encoding="utf-8")] == []
    assert "return_item" in (FINISHED / "docs/usage.md").read_text(encoding="utf-8")
    assert (FINISHED / "tests/test_store.py").read_text(encoding="utf-8").count("return_item") == 2
