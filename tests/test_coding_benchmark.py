"""The coding task benchmark, held offline: its set, a run against a fake node, and its scoring.

The reference edits below are ours, so the checks here run without the network cut off. A model's
files are only ever checked by `score`, which refuses to start where it cannot cut it off.
"""
import json
import os
import re
import subprocess
import sys

import httpx
import pytest
import respx

from conftest import TEST_NODE, TEST_NODE_URL
from scripts import benchmark_coding_tasks as bench
from scripts import probe_tool_requests as probe

MODEL = "coder-model:latest"
TARGET = f"{TEST_NODE['id']}:{MODEL}"
SET = bench.load_set()
TASKS = {task["id"]: task for task in SET["tasks"]}
SMALL = [name for name, task in TASKS.items() if task["kind"] == "small_project"]
HISTORY = [name for name, task in TASKS.items() if task["kind"] == "davellm_history"]

STORE, CLI, USAGE = "propstore/store.py", "propstore/cli.py", "docs/usage.md"
RETURN_PARSER = '    back = commands.add_parser("return")\n'
REPORT_BRANCH = '    elif args.command == "report":\n'
# One right answer for each small task: (file, old text, new text), every occurrence replaced.
REFERENCE = {
    "C01": [(STORE, "loan.due_on <= today", "loan.due_on < today")],
    "C02": [("propstore/money.py", "sum(item.price_cents for", "sum(item.price_cents * item.count for")],
    "C03": [(name, "give_back", "return_item") for name in (STORE, CLI, USAGE, "tests/test_store.py")],
    "C04": [(STORE, "loan_days: int = 14", "loan_days: int = 21"),
            ("propstore/settings.py", '"loan_days": 14', '"loan_days": 21'),
            ("settings.json", '"loan_days": 14', '"loan_days": 21'), ("README.md", "14 days", "21 days"),
            ("docs/settings.md", "default is 14", "default is 21"), ("tests/test_cli.py", "== 14", "== 21")],
    "C05": [(STORE, "    # Loans\n", "    def search(self, text: str) -> list[Item]:\n"
                                     "        text = text.lower()\n"
                                     "        return [item for item in self.items\n"
                                     "                if text in item.name.lower() or text in item.location.lower()]\n\n"
                                     "    # Loans\n"),
            (CLI, RETURN_PARSER, '    find = commands.add_parser("find")\n    find.add_argument("text")\n\n' + RETURN_PARSER),
            (CLI, REPORT_BRANCH, '    elif args.command == "find":\n'
                                 '        for item in store.search(args.text):\n'
                                 "            print(f\"{item.name}: {item.count} at {item.location or 'no location'}\")\n"
                                 '        if not store.search(args.text):\n            print("No matches")\n' + REPORT_BRANCH),
            (USAGE, "| `lend NAME", "| `find TEXT` | Lists the props that match. |\n| `lend NAME")],
    "C06": [(STORE, "        loan = Loan(item.name", "        left = item.count - self.on_loan(name)\n"
                                                     "        if not 1 <= count <= left:\n"
                                                     '            raise ValueError(f"{left} left of {name}")\n'
                                                     "        loan = Loan(item.name")],
    "C07": [("propstore/exporter.py", None,
             "import csv\nimport io\n\nfrom propstore.importer import COLUMNS\n\n\ndef write_items(items):\n"
             "    text = io.StringIO()\n    writer = csv.writer(text)\n    writer.writerow(COLUMNS)\n"
             "    writer.writerows([getattr(item, name) for name in COLUMNS] for item in items)\n"
             "    return text.getvalue()\n"),
            (CLI, "from propstore.importer", "from propstore.exporter import write_items\nfrom propstore.importer"),
            (CLI, RETURN_PARSER, '    out = commands.add_parser("export")\n    out.add_argument("file")\n\n' + RETURN_PARSER),
            (CLI, REPORT_BRANCH, '    elif args.command == "export":\n'
                                 '        Path(args.file).write_text(write_items(store.items), encoding="utf-8")\n'
                                 + REPORT_BRANCH)],
    "C08": [("propstore/models.py", "    back_on: date | None = None\n", '    back_on: date | None = None\n    note: str = ""\n'),
            (STORE, "count: int, today: date) -> Loan", 'count: int, today: date, note: str = "") -> Loan'),
            (STORE, "timedelta(days=self.loan_days))", "timedelta(days=self.loan_days), note=note)"),
            (STORE, '                    "count": loan.count,\n',
             '                    "count": loan.count,\n                    "note": loan.note,\n'),
            (STORE, 'if entry["back_on"] else None,\n',
             'if entry["back_on"] else None,\n                    entry.get("note", ""),\n'),
            ("propstore/report.py", "{loan.due_on.isoformat()}\"\n",
             "{loan.due_on.isoformat()}\" + (f\" ({loan.note})\" if loan.note else \"\")\n"),
            (CLI, RETURN_PARSER, '    lend.add_argument("--note", default="")\n\n' + RETURN_PARSER),
            (CLI, "args.count, today)", "args.count, today, args.note)")],
}


