from datetime import date, timedelta

import pytest

from propstore.models import Item
from propstore.store import Store

DAY = date(2026, 3, 2)


def stocked():
    store = Store()
    store.add_item(Item("Brass lamp", 4, "Shelf A", 1250))
    return store


def test_the_same_name_adds_to_the_count():
    store = stocked()
    store.add_item(Item("brass lamp", 2))
    assert len(store.items) == 1 and store.find("BRASS LAMP").count == 6


def test_a_loan_can_be_closed_once():
    store = stocked()
    store.lend("Brass lamp", "Tech crew", 1, DAY)
    assert store.on_loan("Brass lamp") == 1
    assert store.give_back("Brass lamp", "Tech crew", DAY).back_on == DAY
    assert store.on_loan("Brass lamp") == 0
    with pytest.raises(ValueError):
        store.give_back("Brass lamp", "Tech crew", DAY)


def test_an_unknown_prop_cannot_be_lent():
    with pytest.raises(ValueError):
        stocked().lend("Anvil", "Tech crew", 1, DAY)


def test_a_late_loan_is_overdue():
    store = stocked()
    loan = store.lend("Brass lamp", "Tech crew", 1, DAY)
    assert store.overdue(loan.due_on + timedelta(days=3)) == [loan]
    assert store.overdue(DAY) == []


def test_the_file_keeps_everything(tmp_path):
    store = stocked()
    store.lend("Brass lamp", "Tech crew", 1, DAY)
    store.save(tmp_path / "store.json")
    again = Store.load(tmp_path / "store.json")
    assert again.items == store.items and again.loans == store.loans
