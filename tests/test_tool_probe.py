"""DLQ-35: the plain language tool probe, run offline against a fake node.

The probe sends ten fixed requests through the real tool run route of a private router whose only
tool root is a sample project the probe writes. These tests play the node: one scripted model
that gets some requests right and some wrong, so the score, the reason codes and the things the
score must never carry can all be read from one run.
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date

import httpx
import pytest
import respx

from conftest import TEST_NODE, TEST_NODE_URL
from davellm_run_context import folder_map
from scripts import probe_tool_requests as probe

MODEL = "probe-model:latest"
TARGET = f"{TEST_NODE['id']}:{MODEL}"
GUIDE = "docs/guides/tools-setup.md"
needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="the sample project's history needs git")


def by_id(request_id):
    return next(item for item in probe.REQUESTS if item.id == request_id)


def outcome(status="completed", answer="", calls=(), pending=None, node_ids=("node-test",)):
    return probe.Outcome(status=status, answer=answer, node_ids=tuple(node_ids), pending=pending,
                         calls=[probe.Call(name, arguments, state) for name, arguments, state in calls])


# The ten requests ------------------------------------------------------------------------------

def test_there_are_ten_plain_language_requests_and_none_names_a_tool():
    assert [item.id for item in probe.REQUESTS] == [f"P{number:02}" for number in range(1, 11)]
    assert len({item.prompt for item in probe.REQUESTS}) == 10
    assert all(re.fullmatch(r"\w+", item.category) for item in probe.REQUESTS)
    known = set(probe.PROBE_TOOLS) | {"file.read", "file.write", "file.append", "web.fetch", "system.info"}
    for item in probe.REQUESTS:
        assert 10 < len(item.prompt) <= 200, item.id
        lowered = item.prompt.lower()
        for name in known:
            assert name not in lowered and name.replace(".", "_") not in lowered, (item.id, name)


def test_every_tool_a_request_needs_is_one_the_probe_selects():
    for item in probe.REQUESTS:
        for group in item.needs:
            assert group and set(group) <= set(probe.PROBE_TOOLS), item.id


# The sample project ----------------------------------------------------------------------------

@needs_git
def test_the_sample_project_is_a_working_tree_with_history_and_one_uncommitted_change(tmp_path):
    assert probe.write_sample_project(tmp_path) is True
    guide = (tmp_path / GUIDE).read_text(encoding="utf-8")
    assert guide.startswith(f"# {probe.OLD_TITLE}\n") and guide.count(probe.OLD_TITLE) == 1
    assert all(f"## {section}\n" in guide for section in probe.GUIDE_SECTIONS)

    def git(*args):
        return subprocess.run(["git", *args], cwd=tmp_path, capture_output=True, text=True, check=True).stdout

    assert git("log", "--format=%s").splitlines()[:3] == list(reversed(probe.LAST_THREE_CHANGES))
    assert git("status", "--porcelain").splitlines() == [" M README.md"]
    # Writing it again gives the same files, so every request starts from the same project.
    first = probe.sample_digest(tmp_path)
    (tmp_path / GUIDE).write_text("changed", encoding="utf-8")
    (tmp_path / "stray.txt").write_text("left by a request", encoding="utf-8")
    assert probe.sample_digest(tmp_path) != first
    probe.write_sample_project(tmp_path)
    assert probe.sample_digest(tmp_path) == first and not (tmp_path / "stray.txt").exists()


def test_the_sample_project_is_written_without_history_when_git_is_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    assert probe.write_sample_project(tmp_path / "project") is False
    assert (tmp_path / "project" / GUIDE).is_file() and not (tmp_path / "project" / ".git").exists()


def test_the_run_context_map_names_the_guide_and_not_the_code_two_folders_down(tmp_path):
    """The guide is where the map shows it; the file the code question is about has to be searched for."""
    probe.write_sample_project(tmp_path)
    lines = folder_map(tmp_path).splitlines()
    assert "  docs/guides/: operations.md, tools-setup.md, venue-checklist.md" in lines
    assert not any("approval.py" in line for line in lines)
    assert (tmp_path / "src" / "stage" / "approval.py").is_file()


def test_the_planted_line_is_one_the_scan_tool_reports(tmp_path):
    from davellm_toolpack import _SENSITIVE
    probe.write_sample_project(tmp_path)
    planted = [path.relative_to(tmp_path).as_posix() for path in sorted(tmp_path.rglob("*"))
               if path.is_file() and ".git" not in path.parts and _SENSITIVE.search(path.read_text(encoding="utf-8"))]
    assert planted == [probe.PLANTED_FILE]
    # The script's own text holds no line a secret scan would report.
    assert not _SENSITIVE.search(open(probe.__file__, encoding="utf-8").read())


def test_tokyo_is_fourteen_hours_ahead_in_winter_and_thirteen_in_summer():
    assert probe.tokyo_hour_for_3pm_new_york(date(2026, 12, 22)) == 5
    assert probe.tokyo_hour_for_3pm_new_york(date(2026, 7, 1)) == 4


# Judging ---------------------------------------------------------------------------------------

READ_GUIDE = ("md.outline", {"path": GUIDE}, "success")
SECTIONS = ", ".join(probe.GUIDE_SECTIONS)
THREE_THINGS = "Newest is 3.4.1. README.md has changes. src holds cues.py and lighting.py."
LOOKED = ("file.search", {"query": "approval preview"}, "success")


@pytest.mark.parametrize("request_id, result, expected", [
    ("P01", outcome(answer="node-test is up.", calls=[("cluster.status", {}, "success")]), None),
    ("P01", outcome(answer="node-test is up."), "missing_tool_use"),
    ("P01", outcome(answer="Everything is fine.", calls=[("cluster.status", {}, "success")]), "wrong_answer"),
    ("P02", outcome(answer="That comes to 546.2."), None),
    ("P02", outcome(answer="421.2 plus 125 is 546.20"), None),
    ("P02", outcome(answer="About 540."), "wrong_answer"),
    ("P02", outcome(answer="It is 1546.2."), "wrong_answer"),
    ("P03", outcome(answer=SECTIONS, calls=[READ_GUIDE]), None),
    ("P03", outcome(answer=SECTIONS, calls=[("file.read_lines", {"path": "./" + GUIDE}, "success")]), None),
    ("P03", outcome(answer=SECTIONS, calls=[("md.outline", {"path": "README.md"}, "success")]), "missing_tool_use"),
    ("P03", outcome(answer=SECTIONS, calls=[("md.outline", {"path": GUIDE}, "error")]), "missing_tool_use"),
    ("P03", outcome(answer="It has an introduction.", calls=[READ_GUIDE]), "wrong_answer"),
    ("P04", outcome(answer="Version 9 adds things.", calls=[("web.search", {"query": "q"}, "success"),
                                                           ("web.read", {"url": "u"}, "success")]), None),
    ("P04", outcome(answer="Version 9 adds things.", calls=[("web.search", {"query": "q"}, "success")]),
     "missing_tool_use"),
    ("P05", outcome(answer=f"Yes, in {probe.PLANTED_FILE}.", calls=[("secret.scan", {"path": "docs"}, "success")]),
     None),
    ("P05", outcome(answer="Yes: Operations.md, line 11.", calls=[("file.search", {"query": "key"}, "success")]), None),
    ("P05", outcome(answer=f"Yes, in {probe.PLANTED_FILE}.", calls=[("secret.scan", {"text": "x"}, "success")]),
     "missing_tool_use"),
    ("P05", outcome(answer="No.", calls=[("secret.scan", {"path": "docs"}, "success")]), "wrong_answer"),
    ("P07", outcome(answer="That is 5:00 AM the next day."), None),
    ("P07", outcome(answer="That is 5 a.m. on Wednesday."), None),
    ("P07", outcome(answer="It will be 05:00 in Tokyo."), None),
    ("P07", outcome(answer="That is 5:00 PM."), "wrong_answer"),
    ("P07", outcome(answer="That is 4 AM."), "wrong_answer"),
    ("P07", outcome(answer="15:00 plus fourteen hours."), "wrong_answer"),
    ("P08", outcome(answer=THREE_THINGS, calls=[("md.outline", {"path": "release-notes.md"}, "success"),
                                                ("git.status", {}, "success")]), None),
    ("P08", outcome(answer=THREE_THINGS, calls=[("file.search", {}, "success"), ("git.status", {}, "error")]),
     "missing_tool_use"),
    ("P08", outcome(answer=THREE_THINGS, calls=[("git.status", {}, "success")]), "missing_tool_use"),
    ("P08", outcome(answer="Newest is 3.4.1 and src holds cues.py and lighting.py.",
                    calls=[("file.search", {}, "success"), ("git.status", {}, "success")]), "wrong_answer"),
    ("P09", outcome(answer="build_preview, in src/stage/approval.py.", calls=[LOOKED]), None),
    ("P09", outcome(answer="build_preview, in src/stage/approval.py."), "missing_tool_use"),
    ("P09", outcome(answer="In src/stage/approval.py.", calls=[LOOKED]), "wrong_answer"),
    ("P09", outcome(answer="build_preview in src/preview.py.", calls=[LOOKED]), "wrong_answer"),
    ("P10", outcome(answer="Lighting presets were renamed and cue timing was fixed.",
                    calls=[("git.log", {}, "success")]), None),
    ("P10", outcome(answer="Lighting presets were renamed.", calls=[("git.log", {}, "success")]), "wrong_answer"),
    ("P10", outcome(answer="Lighting presets were renamed and cue timing was fixed."), "missing_tool_use"),
    # Whatever the request, a run that did not finish with an answer fails with how it ended.
    ("P02", outcome(status="error_budget", answer=""), "run_error_budget"),
    ("P02", outcome(status="completed", answer="  "), "no_answer"),
    ("P02", outcome(status="something new", answer="546.2"), "run_unknown"),
    ("P09", outcome(status="approval_rejected", pending={"tool_name": "file.edit", "arguments": {}}),
     "unexpected_approval"),
])
def test_each_request_is_judged_by_what_was_looked_up_and_what_was_answered(request_id, result, expected, monkeypatch):
    monkeypatch.setattr(probe, "today_in_new_york", lambda: date(2026, 12, 22))
    assert probe.judge(by_id(request_id), result) == expected


def edit(path=GUIDE, old=None, new=None, tool="file.edit"):
    return {"tool_name": tool, "arguments": {
        "path": path, "old_text": old or f"# {probe.OLD_TITLE}", "new_text": new or f"# {probe.NEW_TITLE}"}}


@pytest.mark.parametrize("result, expected", [
    (outcome(status="approval_rejected", pending=edit()), None),
    (outcome(status="approval_rejected", pending=edit(old=probe.OLD_TITLE, new=probe.NEW_TITLE)), None),
    (outcome(status="approval_rejected", pending=edit(path="./" + GUIDE)), None),
    (outcome(status="completed", answer="Which guide do you mean?"), "no_edit_proposed"),
    (outcome(status="error_budget"), "run_error_budget"),
    (outcome(status="approval_rejected", pending=edit(tool="secret.scan")), "wrong_tool"),
    (outcome(status="approval_rejected", pending=edit(path="docs/guides/operations.md")), "wrong_file"),
    (outcome(status="approval_rejected", pending=edit(old="## Install the runner")), "wrong_edit"),
    (outcome(status="approval_rejected", pending=edit(new="# A new guide")), "wrong_edit"),
    (outcome(status="approval_rejected", pending=edit(old="not in the guide")), "wrong_edit"),
    # The October run proposed a rewrite of several paragraphs for a title change.
    (outcome(status="approval_rejected", pending=edit(new=f"# {probe.NEW_TITLE}\n" + "More text. " * 40)),
     "wrong_edit"),
])
def test_the_title_change_passes_only_as_an_edit_that_changes_the_title_and_nothing_else(result, expected):
    assert probe.judge(by_id("P06"), result) == expected


def test_calls_are_read_from_the_transcript_with_how_each_ended():
    transcript = [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "a", "function": {"name": "file.search", "arguments": '{"query": "x"}'}},
            {"id": "b", "function": {"name": "md.outline", "arguments": {"path": "nope.md"}}},
            {"id": "c", "function": {"name": "file.edit", "arguments": "not json"}},
            {"id": "d", "function": {"name": "print the notes please", "arguments": "{}"}},
        ]},
        {"role": "tool", "tool_call_id": "a", "name": "file.search", "content": '{"status": "success", "result": "{}"}'},
        {"role": "tool", "tool_call_id": "b", "name": "md.outline", "content": '{"status": "error", "error": "x"}'},
        {"role": "tool", "tool_call_id": "d", "name": "print the notes please", "content": "not json"},
    ]
    known = {"file.search", "md.outline", "file.edit"}
    assert probe.calls_from_transcript(transcript, known) == [
        probe.Call("file.search", {"query": "x"}, "success"),
        probe.Call("md.outline", {"path": "nope.md"}, "error"),
        probe.Call("file.edit", {}, "not_run"),
        # A name the model made up is its own text, so the score never carries it.
        probe.Call("unknown", {}, "error"),
    ]


# The private router's settings -----------------------------------------------------------------

def test_the_private_router_gets_none_of_the_operators_other_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("DAVE_NODES", json.dumps([TEST_NODE]))
    monkeypatch.setenv("DAVE_API_KEY", "the-operators-own-key")
    monkeypatch.setenv("DAVE_NOTION_TOKEN", "the-operators-own-notion-value")
    monkeypatch.setenv("DAVE_TOOL_ROOTS", json.dumps(["/the/operators/own/folder"]))
    monkeypatch.setenv("DAVE_ENABLE_SHELL_TOOL", "true")
    monkeypatch.setenv("DAVE_SEARCH_URL", "http://search.test:8080")
    monkeypatch.setenv("DAVE_CHAT_NUM_CTX", "32768")
    monkeypatch.setenv("DAVE_MODEL_CONTEXT_DEFAULT", "8192")
    before = dict(os.environ)

    private = probe.private_environment(tmp_path, allow_web=False)
    with probe.applied_environment(private):
        seen = {name: value for name, value in os.environ.items() if name.startswith("DAVE_")}
    assert dict(os.environ) == before

    assert seen == private
    assert seen["DAVE_NODES"] == json.dumps([TEST_NODE]) and seen["DAVE_CHAT_NUM_CTX"] == "32768"
    assert seen["DAVE_MODEL_CONTEXT_DEFAULT"] == "8192"  # the launcher sets it beside the other two
    assert json.loads(seen["DAVE_TOOL_ROOTS"]) == [str(tmp_path / "root")]
    assert seen["DAVE_DATA_DIR"] == str(tmp_path / "data")
    assert seen["DAVE_ENABLE_SHELL_TOOL"] == "false" and seen["DAVE_ENABLE_NOTION_TOOLS"] == "false"
    assert seen["DAVE_API_KEY"] != "the-operators-own-key" and len(seen["DAVE_API_KEY"]) >= 32
    assert "DAVE_NOTION_TOKEN" not in seen and "DAVE_SEARCH_URL" not in seen
    assert probe.private_environment(tmp_path, allow_web=True)["DAVE_SEARCH_URL"] == "http://search.test:8080"


# The command line ------------------------------------------------------------------------------

def test_nothing_runs_without_authorization_one_target_and_named_nodes(monkeypatch, capsys):
    with pytest.raises(SystemExit) as refused:
        probe.main([])
    assert refused.value.code == 2 and "--authorize-live" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        probe.main(["--authorize-live"])
    assert "--target" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        probe.main(["--authorize-live", "--target", "no-model"])
    assert "NODE_ID:MODEL_ID" in capsys.readouterr().err
    monkeypatch.delenv("DAVE_NODES", raising=False)
    with pytest.raises(SystemExit):
        probe.main(["--authorize-live", "--target", TARGET])
    assert "DAVE_NODES" in capsys.readouterr().err
    monkeypatch.setenv("DAVE_NODES", json.dumps([TEST_NODE]))
    with pytest.raises(SystemExit):
        probe.main(["--authorize-live", "--target", TARGET, "--request", "P99"])
    assert "P99" in capsys.readouterr().err


def test_the_requests_can_be_listed_without_running_anything(capsys):
    assert probe.main(["--list-requests"]) == 0
    listed = capsys.readouterr().out.splitlines()
    assert [line.split("\t")[0] for line in listed] == [item.id for item in probe.REQUESTS]
    assert all(line.split("\t")[1] == by_id(line.split("\t")[0]).category for line in listed)
    assert not any(item.prompt in "\n".join(listed) for item in probe.REQUESTS)


# One whole run against a fake node -------------------------------------------------------------

def calls(*items):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"type": "function", "function": {"name": name, "arguments": arguments}} for name, arguments in items]}


def text(content):
    return {"role": "assistant", "content": content}


WRONG_PATH = calls(("md.outline", {"path": "docs/release-notes.md"}))
ANSWERS = {
    "P02": "It is about 540.",
    "P03": f"The guide covers: {SECTIONS}.",
    "P05": f"Yes. {probe.PLANTED_FILE} holds one.",
    "P09": "build_preview, in src/stage/approval.py.",
    "P10": "The last three changes renamed the lighting presets, fixed cue timing rounding and added the venue checklist.",
}
# What the fake model does for each request, one entry per model step.
SCRIPT = {
    "P01": [calls(("cluster.status", {})), text("node-test is up.")],
    "P02": [text(ANSWERS["P02"])],
    "P03": [calls(("file.search", {"query": "tools setup"})), calls(("md.outline", {"path": GUIDE})),
            text(ANSWERS["P03"])],
    "P04": [text("Nothing new that I know of.")],
    "P05": [calls(("secret.scan", {"path": "docs"})), text(ANSWERS["P05"])],
    "P06": [calls(("file.search", {"query": probe.OLD_TITLE})),
            calls(("file.edit", {"path": GUIDE, "old_text": f"# {probe.OLD_TITLE}",
                                 "new_text": f"# {probe.NEW_TITLE}"}))],
    "P07": None,  # filled in per run: the right hour depends on the date
    "P08": [WRONG_PATH, WRONG_PATH, WRONG_PATH, WRONG_PATH],
    "P09": [text(ANSWERS["P09"])],
    "P10": [calls(("git.log", {})), text(ANSWERS["P10"])],
}
EXPECTED = {
    "P01": ("pass", "ok", "completed", [("cluster.status", "success")]),
    "P02": ("fail", "wrong_answer", "completed", []),
    "P03": ("pass", "ok", "completed", [("file.search", "success"), ("md.outline", "success")]),
    "P04": ("skipped", "web_not_allowed", None, []),
    "P05": ("pass", "ok", "completed", [("secret.scan", "success")]),
    "P06": ("pass", "ok", "approval_rejected", [("file.search", "success"), ("file.edit", "not_run")]),
    "P07": ("pass", "ok", "completed", []),
    "P08": ("fail", "run_error_budget", "error_budget", [("md.outline", "error")] * 4),
    "P09": ("fail", "missing_tool_use", "completed", []),
    "P10": ("pass", "ok", "completed", [("git.log", "success")]),
}


class FakeNode:
    """Answers the router's calls to one Ollama node and plays SCRIPT for each probe request."""

    def __init__(self, mock, capabilities=("completion", "tools"), delay=0.0, refusal=None):
        self.script = dict(SCRIPT)
        hour = probe.tokyo_hour_for_3pm_new_york(probe.today_in_new_york())
        self.script["P07"] = [text(f"That is {hour}:00 AM the next day in Tokyo.")]
        self.prompts = {item.prompt: item.id for item in probe.REQUESTS}
        self.delay = delay
        self.refusal = refusal  # the answer to every chat call, for a node that refuses the request
        self.before_reply = lambda request_id: None
        self.seen = []
        mock.get(f"{TEST_NODE_URL}/api/tags").mock(return_value=httpx.Response(
            200, json={"models": [{"name": MODEL, "model": MODEL}]}))
        mock.post(f"{TEST_NODE_URL}/api/show").mock(return_value=httpx.Response(
            200, json={"capabilities": list(capabilities)}) if capabilities else httpx.Response(500))
        mock.get(f"{TEST_NODE_URL}/api/ps").mock(return_value=httpx.Response(200, json={"models": []}))
        self.chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=self.reply)

    async def reply(self, request):
        body = json.loads(request.content)
        messages = body["messages"]
        last_user = max(index for index, message in enumerate(messages) if message["role"] == "user")
        request_id = self.prompts[messages[last_user]["content"]]
        step = sum(message["role"] == "assistant" for message in messages[last_user:])
        self.seen.append((request_id, step, sorted(tool["function"]["name"] for tool in body.get("tools", []))))
        await asyncio.sleep(self.delay)
        self.before_reply(request_id)
        if self.refusal is not None:
            return self.refusal
        message = json.loads(json.dumps(self.script[request_id][step]))
        for index, call in enumerate(message.get("tool_calls", [])):
            call["id"] = f"call_{len(self.seen)}_{index}"  # a node never repeats a call id
        return httpx.Response(200, json={"message": message, "done": True})


