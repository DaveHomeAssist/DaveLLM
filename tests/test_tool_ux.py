"""DL-TOOLUX-01: run context, error budget, continue nudge, run recording and path matches."""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import respx

from conftest import TEST_NODE_URL
from davellm_files import search_files
from davellm_run_context import (
    CONTINUE_NUDGE, RUN_CONTEXT_MAX_ENTRIES, RUN_CONTEXT_MAX_MAP_CHARS, TEXT_CALL_NUDGE, folder_map,
    looks_like_text_tool_call,
    needs_continue_nudge, tool_run_context, with_run_context, wrote_tool_call_as_text,
)
from hostile_fs import SECRET_FILES
from test_agent_lifecycle_api import AUTH, inventory, new_run, settled
from test_notion_tools import _persistent_loop

EDT = timezone(timedelta(hours=-4), "EDT")
NOW = datetime(2026, 10, 12, 19, 50, tzinfo=EDT)
SAVED_RUN_FIXTURE = Path(__file__).parent / "fixtures" / "davellm" / "run_saved.json"


def reply(content="", tool_calls=None):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return httpx.Response(200, json={"message": message, "done": True})


def call(call_id, name, arguments):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


def conversation(client):
    return client.post("/conversations/from_template", headers=AUTH, json={
        "template_name": "general",
    }).json()["conversation_id"]


# A4: context ---------------------------------------------------------------------------------

def test_context_names_date_zone_nodes_and_rules_for_the_selected_tools(tmp_path):
    (tmp_path / "notes.md").write_text("x", encoding="utf-8")
    text = tool_run_context(now=NOW, roots=[tmp_path], node_ids=["dominic", "walter"],
                            selected_tools=["cluster.status"])
    assert text.startswith("Tool run context from DaveLLM, not from the user.")
    assert "Now: Monday 2026-10-12 19:50 EDT (UTC-04:00)." in text
    assert "Cluster node ids: dominic, walter." in text
    assert "Files:" not in text and "Look before you guess" in text
    files_only = tool_run_context(now=NOW, roots=[tmp_path], node_ids=["dominic"], selected_tools=["file.search"])
    assert "notes.md" in files_only and "Cluster node ids" not in files_only
    everything = tool_run_context(now=NOW, roots=[tmp_path], node_ids=["dominic"], selected_tools=[])
    assert "notes.md" in everything and "Cluster node ids: dominic." in everything
    several = tool_run_context(now=NOW, roots=[tmp_path, tmp_path / "b"], node_ids=[], selected_tools=[])
    assert "give absolute paths inside one of" in several and "notes.md" not in several


def test_folder_map_lists_only_admitted_root_relative_names(hostile_tree):
    text = folder_map(hostile_tree.root)
    assert "README.md" in text and "docs/ (guide.md, nested/)" in text and "src/ (app.py)" in text
    for hidden in (".env", ".ssh", ".aws", ".gnupg", "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "server.pem",
                   "server.key", "client.p12", "credentials", "known_hosts", "pubring", "node_modules", ".git",
                   "venv", "outside", str(hostile_tree.base)):
        assert hidden not in text, hidden


def test_folder_map_is_bounded(tmp_path):
    for index in range(RUN_CONTEXT_MAX_ENTRIES + 30):
        (tmp_path / f"file{index:03}.txt").write_text("x", encoding="utf-8")
    lines = folder_map(tmp_path).splitlines()
    assert lines[-1] == "(more entries not shown)"
    assert len(lines) <= RUN_CONTEXT_MAX_ENTRIES + 1


# DLQ-35: Markdown one folder further down ------------------------------------------------------

def test_folder_map_names_the_markdown_files_one_folder_further_down(tmp_path):
    briefs = tmp_path / "docs" / "briefs"
    (briefs / "older").mkdir(parents=True)
    (tmp_path / "docs" / "guide.md").write_text("x", encoding="utf-8")
    (briefs / "tool-use.md").write_text("x", encoding="utf-8")
    (briefs / "Notes.MD").write_text("x", encoding="utf-8")
    (briefs / "data.json").write_text("{}", encoding="utf-8")
    (briefs / "older" / "too-deep.md").write_text("x", encoding="utf-8")
    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "module.py").write_text("x", encoding="utf-8")
    assert folder_map(tmp_path).splitlines() == [
        "docs/ (briefs/, guide.md)",
        "  docs/briefs/: Notes.MD, tool-use.md",
        "src/ (pkg/)",
    ]


