"""DLQ-01: what a streamed reply showed is what the conversation keeps, however the stream ends.

DLQ-25: a chat takes its title from its first message when that message is saved, so every ending
of the reply leaves the same title a complete reply does.

DLQ-34: a node stream that closes without Ollama's final ``done`` line is an ending like the others.
The reply is not complete, so the text shown is kept marked incomplete with one fixed reason.
"""

import asyncio
import json
from pathlib import Path

import httpx
import pytest
import respx

from conftest import TEST_NODE_URL, ollama_chat_json, ollama_chat_ndjson
from test_api_contracts import AUTH, MODEL_ID, TOOL_CALL, chat_body, mock_inventory


def line(content, done=False):
    return (json.dumps({"message": {"role": "assistant", "content": content}, "done": done}) + "\n").encode()


class BreaksAfter(httpx.AsyncByteStream):
    """A node reply that sends some lines, then fails the way a real transport can."""

    def __init__(self, error, *lines):
        self.error, self.lines = error, lines

    async def __aiter__(self):
        for item in self.lines:
            yield item
        raise self.error

    async def aclose(self):
        pass


def broken_reply(error, *lines):
    return httpx.Response(200, headers={"content-type": "application/x-ndjson"}, stream=BreaksAfter(error, *lines))


def events(text):
    return [json.loads(block[6:]) for block in text.split("\n\n") if block.startswith("data: ")]


def saved(router, conversation_id):
    return json.loads(router.DATA_FILE.read_text())[conversation_id]["messages"]


@pytest.mark.parametrize("error, message", [
    (httpx.ReadTimeout("idle"), "Node timed out"),
    (httpx.ReadError("reset by peer"), "Connection to node lost"),
    (httpx.RemoteProtocolError("peer closed"), "Connection to node lost"),
    (RuntimeError("secret internal detail"), "Unexpected error while streaming"),
])
def test_a_partial_reply_survives_a_transport_failure(router_factory, error, message):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=broken_reply(error, line("Half "), line("an answer")))
        response = client.post("/chat/stream", headers=AUTH, json=chat_body("broken"))

    sent = events(response.text)
    assert [e["token"] for e in sent if e.get("token")] == ["Half ", "an answer"]
    assert [e for e in sent if "error" in e] == [{"error": message, "done": True}]
    assert sent[-1] == {"token": "", "done": True, "message_count": 2}
    expected = [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "Half an answer", "incomplete": True, "error": message, "origin": {"model": "inventory-model:latest", "node_id": "node-test"}},
    ]
    assert router.CONVERSATIONS["broken"]["messages"] == expected
    assert saved(router, "broken") == expected
    assert "secret internal detail" not in response.text
    assert not router.COST_LOG.exists()


def test_a_failure_before_any_text_keeps_the_user_turn_and_no_empty_reply(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=httpx.ConnectError("refused"))
        response = client.post("/chat/stream", headers=AUTH, json=chat_body("refused"))

    assert [e for e in events(response.text) if "error" in e] == [{"error": "Cannot connect to node", "done": True}]
    assert saved(router, "refused") == [{"role": "user", "content": "hello"}]


def test_the_user_turn_is_on_disk_before_the_node_is_asked(router_factory):
    router, client, _ = router_factory()
    seen_on_disk = []

    def node(request):
        seen_on_disk.append(saved(router, "first"))
        return httpx.Response(200, content=line("Hi", done=True), headers={"content-type": "application/x-ndjson"})

    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        client.post("/chat/stream", headers=AUTH, json=chat_body("first"))

    assert seen_on_disk == [[{"role": "user", "content": "hello"}]]
    assert saved(router, "first")[-1] == {"role": "assistant", "content": "Hi", "origin": {"model": "inventory-model:latest", "node_id": "node-test"}}


