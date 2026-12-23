"""DLQ-07: Regenerate replaces the last reply and Continue finishes an incomplete one.

Both keep the earlier reply until the new one completes, so any failure or Stop leaves it as it was.

DLQ-24: Ask again (mode ``answer``) replies to a question that was left without a reply. It never
saves a second copy of the question, and it ends the way a first send does.

DLQ-25: a redo that saves a reply also titles a chat that was left as "New Conversation".

DLQ-34: a redo whose node stream closes without its final line did not finish. Regenerate and
Continue keep the earlier reply, and Ask again keeps the text shown, marked incomplete.
"""

import asyncio
import json
import sqlite3

import httpx
import pytest
import respx

from conftest import TEST_NODE_URL
from test_api_contracts import AUTH, MODEL_ID, mock_inventory
from test_stream_persistence import broken_reply, events, line


def thought(text):
    """A node line that carries only the model's reasoning."""
    return (json.dumps({"message": {"role": "assistant", "content": "", "thinking": text}, "done": False}) + "\n").encode()


def ndjson(*lines):
    return httpx.Response(200, headers={"content-type": "application/x-ndjson"}, content=b"".join(lines))


def _conversation(router, client, messages):
    cid = client.post("/conversations/from_template", headers=AUTH, json={"template_name": "general"}).json()["conversation_id"]
    router.CONVERSATIONS[cid]["messages"] = [dict(m) for m in messages]
    router.save_conversations(router.CONVERSATIONS)
    return cid


def _redo(client, mock, cid, mode, reply):
    mock_inventory(mock)
    client.get("/nodes/node-test/models", headers=AUTH)
    route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=reply)
    response = client.post("/chat/redo", headers=AUTH, json={
        "conversation_id": cid, "mode": mode, "node_id": "node-test", "model": MODEL_ID,
    })
    return response, route


def saved(router, cid):
    return json.loads(router.DATA_FILE.read_text())[cid]["messages"]


ASKED = {"role": "user", "content": "Name three lights"}


def test_regenerate_replaces_the_last_reply_and_sends_history_without_it(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client, [ASKED, {"role": "assistant", "content": "Old answer"}])
    with respx.mock(assert_all_called=True) as mock:
        response, route = _redo(client, mock, cid, "regenerate", ndjson(line("New "), line("answer"), line("", done=True)))
    assert response.status_code == 200, response.text
    sent = events(response.text)
    assert "".join(e.get("token", "") for e in sent) == "New answer"
    assert sent[-1]["done"] is True and sent[-1]["message_count"] == 2
    payload = json.loads(route.calls.last.request.content)["messages"]
    assert payload[-1] == ASKED
    assert all(m.get("content") != "Old answer" for m in payload)
    assert saved(router, cid) == [ASKED, {"role": "assistant", "content": "New answer", "origin": {"model": "inventory-model:latest", "node_id": "node-test"}}]


def test_continue_sends_the_partial_as_prefix_and_joins_the_reply(router_factory):
    router, client, _ = router_factory()
    partial = {"role": "assistant", "content": "Fresnel, ", "incomplete": True, "error": "Node timed out"}
    cid = _conversation(router, client, [ASKED, partial])
    with respx.mock(assert_all_called=True) as mock:
        response, route = _redo(client, mock, cid, "continue", ndjson(line("PAR, ellipsoidal."), line("", done=True)))
    assert response.status_code == 200, response.text
    payload = json.loads(route.calls.last.request.content)["messages"]
    assert payload[-1] == {"role": "assistant", "content": "Fresnel, "}
    assert saved(router, cid) == [ASKED, {"role": "assistant", "content": "Fresnel, PAR, ellipsoidal.", "origin": {"model": "inventory-model:latest", "node_id": "node-test"}}]


def test_a_failed_redo_keeps_the_earlier_reply(router_factory):
    router, client, _ = router_factory()
    before = [ASKED, {"role": "assistant", "content": "Old answer"}]
    cid = _conversation(router, client, before)
    with respx.mock(assert_all_called=True) as mock:
        response, _ = _redo(client, mock, cid, "regenerate", broken_reply(httpx.ReadTimeout("idle"), line("Half")))
    sent = events(response.text)
    assert any(e.get("error") == "Node timed out" for e in sent)
    assert sent[-1]["done"] is True
    assert saved(router, cid) == before


