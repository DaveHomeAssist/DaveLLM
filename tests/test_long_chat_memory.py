"""DLQ-91: a long chat keeps the router serving, is summarized whole and by its own model, and says where that starts."""

import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest
import respx

from conftest import TEST_API_KEY, ollama_chat_ndjson
from davellm_memory import HELD_TOKENS, HELD_TURNS, next_batch, plan_history, summary_request, turns_digest

AUTH = {"X-API-Key": TEST_API_KEY}
# The first node, with the model that sorts first, is the one a summary must not go to by itself.
OTHER = {"id": "other", "name": "Other", "url": "http://other.test:11434"}
OWN = {"id": "own", "name": "Own", "url": "http://own.test:11434"}
OWN_MODEL = "own-model:7b"
LONG_CHAT = json.loads((Path(__file__).parent / "fixtures" / "davellm" / "long_chat.json").read_text())


def turns(count, words="turn"):
    return [{"role": "user" if i % 2 == 0 else "assistant", "content": f"{words} {i}"} for i in range(count)]


def chat(count, **extra):
    return {"title": "Long", "user_id": "default", "messages": turns(count), **extra}


def tokens(text):
    return max(1, len(text) // 4)


def asks_for_summary(payload):
    return payload["messages"][0]["content"].startswith("You summarize prior chat turns")


class Nodes:
    """Both nodes, with every chat payload they were sent and what a summary request answers."""

    def __init__(self, mock, summary="The desk is an Ion."):
        self.sent, self.summary = [], summary
        for node, models in ((OTHER, ["alpha:1b"]), (OWN, ["another:1b", OWN_MODEL])):
            mock.get(f"{node['url']}/api/tags").respond(json={"models": [{"name": name} for name in models]})
            mock.post(f"{node['url']}/api/show").respond(json={"capabilities": ["completion", "tools"]})
            mock.get(f"{node['url']}/api/ps").respond(json={"models": [{"name": OWN_MODEL}]})
            mock.post(f"{node['url']}/api/chat").mock(side_effect=lambda request, name=node["id"]: self.answer(name, request))

    async def answer(self, node, request):
        payload = json.loads(request.content)
        self.sent.append((node, payload))
        content = "A reply."
        if asks_for_summary(payload):
            content = self.summary
            if callable(content):
                content = await content()
            if isinstance(content, httpx.Response):
                return content
        if not payload["stream"]:
            return httpx.Response(200, json={"message": {"role": "assistant", "content": content}, "done": True})
        return ollama_chat_ndjson(
            {"message": {"role": "assistant", "content": content}, "done": False},
            {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop"},
        )

    def summaries(self):
        return [(node, payload) for node, payload in self.sent if asks_for_summary(payload)]

    def last_prompt(self):
        return next(payload["messages"] for _, payload in reversed(self.sent) if not asks_for_summary(payload))


@pytest.fixture
def setup(router_factory):
    with respx.mock(assert_all_called=False) as mock:
        router, client, _ = router_factory(nodes=[OTHER, OWN])
        nodes = Nodes(mock)
        for node in (OTHER, OWN):
            assert client.get(f"/nodes/{node['id']}/models", headers=AUTH).status_code == 200
        router.CONVERSATIONS.clear()
        yield router, client, nodes


def body(prompt="What now?", **extra):
    return {"conversation_id": "long", "prompt": prompt, "node_id": "own", "model": OWN_MODEL, **extra}


def send(client, route, prompt="What now?"):
    if route == "/chat/redo":
        payload = {"conversation_id": "long", "mode": "regenerate", "node_id": "own", "model": OWN_MODEL}
    else:
        payload = body(prompt)
    answer = client.post(route, headers=AUTH, json=payload)
    assert answer.status_code == 200, answer.text
    return answer


def events(text):
    return [json.loads(block[6:]) for block in text.split("\n\n") if block.startswith("data: ")]


# The summary ------------------------------------------------------------------------------------

@pytest.mark.parametrize("route", ["/chat", "/chat/stream", "/chat/redo"])
def test_the_chats_own_model_summarizes_every_older_message(setup, route):
    router, client, nodes = setup
    router.CONVERSATIONS["long"] = chat(40)
    send(client, route)
    [(node, request)] = nodes.summaries()
    assert (node, request["model"]) == ("own", OWN_MODEL)
    older = 40 - 11 if route == "/chat/redo" else 41 - 10
    asked = request["messages"][1]["content"]
    assert [f"turn {i}\n" in asked + "\n" for i in range(40)] == [i < older for i in range(40)]
    prompt = nodes.last_prompt()
    assert prompt[1] == {"role": "system", "content":
                         f"Summary of the first {older} messages of this conversation:\nThe desk is an Ion."}
    assert len(prompt) == 12 and prompt[2]["content"] == f"turn {older}"
    kept = json.loads(router.DATA_FILE.read_text())["long"]["memory"]
    assert (kept["text"], kept["covers"], kept["model"], kept["node_id"]) == ("The desk is an Ion.", older, OWN_MODEL, "own")


def test_a_tool_run_is_summarized_by_its_model_with_the_messages_the_app_did_not_send(router_factory, tmp_path, monkeypatch):
    with respx.mock(assert_all_called=False) as mock:
        router, client, _ = router_factory(nodes=[OTHER, OWN], tools=True, tool_roots=[str(tmp_path)])
        nodes = Nodes(mock)
        client.get("/nodes/own/models", headers=AUTH)
        router.CONVERSATIONS["long"] = chat(40)
        started = client.post("/tools/agent/runs", headers=AUTH, json={
            "messages": [*turns(40)[-24:], {"role": "user", "content": "List the files"}],
            "node_id": "own", "model": OWN_MODEL, "conversation_id": "long", "selected_tools": ["file.read"],
        })
        assert started.status_code == 200, started.text
        [(node, request)] = nodes.summaries()
    assert (node, request["model"]) == ("own", OWN_MODEL)
    assert "turn 0\n" in request["messages"][1]["content"] and "turn 30" in request["messages"][1]["content"]
    assert router.CONVERSATIONS["long"]["memory"]["covers"] == 31


# DLQ-112: older routers saved a reply without a word, which a model reads back and repeats.

@pytest.mark.parametrize("count", [6, 40], ids=["short chat", "long chat"])
@pytest.mark.parametrize("route", ["/chat", "/chat/stream", "/chat/redo"])
def test_a_saved_reply_without_text_reaches_no_model(setup, route, count):
    """The chat is read as if that reply were not in it, word for word and in a summary."""
    router, client, nodes = setup

    def sent_for(messages):
        nodes.sent.clear()
        router.CONVERSATIONS["long"] = {**chat(0), "messages": list(messages)}
        send(client, route)
        return [payload["messages"] for _, payload in nodes.sent]

    kept = turns(count)
    kept[1]["content"], kept[-1]["content"] = "", "  \n"
    seen = sent_for(kept)
    assert all(message["content"].strip() for messages in seen for message in messages)
    # Regenerate acts on the last reply, which it never sends.
    assert seen == sent_for([kept[0], *kept[2:-1], *(kept[-1:] if route == "/chat/redo" else [])])


def test_a_tool_run_finds_its_chat_when_the_page_sends_a_reply_without_text(router_factory, tmp_path):
    with respx.mock(assert_all_called=False) as mock:
        router, client, _ = router_factory(nodes=[OTHER, OWN], tools=True, tool_roots=[str(tmp_path)])
        nodes = Nodes(mock)
        client.get("/nodes/own/models", headers=AUTH)
        kept = turns(40)
        kept[37]["content"] = ""
        router.CONVERSATIONS["long"] = {**chat(0), "messages": kept}
        started = client.post("/tools/agent/runs", headers=AUTH, json={
            "messages": [*kept[-24:], {"role": "user", "content": "List the files"}],
            "node_id": "own", "model": OWN_MODEL, "conversation_id": "long", "selected_tools": ["file.read"],
        })
        assert started.status_code == 200, started.text
        [(_, request)] = nodes.summaries()
    assert "turn 0\n" in request["messages"][1]["content"]  # the page did not send it
    assert router.CONVERSATIONS["long"]["memory"]["covers"] == 30  # 39 with text, the question, and 10 word for word


def test_a_tool_call_without_text_stays_with_its_result(setup):
    """A client may send a run the transcript of an earlier one. The call is no empty reply."""
    router, _, _ = setup
    call = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "file.read", "arguments": {}}}]}
    sent = [{"role": "user", "content": "read it"}, call, {"role": "tool", "content": "text"}, {"role": "user", "content": "and now?"}]
    assert router.prepare_history_for_prompt(sent) == sent


