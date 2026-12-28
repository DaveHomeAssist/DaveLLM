"""The text of the report command."""
from __future__ import annotations

from datetime import date

from propstore.money import format_money, total_value
from propstore.store import Store


def stock_lines(store: Store, currency: str) -> list[str]:
    lines = [f"{item.name}: {item.count} at {item.location or 'no location'}" for item in store.items]
    lines.append(f"Total value: {format_money(total_value(store.items), currency)}")
    return lines


def overdue_lines(store: Store, today: date) -> list[str]:
    return [
        f"{loan.borrower} has {loan.count} x {loan.item}, due {loan.due_on.isoformat()}"
        for loan in store.overdue(today)
    ]


def low_lines(store: Store, limit: int) -> list[str]:
    left = [(item.name, item.count - store.on_loan(item.name)) for item in store.items]
    return [f"{name}: {count} left" for name, count in left if count <= limit]


def full_report(store: Store, settings: dict, today: date) -> str:
    parts = [
        ("Stock", stock_lines(store, settings["currency"])),
        ("Overdue", overdue_lines(store, today)),
        ("Running low", low_lines(store, settings["low_stock"])),
    ]
    return "\n\n".join("\n".join([title, *(lines or ["none"])]) for title, lines in parts)