def test_redo_refuses_when_there_is_nothing_to_redo(router_factory):
    router, client, _ = router_factory()
    only_question = _conversation(router, client, [ASKED])
    complete = _conversation(router, client, [ASKED, {"role": "assistant", "content": "Done"}])
    with respx.mock() as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        body = {"node_id": "node-test", "model": MODEL_ID}
        nothing = client.post("/chat/redo", headers=AUTH, json={**body, "conversation_id": only_question, "mode": "regenerate"})
        not_partial = client.post("/chat/redo", headers=AUTH, json={**body, "conversation_id": complete, "mode": "continue"})
        unknown = client.post("/chat/redo", headers=AUTH, json={**body, "conversation_id": complete, "mode": "rewrite"})
        assert client.post("/chat/redo", json={**body, "conversation_id": complete, "mode": "regenerate"}).status_code == 401
    assert nothing.status_code == 409 and nothing.json()["detail"] == "There is no reply to redo"
    assert not_partial.status_code == 409 and not_partial.json()["detail"] == "Only an incomplete reply can be continued"
    assert unknown.status_code == 422
    router.CONVERSATIONS[complete]["user_id"] = "someone-else"
    with respx.mock(assert_all_called=False):
        assert client.post("/chat/redo", headers=AUTH, json={**body, "conversation_id": complete, "mode": "regenerate"}).status_code == 403


def test_reply_origin_is_saved_but_never_sent_to_a_model(router_factory):
    router, client, _ = router_factory()
    previous = {"role": "assistant", "content": "Old answer", "origin": {"model": "other:7b", "node_id": "elsewhere"},
                "sources": {"files": ["notes.md"]}}
    history = router.prepare_history_for_prompt([ASKED, previous])
    assert history[-1] == {"role": "assistant", "content": "Old answer"}
    assert previous["origin"] == {"model": "other:7b", "node_id": "elsewhere"}  # the saved copy is untouched
    cid = _conversation(router, client, [ASKED, previous, {"role": "user", "content": "And one more"},
                                         {"role": "assistant", "content": "Spot"}])
    with respx.mock(assert_all_called=True) as mock:
        response, route = _redo(client, mock, cid, "regenerate", ndjson(line("Flood"), line("", done=True)))
    assert response.status_code == 200, response.text
    payload = json.loads(route.calls.last.request.content)["messages"]
    assert all("origin" not in m and "sources" not in m for m in payload)


def test_a_redo_counts_in_the_model_scorecard(router_factory):
    """Found live on 2026-12-21: a regenerated reply was missing from the scorecard."""
    router, client, _ = router_factory()
    cid = _conversation(router, client, [ASKED, {"role": "assistant", "content": "Old answer"}])
    with respx.mock(assert_all_called=True) as mock:
        _redo(client, mock, cid, "regenerate", ndjson(line("New"), line("", done=True)))
    [row] = client.get("/monitoring/models", headers=AUTH).json()["models"]
    assert row["replies"] == 1 and row["failures"] == 0
    with respx.mock(assert_all_called=True) as mock:
        _redo(client, mock, cid, "regenerate", httpx.Response(503, text="busy"))
    [row] = client.get("/monitoring/models", headers=AUTH).json()["models"]
    assert row["replies"] == 2 and row["failures"] == 1
    assert saved(router, cid)[-1]["content"] == "New"


# ---------------------------------------------------------------------------
# DLQ-24: Ask again
# ---------------------------------------------------------------------------
EARLIER = [{"role": "user", "content": "Hello"}, {"role": "assistant", "content": "Hi"}]
ORIGIN = {"model": "inventory-model:latest", "node_id": "node-test"}
NO_QUESTION = "There is no unanswered message to ask again"


