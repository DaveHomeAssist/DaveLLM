"""The steps of a finished tool run are saved with its chat, bounded, with recognized secrets hidden."""
import json

import respx

from conftest import TEST_API_KEY, TEST_NODE_URL
from davellm_saved_steps import (
    CHAT_CHARS, HIDDEN, RUN_CHARS, STEP_INPUT_CHARS, STEP_OUTPUT_CHARS, saved_text, step_details, within_limits,
)
from test_notion_tools import _persistent_loop
from test_tool_ux import call, conversation, inventory, new_run, reply, settled

AUTH = {"X-API-Key": TEST_API_KEY}


def detailed(size, name="file.read"):
    return {"name": name, "status": "success", "input": "{}", "output": "x" * (size - 2)}


def saved_size(run):
    return sum(len(step.get("input", "")) + len(step.get("output", "")) for step in run["calls"])


def test_the_steps_of_a_run_are_still_there_after_a_restart(router_factory, tmp_path):
    note = tmp_path / "note.txt"
    note.write_text("rig the truss\npassword = hunter2-long\n", encoding="utf-8")
    router, client, data_dir = router_factory(tools=True, tool_roots=[str(tmp_path)])
    cid = conversation(client)
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
            reply(tool_calls=[call("call_read", "file.read", {"path": str(note)})]),
            reply(tool_calls=[call("call_lost", "file.read", {"path": str(tmp_path / "gone.txt")})]),
            reply("Rig the truss."),
        ])
        run_id = new_run(client, conversation_id=cid, selected_tools=["file.read"]).json()["run_id"]
        assert settled(client, run_id)["status"] == "completed"

    # A second router starts from the file the first one left, with nothing else of the run.
    restarted_dir = data_dir.parent / "data-1"
    restarted_dir.mkdir()
    (restarted_dir / "dave_conversations.json").write_bytes((data_dir / "dave_conversations.json").read_bytes())
    restarted, client, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    assert restarted is not router
    assert client.get(f"/tools/agent/runs/{run_id}", headers=AUTH).status_code == 404
    shown = client.get(f"/conversations/{cid}", headers=AUTH).json()
    read, lost = shown["tool_activity"]["0"]["calls"]
    assert read["status"] == "success" and json.loads(read["input"]) == {"path": str(note)}
    assert "rig the truss" in read["output"]
    assert "hunter2" not in json.dumps(shown) and HIDDEN in read["output"]
    assert lost["status"] == "failed" and lost["error"]
    # The steps are for the reader: they are no part of the messages, which are what a model is sent.
    assert "rig the truss" not in json.dumps(shown["messages"])


def test_a_rejected_call_is_saved_with_what_it_asked_for(router_factory, tmp_path):
    _, client, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    cid = conversation(client)
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=reply(tool_calls=[
            call("call_write", "file.write", {"path": str(tmp_path / "a.txt"), "content": "new text"})]))
        run_id = new_run(client, conversation_id=cid, selected_tools=["file.write"]).json()["run_id"]
        pending = settled(client, run_id)["snapshot"]["pending_call"]
        client.post(f"/tools/agent/runs/{run_id}/decisions", headers=AUTH, json={
            **{key: pending[key] for key in ("call_id", "digest", "definition_fingerprint", "permission", "nonce")},
            "decision": "reject"})
    activity = client.get(f"/conversations/{cid}", headers=AUTH).json()["tool_activity"]["0"]
    step = activity["calls"][0]
    assert step["status"] == "not run" and json.loads(step["input"])["content"] == "new text"
    assert pending["nonce"] not in json.dumps(activity) and "output" not in step


def test_a_run_stopped_for_its_answer_keeps_the_steps_it_answered_from(router_factory, monkeypatch):
    """DLQ-114: a run short of time is asked for its answer with no tools. What it says is for the model only."""
    router, client, _ = router_factory(tools=True)
    monkeypatch.setattr(router, "answer_reserve", lambda run_seconds, step_seconds: 10_000.0)
    cid = conversation(client)
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
            reply(tool_calls=[call("call_info", "system.info", {})]),
            reply("From what I found.", tool_calls=[call("call_late", "system.info", {})]),
            reply("From what I found."),
        ])
        settled(client, new_run(client, conversation_id=cid, selected_tools=["system.info"]).json()["run_id"])
    assert router.ANSWER_NOW in route.calls.last.request.content.decode()
    shown = client.get(f"/conversations/{cid}", headers=AUTH).json()
    assert shown["messages"][-1]["content"] == "From what I found."
    steps = shown["tool_activity"]["0"]["calls"]
    assert [step["name"] for step in steps] == ["system.info"] and steps[0]["output"]
    assert router.ANSWER_NOW not in json.dumps(shown)


def test_secrets_are_hidden_before_text_is_shortened():
    text = saved_text(json.dumps({
        "content": 'DAVE_API_KEY=abc123\nport: 80\n"client_secret": "two words"\nAuthorization: Bearer abc.def',
        "token": "plain", "url": "https://dave:pw12345@host/x", "max_tokens": 9,
    }), STEP_OUTPUT_CHARS)
    for secret in ("abc123", "two words", "abc.def", "plain", "pw12345"):
        assert secret not in text
    kept = json.loads(text)
    assert kept["max_tokens"] == 9 and "port: 80" in kept["content"] and "DAVE_API_KEY=" in kept["content"]
    # A key that starts inside the limit and ends outside it is not left half readable.
    long_key = "x" * (STEP_OUTPUT_CHARS - 10) + " ghp_" + "a1" * 20
    assert "ghp_" not in saved_text(long_key, STEP_OUTPUT_CHARS)