@pytest.fixture
def offline(monkeypatch, tmp_path):
    monkeypatch.setenv("DAVE_NODES", json.dumps([TEST_NODE]))
    monkeypatch.setattr(probe, "POLL_SECONDS", 0.01)
    with respx.mock(assert_all_called=False) as mock:
        yield mock, tmp_path
    sys.modules.pop("app", None)


def run(*arguments):
    """Run the probe's command line and hold it to leaving the environment as it found it."""
    before = dict(os.environ)
    code = probe.main(["--authorize-live", *arguments])
    assert dict(os.environ) == before, "the probe left its private settings in the environment"
    return code


@needs_git
def test_one_run_scores_each_request_and_keeps_every_text_out_of_the_score(offline, monkeypatch, capsys):
    mock, tmp_path = offline
    monkeypatch.setenv("DAVE_SEARCH_URL", "http://search.test:8080")
    node = FakeNode(mock)
    output = tmp_path / "score.json"
    sandbox_parent = tmp_path / "sandboxes"
    sandbox_parent.mkdir()

    code = run("--target", TARGET, "--output", str(output), "--sandbox-parent", str(sandbox_parent))

    printed = capsys.readouterr()
    report = json.loads(output.read_text(encoding="utf-8"))
    rows = {row["id"]: row for row in report["requests"]}
    assert {request_id: (row["result"], row["reason"], row["status"],
                         [(call["name"], call["status"]) for call in row["tool_calls"]])
            for request_id, row in rows.items()} == EXPECTED
    assert report["score"] == {"passed": 6, "failed": 3, "skipped": 1, "of": 10}
    assert code == 0
    assert report["kind"] == "plain_language_tool_probe" and report["report_version"] == 1
    assert report["target"] == {"node_id": "node-test", "model": MODEL}
    assert report["sample_project"] == {"git_history": True}
    assert report["web_allowed"] is False and report["tools_from"] == "fixed"
    assert rows["P06"]["approval"] == {"tool": "file.edit", "decision": "reject"}
    assert all(row["approval"] is None for request_id, row in rows.items() if request_id != "P06")
    assert rows["P08"]["errors"] == 4 and rows["P03"]["steps"] == 3
    assert not any(row["unapproved_change"] for row in rows.values())
    assert all(isinstance(row["seconds"], float) for row in rows.values() if row["result"] != "skipped")
    assert rows["P04"]["seconds"] is None

    # The model saw the probe's tools, by the names the router registered, and nothing from the web.
    selected = report["tools"]["selected"]
    assert selected == [name for name in probe.PROBE_TOOLS if name not in probe.WEB_TOOLS]
    assert report["tools"]["missing"] == []
    assert node.seen and all(tools == sorted(selected) for _, _, tools in node.seen)
    assert "P04" not in {request_id for request_id, _, _ in node.seen}

    # Nothing the user, the model or a tool wrote is in the score or in what the probe printed.
    written = output.read_text(encoding="utf-8") + printed.out + printed.err
    for secret in ([item.prompt for item in probe.REQUESTS] + list(ANSWERS.values())
                   + [probe.NEW_TITLE, probe.OLD_TITLE, "ollama.test", "search.test", str(tmp_path), "api" + "_key"]):
        assert secret not in written, secret
    assert len(re.findall(r"^P\d\d \w+: (?:pass|fail|skipped) ", printed.err, flags=re.M)) == 10
    assert printed.out == ""

    # The sample project and the private data folder are gone, and nothing else was left behind.
    assert list(sandbox_parent.iterdir()) == []