def test_ask_again_answers_the_saved_question_without_a_second_copy_of_it(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client, [*EARLIER, ASKED])
    with respx.mock(assert_all_called=True) as mock:
        response, route = _redo(client, mock, cid, "answer", ndjson(line("PAR, "), line("Fresnel"), line("", done=True)))
    assert response.status_code == 200, response.text
    sent = events(response.text)
    assert "".join(e.get("token", "") for e in sent) == "PAR, Fresnel"
    assert not any("error" in e for e in sent)
    assert sent[-1] == {"token": "", "done": True, "message_count": 4}
    payload = json.loads(route.calls.last.request.content)["messages"]
    assert payload[-3:] == [*EARLIER, ASKED]  # the question is sent once, as the last message
    assert saved(router, cid) == [*EARLIER, ASKED, {"role": "assistant", "content": "PAR, Fresnel", "origin": ORIGIN}]
    # The question and its reply are both searchable, as after a first send.
    with sqlite3.connect(router.VECTOR_DB) as connection:
        rows = connection.execute(
            "SELECT message_index, role FROM embeddings WHERE conversation_id = ? ORDER BY message_index", (cid,),
        ).fetchall()
    assert rows == [(2, "user"), (3, "assistant")]


def test_ask_again_needs_a_question_that_has_no_reply(router_factory):
    router, client, _ = router_factory()
    answered = _conversation(router, client, [ASKED, {"role": "assistant", "content": "Done"}])
    empty = _conversation(router, client, [])
    with respx.mock(assert_all_called=False) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        node = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ndjson(line("x", done=True)))
        body = {"node_id": "node-test", "model": MODEL_ID, "mode": "answer"}
        refused = [client.post("/chat/redo", headers=AUTH, json={**body, "conversation_id": c}) for c in (answered, empty)]
    assert [(r.status_code, r.json()["detail"]) for r in refused] == [(409, NO_QUESTION), (409, NO_QUESTION)]
    assert node.call_count == 0
    assert saved(router, answered) == [ASKED, {"role": "assistant", "content": "Done"}]


def test_ask_again_keeps_a_partial_reply_marked_incomplete_when_the_node_fails(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client, [ASKED])
    with respx.mock(assert_all_called=True) as mock:
        response, _ = _redo(client, mock, cid, "answer", broken_reply(httpx.ReadTimeout("idle"), line("Half an")))
    sent = events(response.text)
    assert [e for e in sent if "error" in e] == [{"error": "Node timed out", "done": True}]
    assert sent[-1] == {"token": "", "done": True, "message_count": 2}
    assert saved(router, cid) == [ASKED, {"role": "assistant", "content": "Half an", "incomplete": True,
                                          "error": "Node timed out", "origin": ORIGIN}]


@pytest.mark.parametrize("reply, message", [
    (ndjson(line("", done=True)), "The model returned no text; no reply was saved"),
    (ndjson(line("  \n", done=True)), "The model returned no text; no reply was saved"),
    (httpx.Response(503, text="busy"), "Node error 503"),
])
def test_ask_again_never_saves_an_empty_reply(router_factory, reply, message):
    router, client, _ = router_factory()
    cid = _conversation(router, client, [ASKED])
    with respx.mock(assert_all_called=True) as mock:
        response, _ = _redo(client, mock, cid, "answer", reply)
    sent = events(response.text)
    assert [e for e in sent if "error" in e] == [{"error": message, "done": True}]
    assert sent[-1] == {"token": "", "done": True, "message_count": 1}
    assert saved(router, cid) == [ASKED]  # the question still has no reply, so it can be asked again


def test_ask_again_adds_nothing_when_the_question_was_answered_meanwhile(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client, [ASKED])
    elsewhere = {"role": "assistant", "content": "Answered in another window"}

    def node(request):
        router.CONVERSATIONS[cid]["messages"].append(dict(elsewhere))
        return ndjson(line("Late answer"), line("", done=True))

    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        response = client.post("/chat/redo", headers=AUTH, json={
            "conversation_id": cid, "mode": "answer", "node_id": "node-test", "model": MODEL_ID,
        })
    sent = events(response.text)
    assert [e for e in sent if "error" in e] == [
        {"error": "The conversation changed during the reply; nothing was saved", "done": True},
    ]
    assert router.CONVERSATIONS[cid]["messages"] == [ASKED, elsewhere]


