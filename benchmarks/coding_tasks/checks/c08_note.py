import json
from datetime import date

from propstore.cli import main
from propstore.models import Item
from propstore.report import overdue_lines
from propstore.store import Store

DAY = date(2026, 3, 2)
LATE = date(2026, 5, 1)


def test_a_note_is_kept_and_shown(tmp_path):
    store = Store()
    store.add_item(Item("Anvil", 5))
    assert store.lend("Anvil", "Tech crew", 1, DAY).note == ""
    assert store.lend("Anvil", "Stage crew", 2, DAY, "for act two").note == "for act two"
    assert store.lend("Anvil", "Loft", 1, DAY, note="spare").note == "spare"
    store.save(tmp_path / "store.json")
    again = Store.load(tmp_path / "store.json")
    assert again.loans == store.loans
    assert overdue_lines(again, LATE) == [
        "Tech crew has 1 x Anvil, due 2026-03-16",
        "Stage crew has 2 x Anvil, due 2026-03-16 (for act two)",
        "Loft has 1 x Anvil, due 2026-03-16 (spare)",
    ]


def test_an_older_file_still_loads(tmp_path):
    (tmp_path / "old.json").write_text(json.dumps({
        "items": [{"name": "Anvil", "count": 1, "location": "", "price_cents": 0}],
        "loans": [{"item": "Anvil", "borrower": "Crew", "count": 1, "out_on": "2026-03-02", "due_on": "2026-03-16",
                   "back_on": None}],
    }), encoding="utf-8")
    assert Store.load(tmp_path / "old.json").loans[0].note == ""


def test_the_lend_command_takes_a_note(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    main(["add", "Anvil", "--count", "3"])
    assert main(["lend", "Anvil", "Crew", "--note", "for act two"]) == 0 and main(["lend", "Anvil", "Crew"]) == 0
    assert [loan.note for loan in Store.load("store.json").loans] == ["for act two", ""]