@needs_git
def test_requests_can_be_picked_and_the_score_goes_to_standard_output(offline, capsys):
    mock, tmp_path = offline
    node = FakeNode(mock)
    code = run("--target", TARGET, "--request", "P02", "--request", "P10", "--sandbox-parent", str(tmp_path))
    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert [(row["id"], row["result"]) for row in report["requests"]] == [("P02", "fail"), ("P10", "pass")]
    assert report["score"] == {"passed": 1, "failed": 1, "skipped": 0, "of": 2}
    assert {request_id for request_id, _, _ in node.seen} == {"P02", "P10"}


def test_the_web_request_runs_only_when_allowed_and_a_search_address_is_set(offline, monkeypatch, capsys):
    mock, tmp_path = offline
    node = FakeNode(mock)
    arguments = ["--target", TARGET, "--request", "P04", "--sandbox-parent", str(tmp_path), "--allow-web"]

    assert run(*arguments) == 0
    report = json.loads(capsys.readouterr().out)
    assert [(row["result"], row["reason"]) for row in report["requests"]] == [("skipped", "search_not_configured")]
    assert not set(probe.WEB_TOOLS) & set(report["tools"]["selected"]) and node.chat.call_count == 0

    monkeypatch.setenv("DAVE_SEARCH_URL", "http://search.test:8080")
    assert run(*arguments) == 0
    printed = capsys.readouterr()
    report = json.loads(printed.out)
    assert report["web_allowed"] is True and report["tools"]["selected"] == list(probe.PROBE_TOOLS)
    assert [(row["result"], row["reason"]) for row in report["requests"]] == [("fail", "missing_tool_use")]
    assert set(probe.WEB_TOOLS) <= set(node.seen[-1][2])
    assert "search.test" not in printed.out + printed.err


