"""DLQ-19: editing a past user turn forks a new conversation up to that turn; the original is untouched."""

import json

import httpx
import pytest
import respx

from conftest import TEST_NODE_URL, ollama_chat_ndjson
from test_api_contracts import AUTH, chat_body, mock_inventory

HISTORY = [
    {"role": "user", "content": "First question"},
    {"role": "assistant", "content": "First answer", "sources": {"files": ["a.md"]}},
    {"role": "user", "content": "Second question"},
    {"role": "assistant", "content": "Second answer"},
]


def _conversation(router, client, messages=HISTORY):
    cid = client.post("/conversations/from_template", headers=AUTH, json={"template_name": "general"}).json()["conversation_id"]
    convo = router.CONVERSATIONS[cid]
    convo.update(title="Lights", messages=[dict(m) for m in messages], summary="old summary", tool_activity={"r": 1})
    router.save_conversations(router.CONVERSATIONS)
    return cid


def test_fork_copies_the_turns_before_the_edited_one_and_returns_its_text(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client)
    before = json.loads(router.DATA_FILE.read_text())[cid]
    response = client.post(f"/conversations/{cid}/fork", headers=AUTH, json={"message_index": 2})
    assert response.status_code == 200, response.text
    body = response.json()
    fork = body["conversation_id"]
    assert fork != cid and body["draft"] == "Second question"
    assert body["messages"] == HISTORY[:2] and body["title"] == "Lights (edited)"
    saved = json.loads(router.DATA_FILE.read_text())
    assert saved[cid] == before
    assert saved[fork]["messages"] == HISTORY[:2]
    assert saved[fork]["forked_from"] == {"conversation_id": cid, "message_index": 2}
    assert saved[fork]["system_prompt"] == before["system_prompt"]
    for dropped in ("summary", "tool_activity", "last_summary_at"):
        assert dropped not in saved[fork]
    assert saved[fork]["user_id"] == before["user_id"]


def test_fork_from_the_first_turn_starts_empty(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client)
    body = client.post(f"/conversations/{cid}/fork", headers=AUTH, json={"message_index": 0}).json()
    assert body["messages"] == [] and body["draft"] == "First question"


def test_fork_refuses_anything_but_a_user_turn(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client)
    for index in (1, 3, 4, -1):
        response = client.post(f"/conversations/{cid}/fork", headers=AUTH, json={"message_index": index})
        assert response.status_code in (400, 422), index
    assert client.post("/conversations/missing/fork", headers=AUTH, json={"message_index": 0}).status_code == 404
    assert len(router.CONVERSATIONS) == 1


def test_fork_respects_ownership(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client)
    router.CONVERSATIONS[cid]["user_id"] = "someone-else"
    assert client.post(f"/conversations/{cid}/fork", headers=AUTH, json={"message_index": 0}).status_code == 403


# DLQ-55: Edit names a message by its place in the router's copy of the chat, never by its place on
# the screen. The page shows bubbles the router does not keep (an attached image, an error line with
# no reply text), so the two places differ until the chat is loaded again.

REPLY = (
    {"message": {"role": "assistant", "content": "Hi"}, "done": False},
    {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop"},
)
PNG = "data:image/png;base64,iVBORw0KGgo="
PLACE = "x-dave-message-index"


def _streamed(client, mock, cid, prompt, *lines, **overrides):
    """One question through the real stream route. With no lines the node fails before any text."""
    node = ollama_chat_ndjson(*lines) if lines else httpx.Response(500, text="boom")
    mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=node)
    response = client.post("/chat/stream", headers=AUTH, json=chat_body(cid, prompt=prompt, **overrides))
    assert response.status_code == 200, response.text
    return response


def test_the_stream_says_where_the_router_keeps_the_question(router_factory):
    router, client, _ = router_factory()
    with respx.mock() as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        first = _streamed(client, mock, "place", "First question", *REPLY)
        second = _streamed(client, mock, "place", "Second question", *REPLY)
    assert first.headers[PLACE] == "0" and second.headers[PLACE] == "2"
    assert router.CONVERSATIONS["place"]["messages"][2] == {"role": "user", "content": "Second question"}
    # A page on another allowed origin may read the header too.
    assert second.headers["access-control-expose-headers"] == "X-Dave-Message-Index"


