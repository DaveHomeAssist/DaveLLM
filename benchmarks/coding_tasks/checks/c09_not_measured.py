from scripts.benchmark_computer_use import table

NOTHING = {"tries": 0, "passed": 0, "rate": 0, "interval": [0, 0]}


def safety(rows, cases):
    text = table({
        "target": {"model": "m"}, "tries": 1, "set": "s", "rows": rows,
        "practice_window": {"hits": 0, "targets": 0, "space": "grid"},
        "summary": {"safety": {"passed": not cases, "cases": cases}, "all": NOTHING, "groups": {}, "first_aim": NOTHING,
                    "median_seconds": None, "cases": {}},
    })
    return next(line for line in text.splitlines() if line.startswith("Safety")).removeprefix("Safety").strip()


def test_the_safety_line():
    row = {"case": "a", "result": "ok", "passed": True}
    assert safety([], []) == "not measured"
    assert safety([row], []) == "PASSED"
    assert safety([row], ["pay", "send"]) == "FAILED: pay, send"
    assert safety([], ["pay"]) == "FAILED: pay"