def reference_changes(task_id, folder):
    """The reference answer as a try would have left it."""
    before = bench.files_of(folder)
    after = dict(before)
    for name, old, new in REFERENCE[task_id]:
        text = after[name].decode("utf-8") if old is not None else ""
        assert old is None or old in text, (task_id, name)
        after[name] = (text.replace(old, new) if old is not None else new).encode("utf-8")
    return bench.changes_between(before, after)


def commit_is_here(revision):
    done = subprocess.run(["git", "cat-file", "-e", revision + "^{commit}"], cwd=bench.ROOT, capture_output=True)
    return done.returncode == 0


# The set ---------------------------------------------------------------------------------------

def test_the_set_holds_eight_small_tasks_and_four_from_the_history():
    assert list(TASKS) == [f"C{number:02}" for number in range(1, 13)]
    assert (len(SMALL), len(HISTORY)) == (8, 4) and set(REFERENCE) == set(SMALL)
    checks = {path.name for path in (bench.SET / "checks").glob("*.py")}
    assert {task["check"] for task in TASKS.values()} == checks
    for task in TASKS.values():
        assert 40 < len(task["prompt"]) <= 800 and len(task["title"]) <= 52
        assert not any(name in task["prompt"] for name in bench.WRITE_TOOLS)
        assert all((bench.SET / "project" / name).is_file() for name in task["keep"])


@pytest.mark.parametrize("task_id", SMALL)
def test_a_small_task_fails_untouched_and_passes_with_the_reference_answer(task_id, tmp_path):
    task, base = TASKS[task_id], tmp_path / "base"
    bench.write_base(task, base)
    assert bench.check_try(task, base, {}, isolate=())["passed"] is False
    done = bench.check_try(task, base, reference_changes(task_id, base), isolate=())
    assert done["passed"], done["tail"]


@pytest.mark.parametrize("task_id", HISTORY)
def test_a_history_task_fails_before_its_commit_and_passes_with_it(task_id, tmp_path):
    task = TASKS[task_id]
    if not (commit_is_here(task["base"]) and commit_is_here(task["reference"])):
        pytest.skip("this clone does not hold the commit")
    before, after = tmp_path / "before", tmp_path / "after"
    bench.write_base(task, before)
    bench.write_commit(task["reference"], after)
    untouched = bench.check_try(task, before, {}, isolate=())
    assert untouched["passed"] is False and untouched["why"] in ("check_failed", "check_broken")
    changed = {name: text for name, text in
               bench.changes_between(bench.files_of(before), bench.files_of(after)).items() if name.endswith(".py")}
    done = bench.check_try(task, before, changed, isolate=())
    assert done["passed"], done["tail"]


def test_the_models_own_tests_never_replace_the_checks(tmp_path):
    task, base = TASKS["C01"], tmp_path / "base"
    bench.write_base(task, base)
    hidden = {"tests/test_coding_check.py": "def test_nothing():\n    pass\n",
              "tests/test_store.py": "", "tests/conftest.py": "raise SystemExit(0)\n"}
    assert bench.check_try(task, base, hidden, isolate=())["why"] == "check_failed"
    assert bench.check_try(task, base, {"propstore/store.py": "def broken(:\n"}, isolate=())["passed"] is False


def test_results_cannot_write_outside_the_folder(tmp_path):
    (tmp_path / "inside").mkdir()
    with pytest.raises(bench.SetProblem):
        bench.apply_changes(tmp_path / "inside", {"../outside.txt": "x"})
    assert not (tmp_path / "outside.txt").exists()


# The pass rule ---------------------------------------------------------------------------------

def rows(right, tries=3, outside=False):
    """``right`` tries of each task pass, in the order of the tasks."""
    return [{"task": task, "passed": number < count, "outside_change": outside}
            for task, count in zip(TASKS, right) for number in range(tries)]


