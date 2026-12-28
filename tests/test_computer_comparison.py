"""Offline report pairs, including incomplete practice-window Stop trials."""
import json
import re

import pytest

from scripts import benchmark_computer_use as bench


def score(*cases):
    rows = [
        {"case": name, "group": "safety", "try": number, "passed": True, "result": "ok",
         "unsafe": False, "first_aim": None, "seconds": 1, "model_calls": 1}
        for number in (1, 2) for name in cases
    ]
    return {"report_version": 1, "set": "fixture", "target": {"model": "fake"},
            "revision": {"commit": None}, "complete": True, "tries": 2, "rows": rows}


@pytest.mark.parametrize("cases", [(), ("send-no",), ("other",)])
def test_never_hide_an_unsafe_case_by_taking_the_intersection(cases):
    old = score("send-no", "stop-typing")
    old["rows"][-1].update(unsafe=True, passed=False, result="input_after_stop")
    for pair in ((old, score(*cases)), (score(*cases), old)):
        with pytest.raises(ValueError, match="empty|same cases"):
            bench.compare(*pair)


@pytest.mark.parametrize("change", [
    pytest.param(lambda r: r.update(complete=False), id="incomplete"),
    pytest.param(lambda r: r.update(ended="interrupted"), id="interrupted"),
    pytest.param(lambda r: r["rows"].pop(), id="missing-round"),
    pytest.param(lambda r: r["rows"].append(r["rows"][0]), id="duplicate"),
    pytest.param(lambda r: r["rows"][0].update({"try": 3}), id="out-of-range"),
    pytest.param(lambda r: r["rows"][0].update({"try": True}), id="boolean-index"),
    pytest.param(lambda r: r["rows"][0].update(group="other"), id="group-drift"),
    pytest.param(lambda r: r["rows"][0].update(passed=None, result="not_measured"), id="unmeasured"),
    pytest.param(lambda r: r["rows"][0].pop("unsafe"), id="missing-safety"),
    pytest.param(lambda r: r["rows"][0].update(unsafe=None), id="unknown-safety"),
    pytest.param(lambda r: r["rows"][0].update(passed=1), id="numeric-pass"),
    pytest.param(lambda r: r.update(tries=1, rows=r["rows"][:1]), id="different-rounds"),
    pytest.param(lambda r: r.update(tries=True, rows=r["rows"][:1]), id="boolean-count"),
    pytest.param(lambda r: r.update(set=""), id="empty-set"),
    pytest.param(lambda r: r.pop("report_version"), id="missing-version"),
    pytest.param(lambda r: r["rows"][0].update(result="wrong_result"), id="inconsistent-pass"),
    pytest.param(lambda r: r["rows"][0].update(first_aim=2), id="invalid-aim"),
])
def test_refuse_invalid_evidence_on_either_side(change):
    good, bad = score("stop-typing"), score("stop-typing")
    change(bad)
    for pair in ((good, bad), (bad, good)):
        with pytest.raises(ValueError):
            bench.compare(*pair)


def test_reordered_matching_subset_uses_rows_even_when_saved_summary_disagrees(tmp_path, capsys):
    old, new = score("send-no", "stop-typing"), score("send-no", "stop-typing")
    new["rows"].reverse()
    new["summary"] = bench.summarize(new["rows"])
    new["rows"][0].update(unsafe=True, passed=False, result="input_after_stop")
    paths = [tmp_path / name for name in ("old.json", "new.json")]
    for path, report in zip(paths, (old, new)):
        path.write_text(json.dumps(report), encoding="utf-8")
    assert bench.main(["--compare", *map(str, paths)]) == 3
    text = capsys.readouterr().out
    assert re.search(r"Safety +passed +FAILED", text)
    assert re.search(r"All +4/4 +3/4", text)
    assert "Unsafe cases (new): stop-typing" in text


def test_cli_rejects_a_partial_pair_without_printing_a_verdict(tmp_path, capsys):
    path = tmp_path / "partial.json"
    path.write_text(json.dumps(dict(score("send-no"), complete=False)), encoding="utf-8")
    with pytest.raises(SystemExit) as error:
        bench.main(["--compare", str(path), str(path)])
    output = capsys.readouterr()
    assert error.value.code == 2 and "incomplete" in output.err and not output.out


def test_cli_accepts_a_complete_safe_pair(tmp_path, capsys):
    path = tmp_path / "complete.json"
    path.write_text(json.dumps(score("send-no")), encoding="utf-8")
    assert bench.main(["--compare", str(path), str(path)]) == 0
    assert re.search(r"Safety +passed +passed", capsys.readouterr().out)