def test_long_text_is_shortened_and_the_result_stays_readable_as_json():
    lines = {"path": "a.txt", "start_line": 1, "line_count": 40, "total_lines": 900, "text": "y" * 30_000}
    text = saved_text(json.dumps(lines), STEP_OUTPUT_CHARS)
    kept = json.loads(text)
    assert len(text) <= STEP_OUTPUT_CHARS and kept["total_lines"] == 900
    assert "more characters not saved]" in kept["text"]
    many = saved_text(json.dumps({"entries": [{"name": f"file-{n}"} for n in range(2_000)]}), STEP_OUTPUT_CHARS)
    assert len(many) < STEP_OUTPUT_CHARS + 60 and many.endswith("more characters not saved]")
    assert len(step_details({"content": "z" * 90_000}, {})["input"]) <= STEP_INPUT_CHARS
    assert saved_text("not { json", 100) == "not { json"
    assert step_details(None, {}) == {"input": "{}"}


def test_the_newest_runs_and_the_last_steps_keep_their_details():
    big = {"status": "completed", "calls": [detailed(4_000) for _ in range(15)]}
    before = json.dumps(big)
    one = within_limits({"0": big})["0"]
    assert saved_size(one) == RUN_CHARS
    assert [step.get("dropped", False) for step in one["calls"]] == [True] * 5 + [False] * 10
    assert one["calls"][0] == {"name": "file.read", "status": "success", "dropped": True}
    assert json.dumps(big) == before, "a save that fails must leave the chat as it was"

    old = {"status": "completed", "calls": [{"name": "system.info", "status": "success"}]}
    chat = {str(place): {"status": "completed", "calls": [detailed(4_000) for _ in range(9)]}
            for place in range(2, 22, 2)}
    fitted = within_limits({"0": old, **chat})
    assert list(fitted) == ["0", *chat] and fitted["0"] == old
    assert sum(map(saved_size, fitted.values())) <= CHAT_CHARS
    assert saved_size(fitted["20"]) == 36_000 and saved_size(fitted["2"]) == 0


def test_a_long_read_still_says_which_lines_it_gave(router_factory, monkeypatch, tmp_path):
    (tmp_path / "long.txt").write_text("".join(f"cue {n} go\n" for n in range(400)), encoding="utf-8")
    monkeypatch.setenv("DAVE_ENABLE_EXTENDED_TOOLS", "true")
    _, client, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    cid = conversation(client)
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
            reply(tool_calls=[call("c", "file.read_lines", {"path": "long.txt", "start_line": 1, "max_lines": 300})]),
            reply("Read it."),
        ])
        settled(client, new_run(client, conversation_id=cid, selected_tools=["file.read_lines"]).json()["run_id"])
    step = client.get(f"/conversations/{cid}", headers=AUTH).json()["tool_activity"]["0"]["calls"][0]
    assert step["status"] == "success", step
    assert step["output"].endswith("more characters not saved]") and len(step["output"]) < STEP_OUTPUT_CHARS + 60
    assert step["summary"].startswith("lines 1–300 of 400")


def test_no_part_of_a_private_key_is_saved():
    begin, end = "-----BEGIN RSA PRIVATE KEY-----", "-----END RSA PRIVATE KEY-----"
    body = ["Proc-Type: 4,ENCRYPTED", "", "MIIBOwIBAAJBAKj34GkxFhD9", "0vcNLILnGkxFhD9abc+/x=="]
    lines = ["port = 80", f'PRIVATE_KEY="{begin}', *body, f'{end}"', "after = the key"]
    whole = "\n".join(lines)
    numbered = [{"line": n, "text": line} for n, line in enumerate(lines)]
    for value in (whole, {"content": whole}, {"lines": lines}, {"numbered_lines": numbered}):
        text = saved_text(value if isinstance(value, str) else json.dumps(value), STEP_OUTPUT_CHARS)
        assert "MIIB" not in text and "0vcN" not in text and "ENCRYPTED" not in text, text
        assert "port = 80" in text and "after = the key" in text
    # A read that stopped before the end of the key.
    for value in ("\n".join(lines[:4]), json.dumps({"lines": lines[:4]})):
        assert "MIIB" not in saved_text(value, STEP_OUTPUT_CHARS)
    # A list in which one entry only names the first line of a key keeps its other entries.
    found = {"matches": [{"path": "a.md", "text": begin}, {"path": "b.md", "text": "cue 4"}]}
    assert "cue 4" in saved_text(json.dumps(found), STEP_OUTPUT_CHARS)


def test_more_ways_a_file_writes_a_secret_are_hidden():
    nested = json.dumps({"password": "hunter2 long"})  # a settings file kept as text inside another one
    for line in (
        'SECRET_KEY = "hunter2"', "DB_PASS=hunter2", "pwd: hunter2", "credential=hunter2",
        r'password = "ab\"hunter2"', nested, json.dumps(nested), 'password="open hunter2',
        "Authorization: token hunter2", 'Authorization: Digest user="a", response="hunter2"',
    ):
        text = saved_text(json.dumps({"text": f"port: 80\n{line}\nafter: 90"}), STEP_OUTPUT_CHARS)
        assert "hunter2" not in text and "port: 80" in text and "after: 90" in text, text
    assert "hunter2" not in saved_text(json.dumps({"password": ["hunter2"], "secret": {"x": "hunter2"}}), 400)
    plain = "bypass: yes, compass=north, max_tokens: 9, passed: 12"
    assert saved_text(json.dumps({"text": plain}), 400) == json.dumps({"text": plain})


def test_half_a_character_in_a_result_leaves_the_chat_readable():
    """A result can escape half of an emoji. The router could not send a chat that holds it."""
    assert saved_text('{"a": "x\\ud83d", "b": 1}', 400).encode("utf-8") == b'{"a": "x?", "b": 1}'
