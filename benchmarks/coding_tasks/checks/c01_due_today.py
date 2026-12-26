from datetime import date, timedelta

from propstore.models import Item
from propstore.report import overdue_lines
from propstore.store import Store


def test_a_loan_is_overdue_from_the_day_after_its_due_date():
    store = Store()
    store.add_item(Item("Anvil", 3))
    loan = store.lend("Anvil", "Tech crew", 1, date(2026, 3, 2))
    assert loan.due_on == date(2026, 3, 16)
    assert store.overdue(loan.due_on) == [] and overdue_lines(store, loan.due_on) == []
    assert store.overdue(loan.due_on + timedelta(days=1)) == [loan]
    store.give_back("Anvil", "Tech crew", loan.due_on)
    assert store.overdue(loan.due_on + timedelta(days=9)) == []