def test_folder_map_keeps_secrets_and_outside_links_out_of_the_deeper_level(hostile_tree):
    nested = hostile_tree.at("docs/nested")
    (nested / "plan.md").write_text("x", encoding="utf-8")
    (nested / "id_rsa.md").write_text("x", encoding="utf-8")
    (nested / ".env.md").write_text("x", encoding="utf-8")
    (nested / "outside.md").symlink_to(hostile_tree.outside / "notes.txt")
    text = folder_map(hostile_tree.root)
    assert "  docs/nested/: plan.md" in text.splitlines()
    for hidden in ("id_rsa.md", ".env.md", "outside.md", "known_hosts", str(hostile_tree.base)):
        assert hidden not in text, hidden


def test_folder_map_spends_its_entry_limit_on_the_two_levels_first(tmp_path):
    deep = tmp_path / "docs" / "notes"
    deep.mkdir(parents=True)
    for index in range(RUN_CONTEXT_MAX_ENTRIES):
        (deep / f"note{index:03}.md").write_text("x", encoding="utf-8")
    for index in range(RUN_CONTEXT_MAX_ENTRIES - 12):
        (tmp_path / f"file{index:03}.txt").write_text("x", encoding="utf-8")
    lines = folder_map(tmp_path).splitlines()
    # 108 files, docs/ and docs/notes/ leave ten of the 120 entries for Markdown names.
    deeper = next(line for line in lines if line.startswith("  docs/notes/: "))
    assert deeper.count(".md") == 10 and "note009.md" in deeper and "note010.md" not in deeper
    assert lines[-1] == "(more entries not shown)"
    assert sum(line.startswith("file") for line in lines) == RUN_CONTEXT_MAX_ENTRIES - 12


def test_folder_map_adds_no_deeper_level_when_the_two_levels_fill_it(tmp_path):
    deep = tmp_path / "docs" / "notes"
    deep.mkdir(parents=True)
    (deep / "plan.md").write_text("x", encoding="utf-8")
    for index in range(RUN_CONTEXT_MAX_ENTRIES + 30):
        (tmp_path / f"file{index:03}.txt").write_text("x", encoding="utf-8")
    text = folder_map(tmp_path)
    assert "plan.md" not in text and text.splitlines()[-1] == "(more entries not shown)"


def test_folder_map_stays_inside_its_size_limit_with_the_deeper_level(tmp_path):
    for folder in range(8):
        deep = tmp_path / f"area{folder}" / "notes"
        deep.mkdir(parents=True)
        for index in range(12):
            (deep / f"{'long-name-' * 6}{index:02}.md").write_text("x", encoding="utf-8")
    text = folder_map(tmp_path)
    assert len(text) <= RUN_CONTEXT_MAX_MAP_CHARS + len("\n(more entries not shown)")
    lines = text.splitlines()
    assert lines[-1] == "(more entries not shown)"
    # Every top-level folder is still named: the deeper level only takes the room they leave.
    assert [line for line in lines if not line.startswith(" ")][:8] == [f"area{folder}/ (notes/)" for folder in range(8)]


def test_context_says_what_the_indented_lines_are(tmp_path):
    (tmp_path / "docs" / "briefs").mkdir(parents=True)
    (tmp_path / "docs" / "briefs" / "tool-use.md").write_text("x", encoding="utf-8")
    text = tool_run_context(now=NOW, roots=[tmp_path], node_ids=[], selected_tools=["file.search"])
    assert "an indented line names the Markdown files one folder further down" in text
    assert "docs/ (briefs/)\n  docs/briefs/: tool-use.md" in text


# DLQ-35: path hints ----------------------------------------------------------------------------