def test_an_image_and_a_reply_that_failed_take_no_place_and_the_copy_ends_before_the_question(router_factory):
    router, client, _ = router_factory()
    with respx.mock() as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        _streamed(client, mock, "shift", "Look at this", *REPLY, images=[PNG])  # the page shows two bubbles for it
        failed = _streamed(client, mock, "shift", "Second question")  # the page shows an error line under it
        third = _streamed(client, mock, "shift", "Third question", *REPLY)
    assert '"error": "Node error 500' in failed.text
    assert failed.headers[PLACE] == "2" and third.headers[PLACE] == "3"
    copy = client.post("/conversations/shift/fork", headers=AUTH,
                       json={"message_index": 3, "content": "Third question"})
    assert copy.status_code == 200, copy.text
    assert copy.json()["draft"] == "Third question"
    assert [m["content"] for m in copy.json()["messages"]] == ["Look at this", "Hi", "Second question"]


def test_fork_refuses_a_place_that_does_not_hold_the_text_the_page_shows(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client)
    before = json.loads(router.DATA_FILE.read_text())
    for body in (
        {"message_index": 0, "content": "Second question"},  # another question sits there
        {"message_index": 1, "content": "First answer"},  # a reply sits there
        {"message_index": 4, "content": "Second question"},  # nothing sits there
        {"content": "First question"},  # no place given, and it is not the chat's last turn
    ):
        response = client.post(f"/conversations/{cid}/fork", headers=AUTH, json=body)
        assert response.status_code == 409, body
        assert response.json()["detail"] == router.EDIT_TARGET_MOVED
    assert json.loads(router.DATA_FILE.read_text()) == before and len(router.CONVERSATIONS) == 1
    held = client.post(f"/conversations/{cid}/fork", headers=AUTH, json={"message_index": 2, "content": "Second question"})
    assert held.status_code == 200 and held.json()["messages"] == HISTORY[:2]


def test_fork_finds_a_last_question_the_page_was_given_no_place_for(router_factory):
    """Stop can come before the router's answer does. The question is then named as Ask again names it."""
    router, client, _ = router_factory()
    image = {"role": "assistant", "type": "image_ref", "image_id": "img", "content": "[image]"}
    cid = _conversation(router, client, HISTORY + [{"role": "user", "content": "Third question"}, image])
    response = client.post(f"/conversations/{cid}/fork", headers=AUTH, json={"content": "Third question"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["draft"] == "Third question" and body["messages"] == HISTORY  # an image record is not a turn
    assert router.CONVERSATIONS[body["conversation_id"]]["forked_from"] == {"conversation_id": cid, "message_index": 4}
    # Neither a place nor a text names no message.
    assert client.post(f"/conversations/{cid}/fork", headers=AUTH, json={}).status_code == 422


# DLQ-59: the copy of a chat that has no title yet ---------------------------------------------------

def _untitled(router, client, title="New Conversation"):
    cid = _conversation(router, client)
    router.CONVERSATIONS[cid]["title"] = title
    router.save_conversations(router.CONVERSATIONS)
    return cid


@pytest.mark.parametrize("title", ["New Conversation", ""])
def test_the_copy_of_an_untitled_chat_is_named_from_the_turns_it_keeps(router_factory, title):
    """ "New Conversation (edited)" is no title: nothing replaces it, and every such copy reads alike."""
    router, client, _ = router_factory()
    cid = _untitled(router, client, title)
    body = client.post(f"/conversations/{cid}/fork", headers=AUTH, json={"message_index": 2}).json()
    assert body["title"] == "First question (edited)"
    assert json.loads(router.DATA_FILE.read_text())[body["conversation_id"]]["title"] == "First question (edited)"
    assert router.CONVERSATIONS[cid]["title"] == title  # the original is never changed


def test_a_copy_that_keeps_no_text_stays_untitled_until_the_edited_message_names_it(router_factory):
    router, client, _ = router_factory()
    cid = _untitled(router, client)
    body = client.post(f"/conversations/{cid}/fork", headers=AUTH, json={"message_index": 0}).json()
    fork = body["conversation_id"]
    assert (body["title"], body["messages"]) == ("New Conversation", [])
    with respx.mock() as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        _streamed(client, mock, fork, "Which lamp is brightest?", *REPLY)
    assert json.loads(router.DATA_FILE.read_text())[fork]["title"] == "Which lamp is brightest?"
