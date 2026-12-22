"""DLQ-01: what a streamed reply showed is what the conversation keeps, however the stream ends."""

import asyncio
import json

import httpx
import pytest
import respx

from conftest import TEST_NODE_URL
from test_api_contracts import AUTH, MODEL_ID, chat_body, mock_inventory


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