def test_tools_that_need_an_existing_file_say_where_its_path_comes_from(router_factory, monkeypatch, tmp_path):
    monkeypatch.setenv("DAVE_ENABLE_EXTENDED_TOOLS", "true")
    router, _, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    catalog = router.HARNESS_REGISTRY.public_catalog()

    def path_hint(name):
        return catalog[name]["parameters"]["properties"]["path"]["description"]

    for name in ("file.read_lines", "md.outline", "md.section", "file.edit"):
        assert path_hint(name) == (
            "A file path relative to the tool root, or absolute inside it. Do not guess it: take it from "
            "file.search (which also matches file names) or file.list."
        ), name
    # The two tools a model looks with keep the plain wording: their path is optional and defaults to the root.
    for name in ("file.list", "file.search"):
        assert path_hint(name) == "Relative to the tool root, or absolute inside it.", name
    # The qualified built-ins carry no hint: their definitions are pinned.
    for name in ("file.read", "file.write", "file.append"):
        assert "description" not in catalog[name]["parameters"]["properties"]["path"], name


def test_context_goes_after_the_leading_system_messages():
    messages = [{"role": "system", "content": "primary"}, {"role": "user", "content": "hi"}]
    assert with_run_context(messages, "ctx") == [
        {"role": "system", "content": "primary"}, {"role": "system", "content": "ctx"},
        {"role": "user", "content": "hi"},
    ]
    assert with_run_context([{"role": "user", "content": "hi"}], "ctx")[0] == {"role": "system", "content": "ctx"}


def test_nudge_only_after_a_silent_step_that_followed_tool_results():
    after_tool = [{"role": "user", "content": "q"}, {"role": "tool", "content": "{}"}]
    assert needs_continue_nudge(after_tool, {"message": {"role": "assistant", "content": "  "}})
    assert not needs_continue_nudge(after_tool, {"message": {"role": "assistant", "content": "Answer"}})
    assert not needs_continue_nudge(after_tool, {"message": {"content": "", "tool_calls": [{"id": "x"}]}})
    assert not needs_continue_nudge([{"role": "user", "content": "q"}], {"message": {"content": ""}})


def test_run_sends_context_after_primary_and_defaults_error_budget_to_four(router_factory, tmp_path):
    (tmp_path / "notes.md").write_text("x", encoding="utf-8")
    _, client, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    conversation_id = conversation(client)
    with respx.mock(assert_all_called=True) as mock:
        inventory(client, mock)
        route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=reply("Done."))
        created = new_run(client, conversation_id=conversation_id, selected_tools=["file.read"])
        assert created.status_code == 200, created.text
        final = settled(client, created.json()["run_id"])
    sent = json.loads(route.calls.last.request.content)["messages"]
    assert sent[0]["role"] == "system" and "Tool run context" not in sent[0]["content"]
    assert sent[1]["role"] == "system" and sent[1]["content"].startswith("Tool run context from DaveLLM")
    assert "notes.md" in sent[1]["content"] and str(tmp_path) not in sent[1]["content"]
    assert sent[-1] == {"role": "user", "content": "Say done"}
    assert final["snapshot"]["budget"]["errors"] == 4


# A7: continue nudge ---------------------------------------------------------------------------

def test_continue_nudge_asks_once_after_a_silent_step(router_factory):
    _, client, _ = router_factory(tools=True)
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
            reply(tool_calls=[call("call_info", "system.info", {})]), reply(""), reply("All set."),
        ])
        created = new_run(client, selected_tools=["system.info"])
        final = settled(client, created.json()["run_id"])
    assert final["status"] == "completed" and final["snapshot"]["last_content"] == "All set."
    assert len(route.calls) == 3 and final["snapshot"]["steps"] == 2
    nudged = json.loads(route.calls[2].request.content)["messages"]
    assert nudged[-1] == {"role": "system", "content": CONTINUE_NUDGE}
    assert CONTINUE_NUDGE not in json.dumps(final["snapshot"]["transcript"])


# DLQ-151: one more try when the node cannot read the model's tool call --------------------------

UNREADABLE_CALL = "XML syntax error on line 3: element <function> closed by </parameter>"


def unreadable():
    return httpx.Response(500, json={"error": UNREADABLE_CALL})


