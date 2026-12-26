"""The store: props, loans, and the file they are kept in."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from propstore.models import Item, Loan


class Store:
    def __init__(self, loan_days: int = 14) -> None:
        self.loan_days = loan_days
        self.items: list[Item] = []
        self.loans: list[Loan] = []

    # Props

    def add_item(self, item: Item) -> None:
        """Add a prop. A name that exists already gets the count added to it."""
        known = self.find(item.name)
        if known is None:
            self.items.append(item)
        else:
            known.count += item.count

    def find(self, name: str) -> Item | None:
        for item in self.items:
            if item.name.lower() == name.lower():
                return item
        return None

    # Loans

    def lend(self, name: str, borrower: str, count: int, today: date) -> Loan:
        item = self.find(name)
        if item is None:
            raise ValueError(f"No prop is called {name}")
        loan = Loan(item.name, borrower, count, today, today + timedelta(days=self.loan_days))
        self.loans.append(loan)
        return loan

    def give_back(self, name: str, borrower: str, today: date) -> Loan:
        """Close the oldest open loan of this prop to this borrower."""
        for loan in self.loans:
            if loan.is_open and loan.item.lower() == name.lower() and loan.borrower == borrower:
                loan.back_on = today
                return loan
        raise ValueError(f"{borrower} has no open loan of {name}")

    def on_loan(self, name: str) -> int:
        """How many of a prop are out right now."""
        return sum(loan.count for loan in self.loans if loan.is_open and loan.item.lower() == name.lower())

    def overdue(self, today: date) -> list[Loan]:
        return [loan for loan in self.loans if loan.is_open and loan.due_on <= today]

    # The file

    def save(self, path: Path | str) -> None:
        data = {
            "items": [
                {"name": item.name, "count": item.count, "location": item.location, "price_cents": item.price_cents}
                for item in self.items
            ],
            "loans": [
                {
                    "item": loan.item,
                    "borrower": loan.borrower,
                    "count": loan.count,
                    "out_on": loan.out_on.isoformat(),
                    "due_on": loan.due_on.isoformat(),
                    "back_on": loan.back_on.isoformat() if loan.back_on else None,
                }
                for loan in self.loans
            ],
        }
        Path(path).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path | str, loan_days: int = 14) -> Store:
        store = cls(loan_days)
        file = Path(path)
        if not file.is_file():
            return store
        data = json.loads(file.read_text(encoding="utf-8"))
        store.items = [Item(**entry) for entry in data["items"]]
        for entry in data["loans"]:
            store.loans.append(
                Loan(
                    entry["item"],
                    entry["borrower"],
                    entry["count"],
                    date.fromisoformat(entry["out_on"]),
                    date.fromisoformat(entry["due_on"]),
                    date.fromisoformat(entry["back_on"]) if entry["back_on"] else None,
                )
            )
        return store
