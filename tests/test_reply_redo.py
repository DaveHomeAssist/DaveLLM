"""DLQ-07: Regenerate replaces the last reply and Continue finishes an incomplete one.

Both keep the earlier reply until the new one completes, so any failure or Stop leaves it as it was.
"""

import json

import httpx
import respx

from conftest import TEST_NODE_URL
from test_api_contracts import AUTH, MODEL_ID, mock_inventory
from test_stream_persistence import broken_reply, events, line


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