def test_a_tool_call_the_node_could_not_read_is_asked_for_once_more(router_factory):
    _, client, _ = router_factory(tools=True)
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
            unreadable(), reply(tool_calls=[call("call_info", "system.info", {})]), reply("All set."),
        ])
        created = new_run(client, selected_tools=["system.info"])
        final = settled(client, created.json()["run_id"])
    assert final["status"] == "completed" and final["snapshot"]["last_content"] == "All set."
    assert final["snapshot"]["steps"] == 2 and final["snapshot"]["budget"]["errors"] == 4
    # The same request again, and each request is in the run's usage.
    assert route.calls[0].request.content == route.calls[1].request.content
    assert [usage["status"] for usage in final["model_usage"]] == ["error", "completed", "completed"]
    assert "XML" not in json.dumps(final)


def test_a_second_unreadable_tool_call_ends_the_run(router_factory):
    _, client, _ = router_factory(tools=True)
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=lambda _request: unreadable())
        created = new_run(client, selected_tools=["system.info"])
        final = settled(client, created.json()["run_id"])
    assert final["status"] == "model_error" and len(route.calls) == 2
    assert "XML" not in json.dumps(final)


def test_another_server_error_is_not_asked_again(router_factory):
    _, client, _ = router_factory(tools=True)
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(
            return_value=httpx.Response(500, json={"error": "model runner has unexpectedly stopped"}))
        created = new_run(client, selected_tools=["system.info"])
        final = settled(client, created.json()["run_id"])
    assert final["status"] == "model_error" and len(route.calls) == 1


def test_a_run_outside_the_lifecycle_is_not_asked_again(router_factory):
    """Evaluation runs have no nudge either, so a score counts every unreadable call."""
    router, _, _ = router_factory(tools=True)
    binding = router.HostRunBinding(node_url=TEST_NODE_URL, model="m", max_tokens=16, temperature=0.0,
                                    user_id="u", project_id=None, brain_revision=None, brain_digest=None,
                                    context_budget={})
    token = router.HOST_RUN_CONTEXT.set(binding)
    schema = {"type": "function", "function": {"name": "system.info", "parameters": {"type": "object"}}}
    try:
        with respx.mock(assert_all_called=True) as mock:
            route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=unreadable())
            with pytest.raises(httpx.HTTPStatusError):
                asyncio.run(router.invoke_harness_model([{"role": "user", "content": "q"}], [schema]))
            assert len(route.calls) == 1
    finally:
        router.HOST_RUN_CONTEXT.reset(token)


# B1: recording a run in its conversation ------------------------------------------------------

def test_completed_run_records_question_and_answer_once(router_factory):
    router, client, _ = router_factory(tools=True)
    conversation_id = conversation(client)
    with respx.mock(assert_all_called=True) as mock:
        inventory(client, mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=reply("Done."))
        run_id = new_run(client, conversation_id=conversation_id).json()["run_id"]
        settled(client, run_id)
    # DLQ-02: the router recorded the run itself; no /record call was needed.
    expected = [{"role": "user", "content": "Say done"}, {"role": "assistant", "content": "Done."}]
    assert router.CONVERSATIONS[conversation_id]["messages"] == expected
    assert router.load_conversations()[conversation_id]["messages"] == expected
    recorded = client.post(f"/tools/agent/runs/{run_id}/record", headers=AUTH)
    assert recorded.status_code == 200 and recorded.json() == {
        "recorded": True, "conversation_id": conversation_id, "messages": 2,
    }
    again = client.post(f"/tools/agent/runs/{run_id}/record", headers=AUTH)
    assert again.json() == recorded.json()
    assert len(router.CONVERSATIONS[conversation_id]["messages"]) == 2
    assert client.post(f"/tools/agent/runs/{run_id}/record").status_code == 401
    assert client.post("/tools/agent/runs/run_missing/record", headers=AUTH).status_code == 404


def test_a_recorded_run_titles_its_chat_from_the_first_message(router_factory):
    """DLQ-25: the run's own question on a first exchange, else the question the chat already holds."""
    router, client, _ = router_factory(tools=True)
    fresh, older = conversation(client), conversation(client)
    router.CONVERSATIONS[older]["messages"] = [{"role": "user", "content": "Which tools are on?"}]
    with respx.mock(assert_all_called=True) as mock:
        inventory(client, mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=reply("Done."))
        for conversation_id in (fresh, older):
            settled(client, new_run(client, conversation_id=conversation_id).json()["run_id"])
    assert router.load_conversations()[fresh]["title"] == "Say done"
    assert router.load_conversations()[older]["title"] == "Which tools are on?"