def test_a_client_that_sends_other_messages_with_a_run_keeps_them(setup):
    router, _, _ = setup
    own = [{"role": "user", "content": "something else"}, {"role": "user", "content": "question"}]
    assert router.whole_chat_behind(own, chat(40)) == own
    assert router.whole_chat_behind(own, None) == own


def test_a_summary_is_used_again_and_extended_not_written_for_each_message(setup):
    router, client, nodes = setup
    router.CONVERSATIONS["long"] = chat(20)
    for index in range(4):
        send(client, "/chat/stream", f"question {index}")
    assert len(nodes.summaries()) == 1
    prompt = nodes.last_prompt()  # nothing falls between the summary and the messages sent word for word
    assert "first 11 messages" in prompt[1]["content"] and prompt[2]["content"] == "turn 11"
    assert len(prompt) == 2 + 10 + HELD_TURNS
    nodes.summary = "Later summary."
    send(client, "/chat/stream", "question 4")
    [_, (_, second)] = nodes.summaries()
    asked = second["messages"][1]["content"]
    assert "Summary so far:\nThe desk is an Ion." in asked
    assert "turn 10" not in asked and "turn 11" in asked and "turn 18" in asked
    assert "first 19 messages of this conversation:\nLater summary." in nodes.last_prompt()[1]["content"]


