from propstore.cli import main
from propstore.exporter import write_items
from propstore.importer import read_items
from propstore.models import Item
from propstore.store import Store

ITEMS = [Item("Lamp, brass", 4, 'Shelf "A"', 1250), Item("Rope", 1, "", 0), Item("Café sign", 0, "Attic", 5)]


def test_what_is_written_reads_back_the_same():
    text = write_items(ITEMS[:2])
    assert text.splitlines()[0].strip() == "name,count,location,price_cents"
    assert read_items(text) == ITEMS[:2]
    assert read_items(write_items([])) == []


def test_the_export_command(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    main(["add", "Lamp, brass", "--count", "4", "--location", 'Shelf "A"', "--price", "1250"])
    main(["add", "Café sign"])
    assert main(["export", "props.csv"]) == 0
    assert main(["--data", "second.json", "import", "props.csv"]) == 0
    assert Store.load("second.json").items == Store.load("store.json").items != []