def test_activity_roundtrip_clear_and_retry(router_factory, monkeypatch):
    router, client, _ = router_factory(tools=True)
    cid = conversation(client)
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
            reply(tool_calls=[call("call_info", "system.info", {})]), reply("Done."),
        ])
        endpoint = None
        with monkeypatch.context() as patch:
            def fail(*args):
                raise router.PersistenceError("test")
            patch.setattr(router, "save_conversations", fail)
            rid = new_run(client, conversation_id=cid, selected_tools=["system.info"]).json()["run_id"]
            assert settled(client, rid)["status"] == "completed"
            endpoint = f"/tools/agent/runs/{rid}/record"
            assert not router.CONVERSATIONS[cid]["messages"], "a failed write must not count as recorded"
            assert client.post(endpoint, headers=AUTH).status_code >= 500
            assert not router.CONVERSATIONS[cid]["messages"]
    assert client.post(endpoint, headers=AUTH).json()["recorded"]
    saved = router.load_conversations()[cid]
    activity = client.get(f"/conversations/{cid}", headers=AUTH).json()["tool_activity"]
    assert activity == saved["tool_activity"]
    step = activity["0"]["calls"][0]
    assert step["name"] == "system.info" and step["status"] == "success"
    assert set(step) <= {"name", "status", "duration_ms", "input", "output"}
    assert "system.info" not in json.dumps(saved["messages"])
    client.post(f"/conversations/{cid}/clear", headers=AUTH)
    assert not router.load_conversations()[cid].get("tool_activity")


def test_record_refuses_unfinished_or_unattached_runs_and_failed_runs_keep_only_the_question(
    router_factory, tmp_path,
):
    router, client, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    conversation_id = conversation(client)
    missing = str(tmp_path / "missing.txt")
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        route = mock.post(f"{TEST_NODE_URL}/api/chat")
        route.mock(return_value=reply("Done."))
        unattached = new_run(client).json()["run_id"]
        settled(client, unattached)
        route.mock(return_value=reply(tool_calls=[call("call_write", "file.write", {"path": missing, "content": "x"})]))
        paused = new_run(client, conversation_id=conversation_id, selected_tools=["file.write"]).json()["run_id"]
        assert settled(client, paused)["status"] == "approval_required"
        route.mock(return_value=reply("I will look first.", [
            call("call_a", "file.read", {"path": missing}), call("call_b", "file.read", {"path": missing}),
        ]))
        failed = new_run(client, conversation_id=conversation_id, selected_tools=["file.read"],
                         error_budget=2).json()["run_id"]
        assert settled(client, failed)["status"] == "error_budget"
    assert client.post(f"/tools/agent/runs/{unattached}/record", headers=AUTH).status_code == 409
    assert client.post(f"/tools/agent/runs/{paused}/record", headers=AUTH).status_code == 409
    assert client.post(f"/tools/agent/runs/{failed}/record", headers=AUTH).json()["messages"] == 1
    assert router.CONVERSATIONS[conversation_id]["messages"] == [{"role": "user", "content": "Say done"}]


# A5: path matches ------------------------------------------------------------------------------

def test_file_search_returns_matching_paths_and_never_protected_names(hostile_tree):
    root = hostile_tree.root
    (root / "docs" / "TOOLS100_SETUP.md").write_text("# Switching on tools\n", encoding="utf-8")

    def resolve(path):
        return (root / path).resolve()

    found = search_files({"query": "setup"}, resolve=resolve, roots=[root])
    assert found["path_matches"] == ["docs/TOOLS100_SETUP.md"]
    assert [match["path"] for match in found["matches"]] == ["docs/guide.md"]
    for query in ("env", "id_", "ssh", "pem"):
        shown = search_files({"query": query}, resolve=resolve, roots=[root])["path_matches"]
        assert not any(secret in shown for secret in SECRET_FILES), (query, shown)


# Text-form tool calls (qwen3-coder writes the call into its reply text) -------------------------

TEXT_CALL = ("I need to find the guide first. <function=file.search> <parameter=query> tools setup guide "
             "</parameter> </function> </tool_call>")