def test_long_messages_do_not_wait_outside_the_summary():
    kept = turns(30)
    saved = {"text": "s", "covers": 18, "digest": turns_digest(kept[:18])}
    assert not plan_history(kept, saved, tokens).due
    kept[19] = {"role": "assistant", "content": "x" * (HELD_TOKENS * 4 + 4)}
    assert plan_history(kept, saved, tokens).due


@pytest.mark.parametrize("changed", [
    {"covers": 18, "digest": "0" * 64}, {"covers": 25}, {"covers": 0}, {"covers": "18"}, {"text": " "}, {"text": None},
])
def test_a_summary_that_does_not_fit_the_chat_is_never_used(changed):
    kept = turns(30)
    saved = {"text": "s", "covers": 18, "digest": turns_digest(kept[:18]), **changed}
    plan = plan_history(kept, saved, tokens)
    assert (plan.start, plan.covers, plan.summary, plan.due) == (20, 0, "", True)


@pytest.mark.parametrize("size", [6144, 12288])
@pytest.mark.parametrize("words", ["word " * 200, "ok"])
def test_the_requests_hold_every_message_and_stay_in_their_size(size, words):
    many, seen = turns(3000, words=words), 0
    previous = ""
    while seen < len(many):
        batch = next_batch(previous, many[seen:], size)
        request = summary_request(previous, batch, size)
        assert sum(len(message["content"]) for message in request) <= size
        # each one's end is there, so none was left out
        assert all(f" {i}" in request[1]["content"] for i in range(seen, seen + len(batch)))
        seen, previous = seen + len(batch), "s" * 3000
    short = [*turns(3), {"role": "user", "content": "a" * 50000}]
    text = summary_request("", short, 9000)[1]["content"]
    assert "turn 0" in text and "turn 2" in text and text.count("a") > 8300


# While it is written ------------------------------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["/chat/stream", "/chat/redo"])
async def test_the_router_answers_others_while_a_summary_is_written(setup, route):
    router, _, nodes = setup
    router.CONVERSATIONS["long"] = chat(40)
    writing, finish = asyncio.Event(), asyncio.Event()

    async def slow():
        writing.set()
        await finish.wait()
        return "Slow summary."

    nodes.summary = slow
    payload = body() if route == "/chat/stream" else {
        "conversation_id": "long", "mode": "regenerate", "node_id": "own", "model": OWN_MODEL}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(router.app), base_url="http://router.test") as client:
        reply = asyncio.create_task(client.post(route, headers=AUTH, json=payload))
        await asyncio.wait_for(writing.wait(), 10)
        assert (await asyncio.wait_for(client.get("/health"), 5)).status_code == 200
        assert not reply.done()
        finish.set()
        streamed = events((await asyncio.wait_for(reply, 10)).text)
    assert [event.get("status") for event in streamed[:2]] == ["summarizing", "waiting"]
    assert "others_in_flight" not in streamed[1]  # the reply never waits behind its own summary
    assert "Slow summary." in nodes.last_prompt()[1]["content"]