def test_ask_again_leaves_no_reply_behind_when_the_save_fails(router_factory, monkeypatch):
    router, client, _ = router_factory()
    cid = _conversation(router, client, [ASKED])

    def fail(_data):
        raise router.PersistenceError("disk full")

    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ndjson(line("An answer"), line("", done=True)))
        monkeypatch.setattr(router, "save_conversations", fail)
        response = client.post("/chat/redo", headers=AUTH, json={
            "conversation_id": cid, "mode": "answer", "node_id": "node-test", "model": MODEL_ID,
        })
    sent = events(response.text)
    assert [e for e in sent if "error" in e] == [{"error": "Changes could not be saved to disk", "done": True}]
    assert sent[-1] == {"token": "", "done": True, "message_count": 1}
    assert router.CONVERSATIONS[cid]["messages"] == [ASKED]  # memory matches the disk, which kept only the question


async def _stop_ask_again(router, cid, after_tokens):
    """Start Ask again, read `after_tokens` tokens, then leave the way a client that pressed Stop does."""
    request = router.ChatRedoRequest(conversation_id=cid, mode="answer", node_id="node-test", model=MODEL_ID)
    response = await router.chat_redo(request, None, "default")
    body = response.body_iterator
    seen = 0
    async for chunk in body:
        seen += 1 if json.loads(chunk[6:]).get("token") else 0
        if seen == after_tokens:
            break
    await body.aclose()


@pytest.mark.asyncio
async def test_stopping_ask_again_keeps_the_text_shown_marked_stopped(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client, [ASKED])
    with respx.mock(assert_all_called=True) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(
            return_value=broken_reply(asyncio.CancelledError(), line("Stopped "), line("here")),
        )
        await _stop_ask_again(router, cid, after_tokens=2)
    assert saved(router, cid) == [ASKED, {"role": "assistant", "content": "Stopped here", "incomplete": True,
                                          "error": router.STREAM_STOPPED, "origin": ORIGIN}]
    assert router.NODE_ACTIVITY.in_flight(TEST_NODE_URL) == 0


@pytest.mark.asyncio
async def test_stopping_ask_again_before_any_text_saves_no_reply(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client, [ASKED])
    with respx.mock(assert_all_called=False) as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=broken_reply(asyncio.CancelledError()))
        await _stop_ask_again(router, cid, after_tokens=0)
    assert saved(router, cid) == [ASKED]
    assert router.NODE_ACTIVITY.in_flight(TEST_NODE_URL) == 0


# DLQ-25: a redo titles a chat that was left untitled -----------------------------------------

def title(router, cid):
    return json.loads(router.DATA_FILE.read_text())[cid]["title"]


@pytest.mark.parametrize("mode, history", [
    ("continue", [ASKED, {"role": "assistant", "content": "Fresnel, ", "incomplete": True, "error": "Stopped before the reply finished"}]),
    ("regenerate", [ASKED, {"role": "assistant", "content": "Old answer"}]),
    ("answer", [ASKED]),
])
def test_a_redo_titles_a_chat_that_was_left_untitled(router_factory, mode, history):
    router, client, _ = router_factory()
    cid = _conversation(router, client, history)
    assert title(router, cid) == router.DEFAULT_CONVO_TITLE
    with respx.mock(assert_all_called=True) as mock:
        response, _ = _redo(client, mock, cid, mode, ndjson(line("PAR, ellipsoidal."), line("", done=True)))
    assert response.status_code == 200, response.text
    assert title(router, cid) == "Name three lights"


def test_ask_again_that_fails_part_way_titles_the_chat_it_saved_to(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client, [ASKED])
    with respx.mock(assert_all_called=True) as mock:
        _redo(client, mock, cid, "answer", broken_reply(httpx.ReadError("reset by peer"), line("Half ")))
    assert saved(router, cid)[-1]["incomplete"] is True
    assert title(router, cid) == "Name three lights"


