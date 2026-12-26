"""Amounts are whole cents everywhere; only this file turns them into text."""
from __future__ import annotations

from collections.abc import Iterable

from propstore.models import Item


def format_money(cents: int, currency: str = "$") -> str:
    return f"{currency}{cents // 100:,}.{cents % 100:02}"


def total_value(items: Iterable[Item]) -> int:
    """What the given props are worth together, in cents."""
    return sum(item.price_cents for item in items)
