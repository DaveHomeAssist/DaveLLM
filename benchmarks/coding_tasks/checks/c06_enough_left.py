from datetime import date

import pytest

from propstore.cli import main
from propstore.models import Item
from propstore.store import Store

DAY = date(2026, 3, 2)


def test_only_what_is_left_can_be_lent():
    store = Store()
    store.add_item(Item("Anvil", 5))
    store.lend("Anvil", "Tech crew", 3, DAY)
    with pytest.raises(ValueError, match="2"):
        store.lend("anvil", "Stage crew", 4, DAY)
    for count in (0, -1):
        with pytest.raises(ValueError):
            store.lend("Anvil", "Stage crew", count, DAY)
    assert len(store.loans) == 1
    store.lend("Anvil", "Stage crew", 2, DAY)
    with pytest.raises(ValueError):
        store.lend("Anvil", "Stage crew", 1, DAY)
    store.give_back("Anvil", "Tech crew", DAY)
    assert store.lend("Anvil", "Stage crew", 3, DAY).count == 3


def test_the_command_says_so(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    main(["add", "Anvil", "--count", "2"])
    capsys.readouterr()
    assert main(["lend", "Anvil", "Crew", "--count", "3"]) == 1
    assert capsys.readouterr().out.startswith("Error: ")