def test_a_redo_leaves_a_renamed_chat_its_title(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client, [ASKED, {"role": "assistant", "content": "Old answer"}])
    client.post(f"/conversations/{cid}/rename", headers=AUTH, json={"title": "Lighting plot"})
    with respx.mock(assert_all_called=True) as mock:
        _redo(client, mock, cid, "regenerate", ndjson(line("New answer"), line("", done=True)))
    assert title(router, cid) == "Lighting plot"


# ---------------------------------------------------------------------------
# DLQ-34: the node closes the stream without its final line
# ---------------------------------------------------------------------------
ENDED_EARLY = "Node ended the reply before it finished"


@pytest.mark.parametrize("mode, last", [
    ("regenerate", {"role": "assistant", "content": "Old answer"}),
    ("continue", {"role": "assistant", "content": "Fresnel, ", "incomplete": True, "error": "Node timed out"}),
])
def test_a_redo_the_node_ends_early_keeps_the_earlier_reply(router_factory, mode, last):
    router, client, _ = router_factory()
    before = [ASKED, last]
    cid = _conversation(router, client, before)
    with respx.mock(assert_all_called=True) as mock:
        response, _ = _redo(client, mock, cid, mode, ndjson(line("Half"), line(" a reply")))
    sent = events(response.text)
    assert "".join(e.get("token", "") for e in sent) == "Half a reply"
    assert [e for e in sent if "error" in e] == [{"error": ENDED_EARLY, "done": True}]
    assert not any("stats" in e or "sources" in e for e in sent)
    assert sent[-1] == {"token": "", "done": True, "message_count": 2}
    assert saved(router, cid) == before
    # It counts as a failed reply of its own kind, like any other node failure.
    assert router.MODEL_HEALTH[MODEL_ID] == {"failures": 1, "last_error": "ended_early"}
    with sqlite3.connect(router.PERFORMANCE_DB) as conn:
        assert conn.execute("SELECT outcome FROM reply_outcomes").fetchall() == [("ended_early",)]


def test_ask_again_keeps_a_reply_the_node_ends_early_marked_incomplete(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client, [ASKED])
    with respx.mock(assert_all_called=True) as mock:
        response, _ = _redo(client, mock, cid, "answer", ndjson(line("Half an")))
    sent = events(response.text)
    assert [e for e in sent if "error" in e] == [{"error": ENDED_EARLY, "done": True}]
    assert sent[-1] == {"token": "", "done": True, "message_count": 2}
    assert saved(router, cid) == [ASKED, {"role": "assistant", "content": "Half an", "incomplete": True,
                                          "error": ENDED_EARLY, "origin": ORIGIN}]


def test_ask_again_saves_nothing_when_the_node_ends_before_any_text(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client, [ASKED])
    with respx.mock(assert_all_called=True) as mock:
        response, _ = _redo(client, mock, cid, "answer", ndjson())
    sent = events(response.text)
    assert [e for e in sent if "error" in e] == [{"error": ENDED_EARLY, "done": True}]
    assert sent[-1] == {"token": "", "done": True, "message_count": 1}
    assert saved(router, cid) == [ASKED]  # the question still has no reply, so it can be asked again


# SHOT-2: where Continue joins the new text to the partial reply ------------------------------------

def _continued(router, client, partial, *lines):
    """Continue ``partial`` with these node lines: the text the page shows, and the text that is saved."""
    cid = _conversation(router, client, [ASKED, {"role": "assistant", "content": partial, "incomplete": True, "error": "x"}])
    with respx.mock(assert_all_called=True) as mock:
        response, route = _redo(client, mock, cid, "continue", ndjson(*lines, line("", done=True)))
    assert response.status_code == 200, response.text
    assert json.loads(route.calls.last.request.content)["messages"][-1]["content"] == partial
    shown = partial + "".join(e.get("token", "") for e in events(response.text))
    assert saved(router, cid)[-1]["content"] == shown, "the live bubble and the saved reply differ"
    return shown


