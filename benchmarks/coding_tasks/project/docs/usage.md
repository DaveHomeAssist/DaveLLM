# Usage

Every command takes `--data FILE`, the file the store is kept in.

| Command | What it does |
|---|---|
| `add NAME` | Adds a prop. `--count`, `--location` and `--price` (in cents) are optional. |
| `list` | Lists every prop with its count and location. |
| `lend NAME BORROWER` | Lends a prop. `--count` is optional. |
| `return NAME BORROWER` | Marks the oldest open loan of that prop to that borrower as returned. |
| `import FILE` | Adds the props of a CSV file with the columns name, count, location, price_cents. |
| `report` | Prints the stock, the overdue loans and the props that run low. |

## From Python

`Store.lend(name, borrower, count, today)` returns the new loan. `Store.give_back(name, borrower, today)`
closes the oldest open loan. `Store.overdue(today)` lists the loans that are late.
