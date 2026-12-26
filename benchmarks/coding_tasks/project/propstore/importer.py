"""Reads props from CSV text."""
from __future__ import annotations

import csv
import io

from propstore.models import Item

COLUMNS = ("name", "count", "location", "price_cents")


def read_items(text: str) -> list[Item]:
    """The props in CSV text whose first line names the columns in COLUMNS."""
    rows = csv.DictReader(io.StringIO(text))
    return [
        Item(row["name"], int(row["count"] or 1), row["location"] or "", int(row["price_cents"] or 0))
        for row in rows
    ]