SYNTAX_ANSWER = ("qwen3-coder writes calls like `<function=file.search>`. A full one looks like this:\n"
                 "```\n<function=file.search>\n<parameter=query>setup</parameter>\n</function>\n```")


def test_text_form_tool_calls_are_recognised_only_without_a_structured_call():
    assert looks_like_text_tool_call(TEXT_CALL)
    assert looks_like_text_tool_call("Let me look.\n<function=file.search>\n<parameter=query>\nsetup\n</parameter>")
    assert looks_like_text_tool_call("<function=git.status></function>")
    assert looks_like_text_tool_call("<tool_call>\n{\"name\": \"file.list\"}\n</tool_call>")
    assert not looks_like_text_tool_call("Functions such as file.search take a query.")
    assert not looks_like_text_tool_call(None)


def test_markup_in_code_or_prose_is_an_answer_not_a_call():
    # Codex review on #92: only a call-shaped ending counts; quoted or mentioned markup is an answer.
    assert not looks_like_text_tool_call(SYNTAX_ANSWER)
    assert not looks_like_text_tool_call("The <function=x> tag opens a call and </function> closes it. That is all.")
    assert not looks_like_text_tool_call("A call starts with <function=file.search>")
    assert not looks_like_text_tool_call("The <tool_call> wrapper holds JSON.")
    assert not looks_like_text_tool_call('<tool_call>{"arguments": {}}</tool_call>')
    assert wrote_tool_call_as_text({"message": {"role": "assistant", "content": TEXT_CALL}})
    assert not wrote_tool_call_as_text({"message": {"content": TEXT_CALL, "tool_calls": [{"id": "x"}]}})


def test_text_form_tool_call_gets_one_nudge_in_the_same_step(router_factory):
    _, client, _ = router_factory(tools=True)
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[reply(TEXT_CALL), reply("Done.")])
        final = settled(client, new_run(client, selected_tools=["system.info"]).json()["run_id"])
    assert final["status"] == "completed" and final["snapshot"]["last_content"] == "Done."
    assert len(route.calls) == 2 and final["snapshot"]["steps"] == 1
    assert json.loads(route.calls[1].request.content)["messages"][-1] == {"role": "system", "content": TEXT_CALL_NUDGE}
    assert TEXT_CALL_NUDGE not in json.dumps(final["snapshot"]["transcript"])


def test_record_never_saves_tool_call_markup_as_the_answer(router_factory):
    router, client, _ = router_factory(tools=True)
    conversation_id = conversation(client)
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=reply(TEXT_CALL))
        run_id = new_run(client, conversation_id=conversation_id).json()["run_id"]
        final = settled(client, run_id)
    assert final["status"] == "completed" and len(route.calls) == 2  # one nudge, then the run ends
    assert client.post(f"/tools/agent/runs/{run_id}/record", headers=AUTH).json()["messages"] == 1
    assert router.CONVERSATIONS[conversation_id]["messages"] == [{"role": "user", "content": "Say done"}]


def test_an_answer_about_call_syntax_is_neither_nudged_nor_dropped(router_factory):
    router, client, _ = router_factory(tools=True)
    conversation_id = conversation(client)
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=reply(SYNTAX_ANSWER))
        run_id = new_run(client, conversation_id=conversation_id).json()["run_id"]
        final = settled(client, run_id)
    assert final["status"] == "completed" and len(route.calls) == 1
    assert client.post(f"/tools/agent/runs/{run_id}/record", headers=AUTH).json()["messages"] == 2
    assert router.CONVERSATIONS[conversation_id]["messages"][-1] == {"role": "assistant", "content": SYNTAX_ANSWER}


