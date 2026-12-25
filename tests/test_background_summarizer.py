"""DLQ-04, DLQ-91: the hourly pass writes only a summary that is missing, with the chat's own loaded model."""

import json

import httpx
import pytest
import respx

from conftest import TEST_NODE_URL, ollama_chat_ndjson

MODEL = "own-model:7b"


def long_conversation(count=24, **origin):
    origin = {"model": MODEL, "node_id": "node-test", **origin}
    return {"messages": [
        {"role": "user", "content": f"turn {i}"} if i % 2 == 0
        else {"role": "assistant", "content": f"turn {i}", "origin": origin}
        for i in range(count)
    ]}


@pytest.fixture
def router(router_factory):
    loaded, _, _ = router_factory()
    loaded.CONVERSATIONS.clear()
    return loaded


def node(mock, loaded=MODEL, during=lambda: None):
    mock.get(f"{TEST_NODE_URL}/api/ps").respond(json={"models": [{"name": loaded}] if loaded else []})

    def answer(_request):
        during()
        return ollama_chat_ndjson({"message": {"role": "assistant", "content": "summary"}, "done": True})

    return mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=answer)


@pytest.mark.asyncio
async def test_the_pass_writes_a_missing_summary_once(router):
    router.CONVERSATIONS["a"] = long_conversation()
    with respx.mock(assert_all_called=False) as mock:
        chat = node(mock)
        await router.summarize_stale_conversations()
        await router.summarize_stale_conversations()  # an unchanged chat costs nothing the next hour
    assert chat.call_count == 1
    assert json.loads(chat.calls.last.request.content)["model"] == MODEL
    memory = json.loads(router.DATA_FILE.read_text())["a"]["memory"]
    assert (memory["text"], memory["covers"]) == ("summary", 14)


@pytest.mark.asyncio
async def test_the_pass_tolerates_conversations_changing_meanwhile(router):
    router.CONVERSATIONS["a"] = long_conversation()
    router.CONVERSATIONS["b"] = long_conversation()

    def edit():
        router.CONVERSATIONS.pop("b", None)  # deleted by the user mid pass
        router.CONVERSATIONS["c"] = {"messages": []}  # a new chat mid pass

    with respx.mock(assert_all_called=False) as mock:
        node(mock, during=edit)
        await router.summarize_stale_conversations()
    assert "b" not in router.CONVERSATIONS, "a deleted conversation came back"
    assert router.CONVERSATIONS["a"]["memory"]["text"] == "summary"
    assert "memory" not in router.CONVERSATIONS["c"]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["short", "not loaded", "node down", "node gone", "no origin", "busy"])
async def test_the_pass_leaves_other_chats_to_their_next_message(router, case):
    chat = long_conversation(4 if case == "short" else 24, **({"node_id": "gone"} if case == "node gone" else {}))
    if case == "no origin":
        for message in chat["messages"]:
            message.pop("origin", None)
    router.CONVERSATIONS["a"] = chat
    if case == "busy":
        router.NODE_ACTIVITY.start(TEST_NODE_URL, None)
    with respx.mock(assert_all_called=False) as mock:
        asked = node(mock, loaded="another:1b" if case == "not loaded" else MODEL)
        if case == "node down":
            mock.get(f"{TEST_NODE_URL}/api/ps").mock(side_effect=httpx.ConnectError("down"))
        await router.summarize_stale_conversations()
    assert not asked.called and "memory" not in chat
    assert not router.DATA_FILE.exists()