def test_a_failed_save_of_the_user_turn_asks_no_node(router_factory, monkeypatch):
    router, client, _ = router_factory()

    def fail(_data):
        raise router.PersistenceError("disk full")

    with respx.mock(assert_all_called=False) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=httpx.Response(200, content=line("x", True)))
        monkeypatch.setattr(router, "save_conversations", fail)
        response = client.post("/chat/stream", headers=AUTH, json=chat_body("nodisk"))

    assert route.call_count == 0
    sent = events(response.text)
    assert [e for e in sent if "error" in e] == [{"error": "Changes could not be saved to disk", "done": True}]
    assert router.CONVERSATIONS["nodisk"]["messages"] == []
    # DLQ-25: the message was not kept, so neither is a title made from it.
    assert router.CONVERSATIONS["nodisk"]["title"] == router.DEFAULT_CONVO_TITLE


@pytest.mark.asyncio
async def test_stop_keeps_the_partial_reply_marked_stopped(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(
            return_value=broken_reply(asyncio.CancelledError(), line("Stopped "), line("here")),
        )
        response = await router.chat_stream(router.ChatRequest(**chat_body("stopped")), None, "default")
        body = response.body_iterator
        tokens = []
        async for chunk in body:
            event = json.loads(chunk[6:])
            if event.get("token"):
                tokens.append(event["token"])
            if len(tokens) == 2:
                break
        await body.aclose()  # what Starlette does when the client goes away

    assert tokens == ["Stopped ", "here"]
    expected = {"role": "assistant", "content": "Stopped here", "incomplete": True,
                "error": router.STREAM_STOPPED, "origin": {"model": "inventory-model:latest", "node_id": "node-test"}}
    assert router.CONVERSATIONS["stopped"]["messages"][-1] == expected
    assert saved(router, "stopped")[-1] == expected
    assert router.NODE_ACTIVITY.in_flight(TEST_NODE_URL) == 0


@pytest.mark.asyncio
async def test_stop_before_any_text_saves_only_the_user_turn(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=False) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=broken_reply(asyncio.CancelledError()))
        response = await router.chat_stream(router.ChatRequest(**chat_body("early-stop")), None, "default")
        body = response.body_iterator
        await body.__anext__()  # the waiting status
        await body.aclose()

    assert saved(router, "early-stop") == [{"role": "user", "content": "hello"}]
    assert MODEL_ID  # same inventory as the contract tests


# DLQ-34: the node closes the stream without its final line ------------------------------------

ENDED_EARLY = "Node ended the reply before it finished"
ORIGIN = {"model": "inventory-model:latest", "node_id": "node-test"}
THINKING_LINE = (json.dumps({"message": {"role": "assistant", "content": "", "thinking": "plan"}, "done": False}) + "\n").encode()
TOOL_CALL_LINE = (json.dumps({"message": {"role": "assistant", "content": "", "tool_calls": [TOOL_CALL]}, "done": False}) + "\n").encode()


def ends_early(*lines):
    """A node reply whose connection closes cleanly before Ollama's final ``done`` line."""
    return httpx.Response(200, headers={"content-type": "application/x-ndjson"}, content=b"".join(lines))


def test_a_reply_the_node_ends_early_is_kept_marked_incomplete(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ends_early(line("Half "), line("an answer")))
        response = client.post("/chat/stream", headers=AUTH, json=chat_body("cut-short"))

    sent = events(response.text)
    assert [e["token"] for e in sent if e.get("token")] == ["Half ", "an answer"]
    assert [e for e in sent if "error" in e] == [{"error": ENDED_EARLY, "done": True}]
    assert not any("stats" in e or "sources" in e for e in sent)
    assert sent[-1] == {"token": "", "done": True, "message_count": 2}
    expected = [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "Half an answer", "incomplete": True, "error": ENDED_EARLY, "origin": ORIGIN},
    ]
    assert router.CONVERSATIONS["cut-short"]["messages"] == expected
    assert saved(router, "cut-short") == expected
    assert router.STREAM_ENDED_EARLY == ENDED_EARLY
    assert not router.COST_LOG.exists()
    assert router.NODE_ACTIVITY.in_flight(TEST_NODE_URL) == 0