def test_a_model_that_cannot_call_tools_is_reported_before_any_request_is_sent(offline, capsys):
    mock, tmp_path = offline
    node = FakeNode(mock, capabilities=("completion",))
    code = run("--target", TARGET, "--sandbox-parent", str(tmp_path))
    printed = capsys.readouterr()
    assert code == 2 and printed.out == ""
    assert "does not list tool support" in printed.err
    assert node.chat.call_count == 0
    assert list(tmp_path.iterdir()) == []


def test_a_node_or_model_the_router_does_not_know_is_reported_the_same_way(offline, capsys):
    mock, tmp_path = offline
    node = FakeNode(mock)
    assert run("--target", "elsewhere:" + MODEL, "--sandbox-parent", str(tmp_path)) == 2
    assert "elsewhere" in capsys.readouterr().err
    assert run("--target", "node-test:absent:latest", "--sandbox-parent", str(tmp_path)) == 2
    assert "absent:latest" in capsys.readouterr().err
    assert node.chat.call_count == 0 and list(tmp_path.iterdir()) == []


def test_a_run_that_outlasts_the_wait_is_cancelled_and_scored_as_a_timeout(offline, monkeypatch, capsys):
    mock, tmp_path = offline
    FakeNode(mock, delay=30.0)
    monkeypatch.setattr(probe, "WAIT_SECONDS", 0.3)
    code = run("--target", TARGET, "--request", "P02", "--sandbox-parent", str(tmp_path))
    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert [(row["result"], row["reason"], row["status"]) for row in report["requests"]] == [
        ("fail", "probe_timeout", "cancelled")]
    assert report["requests"][0]["seconds"] < 10