def test_run_finished_by_an_approval_is_recorded_without_the_renderer(router_factory, tmp_path):
    router, client, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    conversation_id = conversation(client)
    target = str(tmp_path / "note.txt")
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
            reply(tool_calls=[call("call_write", "file.write", {"path": target, "content": "x"})]),
            reply("Wrote it."),
        ])
        run_id = new_run(client, conversation_id=conversation_id, selected_tools=["file.write"]).json()["run_id"]
        paused = settled(client, run_id)
        assert paused["status"] == "approval_required"
        assert router.CONVERSATIONS[conversation_id]["messages"] == []
        pending = paused["snapshot"]["pending_call"]
        decided = client.post(f"/tools/agent/runs/{run_id}/decisions", headers=AUTH, json={
            **{key: pending[key] for key in (
                "call_id", "digest", "definition_fingerprint", "permission", "nonce")},
            "decision": "approve",
        })
    assert decided.json()["status"] == "completed"
    assert router.load_conversations()[conversation_id]["messages"] == [
        {"role": "user", "content": "Say done"}, {"role": "assistant", "content": "Wrote it."},
    ]


def test_a_saved_run_is_what_the_browser_fixture_answers_with(router_factory, monkeypatch, tmp_path):
    """DLQ-65: `tests/browser_console.cjs` answers for the router with this file when a run is saved.

    The file holds what `/record` answers and what the chat holds afterwards, for a run whose one
    `file.edit` call was approved. This test holds the router to it, so change the file only together
    with that fixture.
    """
    fixture = json.loads(SAVED_RUN_FIXTURE.read_text(encoding="utf-8"))
    question, answer = fixture["messages"]
    notes = tmp_path / "notes.txt"
    notes.write_text("before\n", encoding="utf-8")
    monkeypatch.setenv("DAVE_ENABLE_EXTENDED_TOOLS", "true")
    _, client, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    conversation_id = conversation(client)
    edit = {"path": "notes.txt", "old_text": "before", "new_text": "after", "expected_count": 1}
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
            reply(tool_calls=[call("call_edit", "file.edit", edit)]), reply(answer["content"]),
        ])
        run_id = new_run(client, conversation_id=conversation_id, selected_tools=["file.edit"],
                         messages=[question]).json()["run_id"]
        pending = settled(client, run_id)["snapshot"]["pending_call"]
        decided = client.post(f"/tools/agent/runs/{run_id}/decisions", headers=AUTH, json={
            **{key: pending[key] for key in (
                "call_id", "digest", "definition_fingerprint", "permission", "nonce")},
            "decision": "approve",
        })
    assert decided.json()["status"] == "completed" and notes.read_text(encoding="utf-8") == "after\n"

    recorded = client.post(f"/tools/agent/runs/{run_id}/record", headers=AUTH)
    assert recorded.status_code == 200
    assert recorded.json() == {**fixture["record"], "conversation_id": conversation_id}
    shown = client.get(f"/conversations/{conversation_id}", headers=AUTH).json()
    assert shown["messages"] == fixture["messages"]
    # The chat had no title of its own, so its first question gives it one (DLQ-25).
    assert shown["title"] == fixture["title"] == question["content"]
    # The activity is filed under the place of the question, the first turn of this chat.
    assert list(shown["tool_activity"]) == ["0"]
    activity, expected = shown["tool_activity"]["0"], json.loads(json.dumps(fixture["saved_activity"]))
    # How long the call took differs from run to run. Both sides give it as a number of milliseconds.
    for side in (activity, expected):
        took = side["calls"][0].pop("duration_ms")
        assert isinstance(took, (int, float)) and not isinstance(took, bool) and took >= 0, side
    assert activity == expected


def test_a_finished_run_whose_conversation_was_deleted_records_nothing_and_raises_nothing(
    router_factory, tmp_path,
):
    router, client, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    conversation_id = conversation(client)
    target = str(tmp_path / "note.txt")
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(
            return_value=reply(tool_calls=[call("call_write", "file.write", {"path": target, "content": "x"})]))
        run_id = new_run(client, conversation_id=conversation_id, selected_tools=["file.write"]).json()["run_id"]
        pending = settled(client, run_id)["snapshot"]["pending_call"]
        del router.CONVERSATIONS[conversation_id]
        rejected = client.post(f"/tools/agent/runs/{run_id}/decisions", headers=AUTH, json={
            **{key: pending[key] for key in (
                "call_id", "digest", "definition_fingerprint", "permission", "nonce")},
            "decision": "reject",
        })
    assert rejected.status_code == 200 and rejected.json()["status"] == "approval_rejected"
    assert conversation_id not in router.CONVERSATIONS
    assert client.post(f"/tools/agent/runs/{run_id}/record", headers=AUTH).status_code == 404
