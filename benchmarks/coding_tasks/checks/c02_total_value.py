from datetime import date

from propstore.models import Item
from propstore.money import total_value
from propstore.report import full_report
from propstore.store import Store


def test_the_total_counts_every_piece():
    store = Store()
    store.add_item(Item("Brass lamp", 4, "Shelf A", 1250))
    store.add_item(Item("Anvil", 1, "", 300))
    store.add_item(Item("Rope", 0, "", 900))
    assert total_value(store.items) == 5300 and total_value([]) == 0
    text = full_report(store, {"currency": "$", "low_stock": 2}, date(2026, 3, 2))
    assert "Total value: $53.00" in text and "Brass lamp: 4 at Shelf A" in text