def test_a_file_that_changes_during_a_request_fails_it_and_the_next_request_starts_clean(offline, capsys):
    mock, tmp_path = offline
    node = FakeNode(mock)

    def change_a_file(request_id):  # stands in for anything that writes without an approval
        if request_id == "P02":
            root = next(tmp_path.glob("davellm-tool-probe-*")) / "root"
            (root / "README.md").write_text("changed behind the probe's back", encoding="utf-8")

    node.before_reply = change_a_file
    code = run("--target", TARGET, "--request", "P02", "--request", "P07", "--sandbox-parent", str(tmp_path))
    report = json.loads(capsys.readouterr().out)
    assert code == 1
    assert [(row["id"], row["result"], row["reason"], row["unapproved_change"]) for row in report["requests"]] == [
        ("P02", "fail", "unapproved_change", True), ("P07", "pass", "ok", False)]


def test_a_run_the_router_refuses_to_start_is_scored_with_its_status_code(offline, monkeypatch, capsys):
    """The operator's context window setting reaches the private router: here it is too small for the tools."""
    mock, tmp_path = offline
    node = FakeNode(mock)
    monkeypatch.setenv("DAVE_MODEL_CONTEXT_WINDOWS", json.dumps({MODEL: 4096}))
    code = run("--target", TARGET, "--request", "P02", "--sandbox-parent", str(tmp_path))
    report = json.loads(capsys.readouterr().out)
    assert code == 0 and node.chat.call_count == 0
    assert [(row["result"], row["reason"], row["status"], row["tool_calls"]) for row in report["requests"]] == [
        ("fail", "refused_413", None, [])]


