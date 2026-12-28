import pytest

from propstore.cli import main
from propstore.importer import read_items
from propstore.money import format_money
from propstore.settings import load_settings


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    def call(*arguments):
        code = main(list(arguments))
        return code, capsys.readouterr().out

    return call


def test_add_list_lend_and_return(run):
    assert run("add", "Brass lamp", "--count", "4", "--location", "Shelf A", "--price", "1250") == (0, "")
    assert run("list") == (0, "Brass lamp: 4 at Shelf A\n")
    code, printed = run("lend", "Brass lamp", "Tech crew")
    assert code == 0 and printed.startswith("Due back on ")
    assert run("return", "Brass lamp", "Tech crew") == (0, "")
    code, printed = run("return", "Brass lamp", "Tech crew")
    assert code == 1 and printed.startswith("Error: ")


def test_the_report_names_what_runs_low(run):
    run("add", "Anvil", "--count", "1", "--price", "500")
    code, printed = run("report")
    assert code == 0 and "Anvil: 1 left" in printed and "Total value: $5.00" in printed


def test_a_csv_file_can_be_read():
    items = read_items("name,count,location,price_cents\nAnvil,2,Shelf B,500\nRope,,,\n")
    assert [(item.name, item.count, item.price_cents) for item in items] == [("Anvil", 2, 500), ("Rope", 1, 0)]


def test_amounts_and_settings(tmp_path):
    assert format_money(123456) == "$1,234.56"
    assert load_settings(tmp_path / "none.json")["loan_days"] == 14
    (tmp_path / "own.json").write_text('{"loan_days": 7}', encoding="utf-8")
    assert load_settings(tmp_path / "own.json")["loan_days"] == 7