def test_a_short_chat_streams_as_before(setup):
    router, client, nodes = setup
    router.CONVERSATIONS["long"] = chat(8)
    streamed = events(send(client, "/chat/stream").text)
    assert streamed[0]["status"] == "waiting" and not nodes.summaries()
    assert "memory" not in router.CONVERSATIONS["long"]


@pytest.mark.parametrize("change", ["clear", "delete"])
def test_a_chat_that_goes_away_meanwhile_keeps_no_summary(setup, change):
    router, client, nodes = setup
    router.CONVERSATIONS["long"] = chat(40)
    client.headers.update(AUTH)

    async def gone():
        if change == "clear":
            router.clear_conversation("long", "default")
        else:
            router.CONVERSATIONS.pop("long")
        return "Of messages that are gone."

    nodes.summary = gone
    client.post("/chat/stream", json=body())
    assert "Of messages that are gone." not in router.DATA_FILE.read_text()
    assert not (router.CONVERSATIONS.get("long") or {}).get("memory")


@pytest.mark.parametrize("answer", [httpx.Response(503, text="private node text"), "", "   "])
def test_a_failed_summary_is_told_and_tried_again(setup, answer):
    router, client, nodes = setup
    router.CONVERSATIONS["long"] = chat(40)
    nodes.summary = answer
    assert '"token": "A reply."' in send(client, "/chat/stream").text
    assert nodes.last_prompt()[1]["content"] == (
        "[31 earlier messages are not included here, because no summary of them could be written.]")
    assert client.get("/conversations/long", headers=AUTH).json()["memory"]["failed"] is True
    assert router.RECENT_ERRORS[-1]["event"] == "history_summary"
    assert "private" not in json.dumps(router.RECENT_ERRORS)
    nodes.summary = "Now it works."
    send(client, "/chat/stream")
    assert "Now it works." in nodes.last_prompt()[1]["content"]
    assert client.get("/conversations/long", headers=AUTH).json()["memory"]["failed"] is False


def test_many_older_messages_are_summarized_in_steps_and_a_failed_step_keeps_the_earlier_ones(setup):
    router, client, nodes = setup
    router.CONVERSATIONS["long"] = {**chat(0), "messages": turns(100, words="word " * 200)}
    asked = []

    async def third_fails():
        asked.append(1)
        return httpx.Response(503) if len(asked) == 3 else f"Step {len(asked)}."

    nodes.summary = third_fails
    send(client, "/chat/stream")
    covered = router.CONVERSATIONS["long"]["memory"]["covers"]
    assert len(asked) == 3 and 0 < covered < 91
    content = nodes.last_prompt()[1]["content"]
    assert content.startswith(f"Summary of the first {covered} messages of this conversation:\nStep 2.")
    assert f"[{91 - covered} earlier messages are not included here" in content
    assert client.get("/conversations/long", headers=AUTH).json()["memory"]["failed"] is True
    send(client, "/chat/stream")  # goes on from there
    assert "Step 2." in nodes.summaries()[3][1]["messages"][1]["content"]
    assert router.CONVERSATIONS["long"]["memory"]["covers"] == 93
    assert "not included" not in nodes.last_prompt()[1]["content"]
    assert client.get("/conversations/long", headers=AUTH).json()["memory"]["failed"] is False


def test_a_summary_cut_off_by_its_output_limit_is_not_used(setup):
    router, client, nodes = setup
    router.CONVERSATIONS["long"] = chat(40)
    nodes.summary = ollama_chat_ndjson(
        {"message": {"role": "assistant", "content": "It began with"}, "done": True, "done_reason": "length"})
    send(client, "/chat/stream")
    assert "memory" not in router.CONVERSATIONS["long"] and router.CONVERSATIONS["long"]["memory_failed"] is True
    assert "It began with" not in json.dumps(nodes.last_prompt())