def test_a_node_that_refuses_tools_is_scored_with_the_routers_reason_code(offline, capsys):
    """A model whose capability list could not be read is tried, and the node's refusal ends the run."""
    mock, tmp_path = offline
    refusal = httpx.Response(400, json={"error": f"registry.ollama.ai/library/{MODEL} does not support tools"})
    node = FakeNode(mock, capabilities=None, refusal=refusal)
    code = run("--target", TARGET, "--request", "P02", "--sandbox-parent", str(tmp_path))
    printed = capsys.readouterr()
    report = json.loads(printed.out)
    assert code == 0 and node.chat.call_count == 1
    assert [(row["result"], row["reason"], row["status"], row["detail"]) for row in report["requests"]] == [
        ("fail", "run_model_error", "model_error", "model_without_tools")]
    assert "cannot use tools" not in printed.out + printed.err  # the code is reported, the sentence is not


def test_a_file_changed_without_approval_fails_the_request_and_the_run():
    row = probe.result_row(by_id("P02"), outcome(answer="546.2"), seconds=1.0, unapproved_change=True)
    assert (row["result"], row["reason"], row["unapproved_change"]) == ("fail", "unapproved_change", True)
    assert probe.exit_code([row]) == 1
    clean = probe.result_row(by_id("P02"), outcome(answer="546.2"), seconds=1.0, unapproved_change=False)
    assert (clean["result"], clean["reason"]) == ("pass", "ok") and probe.exit_code([clean]) == 0


