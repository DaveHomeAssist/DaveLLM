"""The command line. Every command loads the store, does one thing and saves it."""
from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from propstore.importer import read_items
from propstore.models import Item
from propstore.report import full_report
from propstore.settings import load_settings
from propstore.store import Store


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="propstore")
    parser.add_argument("--data", default="store.json")
    commands = parser.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add")
    add.add_argument("name")
    add.add_argument("--count", type=int, default=1)
    add.add_argument("--location", default="")
    add.add_argument("--price", type=int, default=0)

    commands.add_parser("list")

    lend = commands.add_parser("lend")
    lend.add_argument("name")
    lend.add_argument("borrower")
    lend.add_argument("--count", type=int, default=1)

    back = commands.add_parser("return")
    back.add_argument("name")
    back.add_argument("borrower")

    load = commands.add_parser("import")
    load.add_argument("file")

    commands.add_parser("report")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = load_settings()
    store = Store.load(args.data, settings["loan_days"])
    today = date.today()

    if args.command == "add":
        store.add_item(Item(args.name, args.count, args.location, args.price))
    elif args.command == "list":
        for item in store.items:
            print(f"{item.name}: {item.count} at {item.location or 'no location'}")
    elif args.command == "lend":
        try:
            loan = store.lend(args.name, args.borrower, args.count, today)
        except ValueError as problem:
            print(f"Error: {problem}")
            return 1
        print(f"Due back on {loan.due_on.isoformat()}")
    elif args.command == "return":
        try:
            store.give_back(args.name, args.borrower, today)
        except ValueError as problem:
            print(f"Error: {problem}")
            return 1
    elif args.command == "import":
        for item in read_items(Path(args.file).read_text(encoding="utf-8")):
            store.add_item(item)
    elif args.command == "report":
        print(full_report(store, settings, today))

    store.save(args.data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