def test_a_summary_that_takes_too_long_gives_way_to_the_reply(setup):
    router, client, nodes = setup
    router.SUMMARY_TIMEOUT = 0.05
    router.CONVERSATIONS["long"] = chat(40)
    nodes.summary = lambda: asyncio.sleep(30, "late")
    begun = time.monotonic()
    assert '"token": "A reply."' in send(client, "/chat/stream").text
    assert time.monotonic() - begun < 10
    assert router.CONVERSATIONS["long"]["memory_failed"] is True


def test_a_thinking_model_spends_the_summary_on_text(setup):
    router, _, _ = setup
    node = router.NODE_CONFIGS[1]
    cache = router.SHOW_CAPABILITIES_CACHE
    kept = list(cache[(node.url, OWN_MODEL)])

    def lists(values, default):
        cache[(node.url, OWN_MODEL)] = (kept[0], ["completion", "thinking"], {"thinking": {"values": values, "default": default}})
        return router.summary_thinking(node, OWN_MODEL)

    assert lists([True, False], True) is False
    assert lists(["low", "medium", "high"], "medium") == "low"
    cache[(node.url, OWN_MODEL)] = tuple(kept)
    assert router.summary_thinking(node, OWN_MODEL) is None


# Clear, preview and size check ------------------------------------------------------------------

def test_clear_forgets_the_summary_on_disk_too(setup):
    router, client, _ = setup
    router.CONVERSATIONS["long"] = chat(40, summary="left by an older router", last_summary_at="t")
    send(client, "/chat/stream")
    assert "The desk is an Ion." in router.DATA_FILE.read_text()
    assert client.post("/conversations/long/clear", headers=AUTH).status_code == 200
    left = router.DATA_FILE.read_text()
    assert "The desk is an Ion." not in left and "older router" not in left


def test_the_context_preview_and_the_size_check_ask_no_model(setup):
    router, client, nodes = setup
    project = client.post("/projects", headers=AUTH, json={"name": "Rig"}).json()["project_id"]
    router.CONVERSATIONS["long"] = chat(40, project_id=project)
    preview = {"conversation_id": "long", "query": "What now?", "model": OWN_MODEL}

    def previewed():
        answer = client.post(f"/projects/{project}/context-preview", headers=AUTH, json=preview)
        assert answer.status_code == 200, answer.text
        return [message["content"] for message in answer.json()["messages"]]

    assert "[A summary of 31 earlier messages is written here when the message is sent.]" in previewed()
    assert client.post("/chat/size-check", headers=AUTH, json=body()).status_code == 200
    assert nodes.sent == [] and "memory" not in router.CONVERSATIONS["long"]
    send(client, "/chat/stream")
    assert "Summary of the first 31 messages of this conversation:\nThe desk is an Ion." in previewed()


# Where the page draws the line --------------------------------------------------------------------

def test_the_chat_says_where_word_for_word_memory_starts(setup):
    router, client, _ = setup
    def memory():
        return client.get("/conversations/long", headers=AUTH).json()["memory"]
    router.CONVERSATIONS["long"] = chat(9)
    assert memory() is None  # the next question is the tenth message
    router.CONVERSATIONS["long"] = {**chat(0), "messages": LONG_CHAT["messages"]}
    assert memory() == LONG_CHAT["memory"]


def test_the_line_is_where_the_next_send_starts_and_counts_places_of_the_saved_chat(setup):
    router, client, nodes = setup
    kept = turns(30)
    kept.insert(4, {"role": "assistant", "type": router.IMAGE_REF_TYPE, "content": "", "image_id": "x"})
    kept[21]["content"] = ""  # DLQ-112: no model reads it, so it is no turn to count
    router.CONVERSATIONS["long"] = {**chat(0), "messages": [{"role": "system", "content": "Legacy."}, *kept]}
    for index in range(6):
        place = client.get("/conversations/long", headers=AUTH).json()["memory"]["from_index"]
        first = router.CONVERSATIONS["long"]["messages"][place]["content"]
        send(client, "/chat/stream", f"question {index}")
        assert nodes.last_prompt()[2]["content"] == first