def test_an_early_end_is_recorded_for_the_operator_without_any_reply_text(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ends_early(line("Half an answer")))
        client.post("/chat/stream", headers=AUTH, json=chat_body("cut-short"))

    assert [e["event"] for e in router.RECENT_ERRORS] == ["stream_ended_early"]
    assert "Half" not in json.dumps(router.RECENT_ERRORS)


@pytest.mark.parametrize("lines", [(), (THINKING_LINE,), (TOOL_CALL_LINE,), (line("  \n"),)],
                         ids=["nothing at all", "only reasoning", "only a tool call", "only blank text"])
def test_an_early_end_before_any_visible_text_saves_no_reply(router_factory, lines):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ends_early(*lines))
        response = client.post("/chat/stream", headers=AUTH, json=chat_body("cut-empty"))

    sent = events(response.text)
    assert [e for e in sent if "error" in e] == [{"error": ENDED_EARLY, "done": True}]
    assert not any("notice" in e for e in sent)  # a cut off tool call is not a finished tool-call-only reply
    assert sent[-1] == {"token": "", "done": True, "message_count": 1}
    assert saved(router, "cut-empty") == [{"role": "user", "content": "hello"}]
    assert "plan" not in response.text


def test_an_early_end_reports_a_failed_save_of_the_partial_reply(router_factory, monkeypatch):
    """The error event is written after the save, so it is the failed save that the client reads."""
    router, client, _ = router_factory()
    real_save = router.save_conversations
    saves = []

    def fail(data):
        saves.append(1)
        if len(saves) == 1:  # DLQ-01: the user turn is saved before the node is asked
            return real_save(data)
        raise router.PersistenceError("disk full")

    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ends_early(line("Half an answer")))
        monkeypatch.setattr(router, "save_conversations", fail)
        response = client.post("/chat/stream", headers=AUTH, json=chat_body("cut-nodisk"))

    assert [e for e in events(response.text) if "error" in e] == [{"error": "Changes could not be saved to disk", "done": True}]
    assert [m["role"] for m in router.CONVERSATIONS["cut-nodisk"]["messages"]] == ["user"]


EARLY_END_FIXTURE = Path(__file__).parent / "fixtures" / "davellm" / "stream_ended_early.json"


def early_end_exchange(client):
    """What /chat/stream sends, and what the conversation then holds, when the node ends a reply early."""
    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ends_early(line("Half "), line("an answer")))
        response = client.post("/chat/stream", headers=AUTH, json=chat_body("cut-short"))
        shown = client.get("/conversations/cut-short", headers=AUTH).json()
    return {"events": events(response.text), "messages": shown["messages"]}


def test_the_stored_early_end_is_what_the_routes_send(router_factory):
    """tests/test_composer.mjs feeds these events to the app and compares its reply with these messages."""
    _, client, _ = router_factory()
    fixture = json.loads(EARLY_END_FIXTURE.read_text(encoding="utf-8"))
    assert early_end_exchange(client) == {key: fixture[key] for key in ("events", "messages")}


def test_a_reply_that_ends_with_its_final_line_is_still_complete(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ends_early(line("Whole "), line("answer", done=True)))
        response = client.post("/chat/stream", headers=AUTH, json=chat_body("whole"))

    assert not any("error" in e for e in events(response.text))
    assert saved(router, "whole")[-1] == {"role": "assistant", "content": "Whole answer", "origin": ORIGIN}
    assert router.RECENT_ERRORS == []


# DLQ-25: a chat is titled when its first message is saved -------------------------------------

def title(router, conversation_id):
    return json.loads(router.DATA_FILE.read_text())[conversation_id]["title"]


def test_a_first_message_is_titled_on_disk_before_the_node_is_asked(router_factory):
    router, client, _ = router_factory()
    seen_on_disk = []

    def node(request):
        seen_on_disk.append(title(router, "first"))
        return httpx.Response(200, content=line("Hi", done=True), headers={"content-type": "application/x-ndjson"})

    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        client.post("/chat/stream", headers=AUTH, json=chat_body("first", prompt="  Name three lights  "))

    assert seen_on_disk == ["Name three lights"]
    assert title(router, "first") == "Name three lights"