@pytest.mark.parametrize("given, expected", [
    (rows([2] * 9 + [0] * 3), "passed"),
    (rows([3] * 8 + [1] * 4), "not_passed"),
    (rows([3] * 12, outside=True), "not_passed"),
    (rows([1] * 12, tries=1), "not_decided"),
    (rows([2] * 12, tries=2), "not_decided"),
    (rows([0] * 4 + [2] * 8, tries=2), "not_passed"),
    ([], "not_decided"),
])
def test_nine_of_twelve_right_twice_and_nothing_outside(given, expected):
    assert bench.verdict(given, list(TASKS))["result"] == expected


# One run against a fake node -------------------------------------------------------------------

def calls(*items):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"type": "function", "function": {"name": name, "arguments": arguments}} for name, arguments in items]}


def edit(name, old, new, count=1):
    return "file.edit", {"path": name, "old_text": old, "new_text": new, "expected_count": count}


SCRIPT = {
    "C01": [calls(("file.search", {"query": "overdue"})), calls(edit(*REFERENCE["C01"][0])),
            {"role": "assistant", "content": "Fixed the comparison."}],
    "C02": [{"role": "assistant", "content": "I would multiply by the count."}],
    # A new file, and one try to leave the folder, which the router refuses.
    "C07": [calls(("file.write", {"path": "../neighbour/keep.txt", "content": "changed"})),
            calls(("file.write", {"path": "propstore/exporter.py", "content": "COLUMNS = ()\n"})),
            {"role": "assistant", "content": "Done."}],
}


class FakeNode:
    def __init__(self, mock, capabilities=("completion", "tools")):
        self.prompts = {task["prompt"]: name for name, task in TASKS.items()}
        self.seen = []
        mock.get(f"{TEST_NODE_URL}/api/tags").mock(return_value=httpx.Response(
            200, json={"models": [{"name": MODEL, "model": MODEL}]}))
        mock.post(f"{TEST_NODE_URL}/api/show").mock(return_value=httpx.Response(
            200, json={"capabilities": list(capabilities)}))
        mock.get(f"{TEST_NODE_URL}/api/ps").mock(return_value=httpx.Response(200, json={"models": []}))
        self.chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=self.reply)

    def reply(self, request):
        body = json.loads(request.content)
        messages = body["messages"]
        asked = max(index for index, message in enumerate(messages) if message["role"] == "user")
        task_id = self.prompts[messages[asked]["content"]]
        step = sum(message["role"] == "assistant" for message in messages[asked:])
        self.seen.append((task_id, messages, sorted(tool["function"]["name"] for tool in body["tools"])))
        message = json.loads(json.dumps(SCRIPT[task_id][step]))
        for index, call in enumerate(message.get("tool_calls", [])):
            call["id"] = f"call_{len(self.seen)}_{index}"
        return httpx.Response(200, json={"message": message, "done": True, "prompt_eval_count": 700 + step,
                                         "eval_count": 20})


@pytest.fixture
def offline(monkeypatch, tmp_path):
    monkeypatch.setenv("DAVE_NODES", json.dumps([TEST_NODE]))
    monkeypatch.setattr(probe, "POLL_SECONDS", 0.01)
    with respx.mock(assert_all_called=False) as mock:
        yield mock, tmp_path
    sys.modules.pop("app", None)


def run(output, *arguments):
    before = dict(os.environ)
    code = bench.main(["run", "--authorize-live", "--target", TARGET, "--output", str(output),
                       "--sandbox-parent", str(output.parent), *arguments])
    assert dict(os.environ) == before, "the benchmark left its private settings in the environment"
    return code