@pytest.mark.parametrize("partial, lines, joined", [
    # Seen on 2026-12-20: "then" and "and a finished ending" became "thenand a finished ending".
    ("A first half then", [line("and a finished ending")], "A first half then and a finished ending"),
    ("A first half then", [line("an"), line("d a"), line(" finished ending")], "A first half then and a finished ending"),
    ("A first half then", [line("and")], "A first half then and"),
    # A word the reply has already used counts as a whole word too.
    ("Patch the dimmer, then test the dimmer", [line("and the desk")], "Patch the dimmer, then test the dimmer and the desk"),
    # A space, a line break or punctuation at the join: nothing is added or taken away.
    ("A first half then", [line(" and more")], "A first half then and more"),
    ("A first half then ", [line("and more")], "A first half then and more"),
    ("A first half then\n", [line("and more")], "A first half then\nand more"),
    ("A first half then", [line(", and more")], "A first half then, and more"),
    ("A first half.", [line("And more")], "A first half.And more"),
    ("Channel 1", [line("0 is the key")], "Channel 10 is the key"),
])
def test_continue_joins_whole_words_with_one_space(router_factory, partial, lines, joined):
    router, client, _ = router_factory()
    assert _continued(router, client, partial, *lines) == joined


@pytest.mark.parametrize("partial, lines, joined", [
    # The text cannot prove that the word was whole, and a node that sends its text as the model wrote
    # it leaves the space out only inside a word, so the two parts stay together.
    ("The rig will contin", [line("ue to work")], "The rig will continue to work"),
    ("Aim it at the", [line("atre wall")], "Aim it at theatre wall"),
    # Both halves are words, and so is the whole.
    ("Walk in", [line("to the house")], "Walk into the house"),
    ("Focus the backlight, then the back", [line("light again")], "Focus the backlight, then the backlight again"),
    # Code is never touched.
    ("```\nfor the", [line("and = 1")], "```\nfor theand = 1"),
    # Scripts written without spaces.
    ("\u4f60\u597d", [line("\u4e16\u754c")], "\u4f60\u597d\u4e16\u754c"),
])
def test_continue_does_not_split_a_word_the_reply_was_cut_inside(router_factory, partial, lines, joined):
    router, client, _ = router_factory()
    assert _continued(router, client, partial, *lines) == joined


def test_continue_adds_the_space_the_node_drops_after_the_model_reasoned(router_factory):
    # Ollama trims the text that follows a model's reasoning, so there the missing space says nothing.
    router, client, _ = router_factory()
    assert _continued(router, client, "The lamps ran", thought("hm"), line("quickly out")) == "The lamps ran quickly out"
    assert _continued(router, client, "The rig, continued: contin", thought("hm"), line("ued")) == "The rig, continued: continued"


# L12: Thinking while a redo reasons ---------------------------------------------------------------

@pytest.mark.parametrize("mode, history", [
    ("regenerate", [ASKED, {"role": "assistant", "content": "Old answer"}]),
    ("continue", [ASKED, {"role": "assistant", "content": "Fresnel, ", "incomplete": True, "error": "x"}]),
    ("answer", [ASKED]),
])
def test_a_redo_says_once_that_the_model_is_thinking(router_factory, mode, history):
    router, client, _ = router_factory()
    cid = _conversation(router, client, history)
    with respx.mock(assert_all_called=True) as mock:
        response, _ = _redo(client, mock, cid, mode, ndjson(
            thought("let me"), thought(" see"), line("PAR"), thought("more"), line(" can"), line("", done=True)))
    sent = events(response.text)
    kinds = [e.get("status") or ("token" if e.get("token") else "end" if e["done"] else "stats") for e in sent]
    assert kinds == ["waiting", "thinking", "token", "token", "stats", "end"]
    assert sent[1] == {"status": "thinking", "done": False}
    assert "let me" not in response.text  # the reasoning itself never leaves the router


def test_a_redo_without_reasoning_sends_no_thinking_status(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client, [ASKED])
    with respx.mock(assert_all_called=True) as mock:
        response, _ = _redo(client, mock, cid, "answer", ndjson(line("PAR can"), line("", done=True)))
    assert [e["status"] for e in events(response.text) if "status" in e] == ["waiting"]