@pytest.mark.parametrize("node", [
    lambda: {"return_value": broken_reply(httpx.ReadError("reset by peer"), line("Half "))},
    lambda: {"side_effect": httpx.ConnectError("refused")},
    lambda: {"return_value": ollama_chat_ndjson({"error": "model runner stopped"})},
    lambda: {"return_value": ollama_chat_ndjson(
        {"message": {"role": "assistant", "content": "", "tool_calls": [TOOL_CALL]}, "done": False},
        {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop"},
    )},
    lambda: {"return_value": ends_early(line("Half "))},
], ids=["error after some text", "error before any text", "error from the model", "tool call only", "ended early"])
def test_a_first_message_keeps_its_title_however_the_reply_ends(router_factory, node):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(**node())
        response = client.post("/chat/stream", headers=AUTH, json=chat_body("ended", prompt="Name three lights"))

    assert response.status_code == 200
    assert saved(router, "ended")[0] == {"role": "user", "content": "Name three lights"}
    assert title(router, "ended") == "Name three lights"


@pytest.mark.asyncio
async def test_a_first_message_stopped_before_any_text_keeps_its_title(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=False) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=broken_reply(asyncio.CancelledError()))
        request = router.ChatRequest(**chat_body("early-stop", prompt="Name three lights"))
        response = await router.chat_stream(request, None, "default")
        body = response.body_iterator
        await body.__anext__()  # the waiting status
        await body.aclose()

    assert saved(router, "early-stop") == [{"role": "user", "content": "Name three lights"}]
    assert title(router, "early-stop") == "Name three lights"


def test_a_long_first_message_is_cut_to_thirty_characters(router_factory):
    router, client, _ = router_factory()
    prompt = "Which fixtures light a cyclorama evenly from the floor?"
    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=httpx.ConnectError("refused"))
        client.post("/chat/stream", headers=AUTH, json=chat_body("long", prompt=prompt))

    assert title(router, "long") == "Which fixtures light a cyclora..."


def test_the_next_message_titles_a_chat_that_was_left_untitled(router_factory):
    """A chat saved before this rule, or one whose first message was only an image, has no title yet."""
    router, client, _ = router_factory()
    router.CONVERSATIONS["older"] = {
        **router.new_conversation_record("default", None),
        "messages": [
            {"role": "user", "content": "[image]"},
            {"role": "assistant", "content": "A fresnel.", "incomplete": True, "error": router.STREAM_STOPPED},
            {"role": "user", "content": "What is its beam angle?"},
        ],
    }
    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=httpx.ConnectError("refused"))
        client.post("/chat/stream", headers=AUTH, json=chat_body("older", prompt="And its weight?"))

    assert title(router, "older") == "What is its beam angle?"


def test_a_chat_that_has_a_title_keeps_it(router_factory):
    router, client, _ = router_factory()
    router.CONVERSATIONS["named"] = {**router.new_conversation_record("default", None), "title": "Lighting plot"}
    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ollama_chat_ndjson(
            {"message": {"role": "assistant", "content": "Hi"}, "done": True, "done_reason": "stop"},
        ))
        client.post("/chat/stream", headers=AUTH, json=chat_body("named", prompt="Name three lights"))

    assert title(router, "named") == "Lighting plot"


# /chat saves the first message only once the node has answered; those endings title it too.

def test_chat_titles_a_first_message_whose_reply_was_cut_off_empty(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ollama_chat_json("", done_reason="length"))
        response = client.post("/chat", headers=AUTH, json=chat_body("cut", prompt="Name three lights"))

    assert response.status_code == 422
    assert saved(router, "cut") == [{"role": "user", "content": "Name three lights"}]
    assert title(router, "cut") == "Name three lights"
