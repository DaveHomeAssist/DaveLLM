"""The testing shell: what is about to run, the run with its warning, and the results afterwards."""
from __future__ import annotations

import contextlib
import json
import re
import sys

import pytest

from scripts import mouse_alert, testing_shell as shell

JUNIT = """<testsuites><testsuite><testcase classname="tests.a" name="one" time="0.5"/>
<testcase classname="tests.a" name="two &lt;b&gt;" time="1"><failure message="it broke &lt;script&gt;">long text</failure></testcase>
<testcase classname="tests.a" name="three" time="0"><skipped message="not here"/></testcase></testsuite></testsuites>"""


@pytest.fixture
def place(monkeypatch, tmp_path):
    """Results go to a folder of the test, and no window opens."""
    monkeypatch.setenv("DAVE_TEST_RESULTS", str(tmp_path / "results"))
    monkeypatch.setattr(shell, "show_result", lambda result, page: None)
    return tmp_path


def python(code, **more):
    return shell.Test("sample", "Sample test", "A made up test.", 1, (sys.executable, "-c", code, "{results}"), **more)


def saved(place):
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted((place / "results").glob("*/result.json"))]


def test_a_run_says_what_is_about_to_run_and_keeps_its_results(place, capsys):
    result = shell.run(python("print('hello from the test')"))
    said = capsys.readouterr().out
    assert said.index("Sample test") < said.index("A made up test.") < said.index("hello from the test") < said.index("PASSED")
    assert result["status"] == "passed" and saved(place) == [result]
    folder = next((place / "results").iterdir())
    assert "hello from the test" in (folder / "output.txt").read_text(encoding="utf-8")
    assert "Sample test" in (folder / "index.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("code, status", [("raise SystemExit(4)", "failed"), ("raise SystemExit(130)", "stopped"), ("raise SystemExit(10)", "failed")])
def test_the_exit_code_decides_when_there_is_no_results_file(place, code, status):
    result = shell.run(python(code))
    assert result["status"] == status and result["rows"] == []


def test_a_junit_file_becomes_rows(place):
    result = shell.run(python(f"import sys; open(sys.argv[1], 'w').write({JUNIT!r})", results="junit"))
    assert [(row["name"], row["passed"]) for row in result["rows"]] == [("tests.a one", True), ("tests.a two <b>", False), ("tests.a three", None)]
    assert (result["passed"], result["failed"], result["skipped"]) == (1, 1, 1)
    assert result["rows"][1]["detail"].startswith("it broke") and result["status"] == "failed"  # exit code 0 does not hide a failed row


def score(**more):
    return {"target": {"node": "n", "model": "made-up:1b"}, "complete": True, "ended": "", "rows": [
        {"case": "add-note", "passed": True, "result": "ok", "seconds": 2.5}, {"case": "send", "passed": False, "result": "wrong", "seconds": 3}], **more}


def test_a_benchmark_score_becomes_rows_with_its_model(place):
    result = shell.run(python(f"import sys; open(sys.argv[1], 'w').write({json.dumps(score())!r})", results="score"))
    assert [(row["name"], row["passed"], row["detail"]) for row in result["rows"]] == [("add-note", True, "ok"), ("send", False, "wrong")]
    assert result["model"] == "made-up:1b" and result["status"] == "failed"


@pytest.mark.parametrize("written, said", [
    (score(complete=False, ended="input that was not its own", rows=score()["rows"][:1]), "input that was not its own"),
    (None, "no results"), ("{", "could not be read"), (score(rows=[]), "no results")])
def test_a_run_without_whole_results_never_reads_as_passed(place, written, said):
    text = written if written is None or isinstance(written, str) else json.dumps(written)
    code = "pass" if text is None else f"import sys; open(sys.argv[1], 'w').write({text!r})"
    result = shell.run(python(code, results="score"))
    assert result["status"] == "failed" and said in result["note"]


def test_a_test_that_takes_the_mouse_runs_only_inside_the_warning(place, monkeypatch):
    steps = []

    @contextlib.contextmanager
    def taking(name, minutes, **more):
        steps.append(("warned", name, minutes))
        yield None
        steps.append("over")

    monkeypatch.setattr(mouse_alert, "taking", taking)
    monkeypatch.setattr(shell, "start", lambda *a, **k: steps.append("started") or 0)
    assert shell.run(python("pass", mouse="shell"))["status"] == "passed"
    assert steps == [("warned", "Sample test", 1), "started", "over"]
    steps.clear()
    shell.run(python("pass", mouse="itself"))
    assert steps == ["started"]


@pytest.mark.parametrize("error, status", [(mouse_alert.Cancelled, "cancelled"), (mouse_alert.NotWarned, "not started")])
def test_no_warning_means_no_test(place, monkeypatch, error, status):
    def taking(*words, **more):
        raise error("nothing was started")

    mark = place / "mark"
    monkeypatch.setattr(mouse_alert, "taking", taking)
    result = shell.run(python(f"open({str(mark)!r}, 'w')", mouse="shell"))
    assert result["status"] == status and not mark.exists() and saved(place) == [result]


def test_a_test_that_warns_by_itself_reports_a_cancel(place):
    assert shell.run(python("raise SystemExit(10)", mouse="itself", results="score"))["status"] == "cancelled"
    assert shell.run(python("raise SystemExit(11)", mouse="itself", results="score"))["status"] == "not started"


def test_a_test_with_the_mouse_is_ended_when_its_announced_time_is_over(place, monkeypatch):
    @contextlib.contextmanager
    def taking(*words, **more):
        yield None

    monkeypatch.setattr(mouse_alert, "taking", taking)
    test = shell.Test("slow", "Slow", "Too long.", 0.01, (sys.executable, "-c", "import time; time.sleep(60)"), mouse="shell")
    result = shell.run(test)
    assert result["status"] == "failed" and "time" in result["note"] and result["seconds"] < 30


def test_the_mouse_is_never_taken_without_the_word_of_the_person(place, capsys):
    with pytest.raises(SystemExit):
        shell.main(["run", "practice-window", "--target", "n:m"])
    assert "--this-computer-is-free" in capsys.readouterr().err and saved(place) == []


def test_a_test_with_a_model_needs_a_target(place, capsys):
    with pytest.raises(SystemExit):
        shell.main(["run", "practice-window", "--this-computer-is-free"])
    assert "--target" in capsys.readouterr().err


def test_any_command_can_be_run(place, capsys):
    code = shell.main(["run", "--name", "My own", "--minutes", "2", "--", sys.executable, "-c", "print('mine')"])
    assert code == 0 and saved(place)[0]["name"] == "My own"
    assert shell.main(["results"]) == 0
    assert "My own" in capsys.readouterr().out.rsplit("mine", 1)[1]


def test_the_menu_shows_the_test_before_it_starts_and_opens_the_results(place, monkeypatch, capsys):
    monkeypatch.setattr(shell, "TESTS", (python("print('ran')"),))
    answers, opened = iter(["1", "n", "1", "", "o", "q"]), []
    monkeypatch.setattr("builtins.input", lambda text="": print(text) or next(answers))
    monkeypatch.setattr(shell, "open_page", opened.append)
    assert shell.main([]) == 0
    assert len(saved(place)) == 1 and len(opened) == 1 and opened[0].name == "index.html"
    assert capsys.readouterr().out.count("ABOUT TO RUN") == 2  # once for each choice, the one that went back included


def test_the_page_escapes_what_a_test_wrote(place):
    shell.run(python(f"import sys; print('</pre><script>alert(1)</script>'); open(sys.argv[1], 'w').write({JUNIT!r})", results="junit"))
    page = next((place / "results").glob("*/index.html")).read_text(encoding="utf-8")
    assert len(re.findall(r"<script\b", page)) == 1  # its own
    assert "&lt;script&gt;alert(1)" in page and "two &lt;b&gt;" in page
    assert "http://" not in page and "https://" not in page


def test_the_listed_tests_name_files_that_exist():
    assert len({test.id for test in shell.TESTS}) == len(shell.TESTS)
    for test in shell.TESTS:
        for word in test.command:
            if word.startswith(("scripts/", "tests/")):
                assert list(shell.ROOT.glob(word)), word


def test_results_stay_out_of_the_repository():
    assert "/test-results/" in (shell.ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