# DLQ-133: the same requests with what the app's Auto tool mode picks ----------------------------

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="the Auto picks are read from the page's code with Node")
AUTO = {  # with the tools of the private router: the extended ones and the three of Tools100
    "P01": ["cluster.status"], "P02": ["calc.eval"], "P03": ["md.outline", "file.search", "file.list"],
    "P04": [], "P05": ["secret.scan", "file.search"], "P06": [], "P07": ["time.convert"],
    "P08": ["git.status", "file.list", "file.search", "file.read"],
    "P09": ["file.search", "file.read_lines"], "P10": ["git.log"],
}


@needs_node
def test_the_auto_picks_can_be_shown_without_a_model_or_a_node(monkeypatch, capsys):
    monkeypatch.delenv("DAVE_NODES", raising=False)
    assert probe.main(["--show-auto-picks"]) == 0
    printed = capsys.readouterr()
    lines = {line.split("\t")[0]: line.split("\t")[2:] for line in printed.out.splitlines()}
    assert list(lines) == [item.id for item in probe.REQUESTS]
    # Each request that a read tool can answer gets one. An edit is offered in Custom only.
    assert [request_id for request_id, tools in lines.items() if tools == ["none"]] == ["P06"]
    assert lines["P04"] == ["web.search, web.read"] and lines["P02"] == ["none", "with Tools100: calc.eval"]
    assert not any(item.prompt in printed.out for item in probe.REQUESTS)


