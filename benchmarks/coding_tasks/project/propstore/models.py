"""What the store holds."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass
class Item:
    name: str
    count: int = 1
    location: str = ""
    price_cents: int = 0


@dataclass
class Loan:
    item: str
    borrower: str
    count: int
    out_on: date
    due_on: date
    back_on: date | None = None

    @property
    def is_open(self) -> bool:
        return self.back_on is None
