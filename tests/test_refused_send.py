"""DLQ-123: a send the router refuses leaves the chat as it was.

The question used to be added before the budget and the size of the prompt were checked. A refused
question stayed in the router's memory, a second try left it there twice, and the next save wrote both.
"""

import copy
import json

import pytest
import respx

from conftest import ollama_chat_json, ollama_chat_ndjson
from test_api_contracts import AUTH, chat_body, mock_inventory

EARLIER = [{"role": "user", "content": "first"}, {"role": "assistant", "content": "answer"}]


def refuse_for_budget(router, monkeypatch):
    monkeypatch.setattr(router, "get_user_budget", lambda user_id: -1.0)
    return 402


def refuse_for_size(router, monkeypatch):
    def too_large(*args, **kwargs):
        raise router.ProjectContextError("The prompt does not fit")

    monkeypatch.setattr(router, "build_project_messages_for_node", too_large)
    return router.context_http_error(router.ProjectContextError("The prompt does not fit")).status_code


@pytest.mark.parametrize("refuse", [refuse_for_budget, refuse_for_size])
@pytest.mark.parametrize("route", ["/chat", "/chat/stream"])
def test_a_refused_send_leaves_no_question(router_factory, monkeypatch, route, refuse):
    router, client, _ = router_factory()
    chat = router.new_conversation_record("default", None)
    chat["messages"] = copy.deepcopy(EARLIER)
    router.CONVERSATIONS["chat-1"] = chat
    with respx.mock as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        with monkeypatch.context() as patch:
            status = refuse(router, patch)
            for _ in range(2):
                assert client.post(route, json=chat_body("chat-1"), headers=AUTH).status_code == status
                assert router.CONVERSATIONS["chat-1"]["messages"] == EARLIER

        # The same question then goes through, and the model reads it once.
        reply = mock.post(url__regex=r".*/api/chat$").mock(return_value=ollama_chat_json("done"))
        if route == "/chat/stream":
            done = {"message": {"role": "assistant", "content": "done"}, "done": True, "done_reason": "stop"}
            reply.mock(return_value=ollama_chat_ndjson(done))
        assert client.post(route, json=chat_body("chat-1"), headers=AUTH).status_code == 200
        sent = json.loads(reply.calls.last.request.content)["messages"]
        assert [m["content"] for m in sent if m["role"] == "user"] == ["first", "hello"]
        assert [m["content"] for m in router.CONVERSATIONS["chat-1"]["messages"]] == [
            "first", "answer", "hello", "done"]


@pytest.mark.parametrize("refuse", [refuse_for_budget, refuse_for_size])
@pytest.mark.parametrize("route", ["/chat", "/chat/stream"])
def test_a_refused_first_send_leaves_no_chat(router_factory, monkeypatch, route, refuse):
    """DLQ-148: the chat was made before the checks, so a refused first message left an empty one behind."""
    router, client, _ = router_factory()
    with respx.mock as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        with monkeypatch.context() as patch:
            status = refuse(router, patch)
            for _ in range(2):
                assert client.post(route, json=chat_body("new-chat"), headers=AUTH).status_code == status
        assert "new-chat" not in router.CONVERSATIONS
        assert "new-chat" not in client.get("/conversations", headers=AUTH).text
        assert client.get("/conversations/new-chat", headers=AUTH).status_code == 404
        router.save_conversations(router.CONVERSATIONS)  # what the next save of any chat would write
        assert "new-chat" not in router.DATA_FILE.read_text()

        # The same message then starts the chat, once, with its title and its owner.
        reply = mock.post(url__regex=r".*/api/chat$").mock(return_value=ollama_chat_json("done"))
        if route == "/chat/stream":
            reply.mock(return_value=ollama_chat_ndjson({"message": {"role": "assistant", "content": "done"}, "done": True, "done_reason": "stop"}))
        assert client.post(route, json=chat_body("new-chat"), headers=AUTH).status_code == 200
    chat = router.CONVERSATIONS["new-chat"]
    assert [m["content"] for m in chat["messages"]] == ["hello", "done"] and chat["title"] == "hello" and chat["user_id"] == "default"


@pytest.mark.parametrize("route", ["/chat", "/chat/stream"])
def test_a_first_send_joins_a_chat_that_appeared_while_it_was_checked(router_factory, monkeypatch, route):
    router, client, _ = router_factory()
    other = router.new_conversation_record("default", None)
    other["messages"] = copy.deepcopy(EARLIER)
    budget = router.get_user_budget

    def meanwhile(user_id):
        router.CONVERSATIONS["new-chat"] = other
        return budget(user_id)

    monkeypatch.setattr(router, "get_user_budget", meanwhile)
    with respx.mock as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        done = {"message": {"role": "assistant", "content": "done"}, "done": True, "done_reason": "stop"}
        mock.post(url__regex=r".*/api/chat$").mock(return_value=ollama_chat_json("done") if route == "/chat" else ollama_chat_ndjson(done))
        assert client.post(route, json=chat_body("new-chat"), headers=AUTH).status_code == 200
    assert router.CONVERSATIONS["new-chat"] is other
    assert [m["content"] for m in other["messages"]] == ["first", "answer", "hello", "done"]