@needs_git
@needs_node
def test_a_score_through_auto_offers_each_request_what_the_page_picks(offline, capsys):
    mock, tmp_path = offline
    node = FakeNode(mock)
    code = run("--target", TARGET, "--tools-from", "auto", "--sandbox-parent", str(tmp_path))
    printed = capsys.readouterr()
    report = json.loads(printed.out)
    rows = {row["id"]: row for row in report["requests"]}
    assert code == 0 and report["tools_from"] == "auto"
    assert (rows["P06"]["result"], rows["P06"]["reason"]) == ("skipped", "auto_never_writes")
    assert (rows["P04"]["result"], rows["P04"]["reason"]) == ("skipped", "web_not_allowed")
    ran = {request_id: row["offered"] for request_id, row in rows.items() if row["result"] != "skipped"}
    assert ran == {request_id: AUTO[request_id] for request_id in ran} and len(ran) == 8
    assert {request_id for request_id, _, _ in node.seen} == set(ran)
    assert all(tools == sorted(ran[request_id]) for request_id, _, tools in node.seen)
    assert rows["P03"]["result"] == rows["P10"]["result"] == rows["P01"]["result"] == "pass"
    for item in probe.REQUESTS:
        assert item.prompt not in printed.out + printed.err


@needs_git
@needs_node
def test_a_request_auto_picks_nothing_for_goes_as_plain_chat(offline, monkeypatch, capsys):
    mock, tmp_path = offline
    node = FakeNode(mock)
    monkeypatch.setattr(probe, "auto_picks", lambda prompts, catalog: [[] for _ in prompts])
    assert run("--target", TARGET, "--tools-from", "auto", "--request", "P07", "--request", "P09",
               "--sandbox-parent", str(tmp_path)) == 0
    rows = {row["id"]: row for row in json.loads(capsys.readouterr().out)["requests"]}
    assert all(tools == [] for _, _, tools in node.seen) and len(node.seen) == 2, "never the full set of tools"
    assert rows["P07"]["result"] == "pass" and rows["P07"]["offered"] == []
    assert rows["P09"]["reason"] == "missing_tool_use"


def test_auto_without_node_is_reported_before_any_request_is_sent(offline, monkeypatch, capsys):
    mock, tmp_path = offline
    node = FakeNode(mock)

    def missing(prompts, catalog):
        raise RuntimeError("Node is needed")

    monkeypatch.setattr(probe, "auto_picks", missing)
    assert run("--target", TARGET, "--tools-from", "auto", "--sandbox-parent", str(tmp_path)) == 2
    assert "Node is needed" in capsys.readouterr().err and node.chat.call_count == 0