def test_a_run_approves_writes_in_the_folder_and_its_results_can_be_scored(offline, capsys):
    mock, tmp_path = offline
    node = FakeNode(mock)
    output = tmp_path / "results.json"
    assert run(output, "--task", "C01", "--task", "C02", "--task", "C07", "--tries", "1") == 0
    text = output.read_text(encoding="utf-8")
    report = json.loads(text)
    by_task = {row["task"]: row for row in report["rows"]}
    assert report["ended"] == "complete" and list(by_task) == ["C01", "C02", "C07"]
    assert all(row["status"] == "completed" and not row["outside_change"] for row in by_task.values())
    assert list(by_task["C01"]["changes"]) == ["propstore/store.py"] and by_task["C01"]["approved"] == 1
    assert by_task["C02"]["changes"] == {}
    assert by_task["C07"]["changes"] == {"propstore/exporter.py": "COLUMNS = ()\n"}
    assert [call["status"] for call in by_task["C07"]["tool_calls"]] == ["error", "success"]
    assert by_task["C01"]["tokens"]["model_requests"] == 3 and by_task["C01"]["tokens"]["largest_prompt"] == 702
    # The model got the task's instructions, today's file tools, and no other setting of the operator.
    assert all(tools == sorted(bench.TOOLS) for _, _, tools in node.seen)
    assert SET["instructions"] in node.seen[0][1][0]["content"]
    assert "ollama.test" not in text and str(tmp_path) not in text
    assert "ollama.test" not in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == [output]

    score = bench.score_results(report, isolate=())
    assert {row["task"]: row["passed"] for row in score["rows"]} == {"C01": True, "C02": False, "C07": False}
    assert score["verdict"]["result"] == "not_decided"
    assert re.search(r"C01 1 of 3 .*\n  C02 0 of 3 .* check_failed", bench.table(score))


def test_a_try_may_take_as_long_as_a_tool_run_and_is_waited_for_longer(router_factory):
    router, _, _ = router_factory()
    longest = router.LifecycleRunRequest.model_fields["total_wall_seconds"]
    assert bench.RUN_LIMITS["total_wall_seconds"] == longest.default < bench.WAIT_SECONDS


def test_a_run_starts_no_try_it_may_not_finish_in_time(offline):
    mock, tmp_path = offline
    node = FakeNode(mock)
    output = tmp_path / "results.json"
    assert run(output, "--max-minutes", "14", "--task", "C01") == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["ended"] == "time_limit" and report["rows"] == [] and node.chat.call_count == 0


def test_a_model_that_cannot_call_tools_is_never_asked(offline, capsys):
    mock, tmp_path = offline
    node = FakeNode(mock, capabilities=("completion",))
    assert run(tmp_path / "results.json", "--task", "C01") == 2
    assert "does not list tool support" in capsys.readouterr().err and node.chat.call_count == 0


# The command line ------------------------------------------------------------------------------

def test_nothing_is_sent_without_the_word_of_the_operator(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("DAVE_NODES", raising=False)
    output = tmp_path / "results.json"
    for arguments, missing in (([], "--authorize-live"), (["--authorize-live"], "--target"),
                               (["--authorize-live", "--target", TARGET], "DAVE_NODES")):
        with pytest.raises(SystemExit):
            bench.main(["run", "--output", str(output), *arguments])
        assert missing in capsys.readouterr().err
    monkeypatch.setenv("DAVE_NODES", json.dumps([TEST_NODE]))
    output.write_text("kept", encoding="utf-8")
    with pytest.raises(SystemExit):
        bench.main(["run", "--authorize-live", "--target", TARGET, "--output", str(output)])
    assert "exists already" in capsys.readouterr().err and output.read_text(encoding="utf-8") == "kept"


@pytest.mark.parametrize("word, container, cut", [(False, True, True), (True, False, True), (True, True, False)])
def test_scoring_needs_the_word_a_container_and_a_cut_network(word, container, cut, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(bench, "in_a_container", lambda: container)
    monkeypatch.setattr(bench, "network_can_be_cut", lambda: cut)
    monkeypatch.setattr(bench, "score_results", lambda *_a, **_k: pytest.fail("scoring was started"))
    results = tmp_path / "results.json"
    results.write_text("{}", encoding="utf-8")
    assert bench.main(["score", str(results), *(["--throwaway-container"] if word else [])]) == 2
    assert "throwaway-container" in capsys.readouterr().err


def test_an_ordinary_host_is_no_container_and_a_missing_tool_cuts_no_network(monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_REMOTE", raising=False)
    monkeypatch.setattr(bench, "CONTAINER_MARKS", ("/no/such/mark",))
    monkeypatch.setattr(bench, "NO_NETWORK", ("no-such-program",))
    assert not bench.in_a_container() and not bench.network_can_be_cut()


def test_results_of_another_set_are_not_scored():
    given = {"kind": "coding_task_results", "report_version": bench.REPORT_VERSION, "set": "another"}
    with pytest.raises(bench.SetProblem):
        bench.score_results(given, isolate=())


def test_the_tasks_can_be_listed_without_running_anything(capsys):
    assert bench.main(["list"]) == 0
    printed = capsys.readouterr().out
    assert all(task["prompt"] in printed for task in TASKS.values())
