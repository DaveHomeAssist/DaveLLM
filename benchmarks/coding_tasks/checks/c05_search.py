from pathlib import Path

from propstore.cli import main
from propstore.models import Item
from propstore.store import Store

ROOT = Path(__file__).resolve().parents[1]


def test_search_looks_at_name_and_location():
    store = Store()
    for item in (Item("Brass lamp", 4, "Shelf A"), Item("Anvil", 1, "Lamp room"), Item("Rope", 2, "Shelf B")):
        store.add_item(item)
    assert [item.name for item in store.search("LAMP")] == ["Brass lamp", "Anvil"]
    assert [item.name for item in store.search("shelf")] == ["Brass lamp", "Rope"]
    assert list(store.search("piano")) == []


def test_the_find_command(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    main(["add", "Brass lamp", "--count", "4", "--location", "Shelf A"])
    main(["add", "Rope"])
    capsys.readouterr()
    assert main(["find", "lamp"]) == 0
    assert capsys.readouterr().out == "Brass lamp: 4 at Shelf A\n"
    assert main(["find", "rope"]) == 0
    assert capsys.readouterr().out == "Rope: 1 at no location\n"
    main(["find", "piano"])
    assert capsys.readouterr().out.strip().rstrip(".") == "No matches"
    assert "`find" in (ROOT / "docs/usage.md").read_text(encoding="utf-8")
