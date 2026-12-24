"""Image questions must not silently spend their entire answer budget on thinking.

DLQ-58: a reply that uses its whole output limit before any answer says what the model that
answered allows. The router's sentence gives a client advice that fits the model, and the error
event of a stream lists the thinking settings below the one the reply used.
"""
import json
import sqlite3
from pathlib import Path

import httpx
import pytest
import respx

from conftest import TEST_NODE_URL, ollama_chat_json, ollama_chat_ndjson
from test_api_contracts import AUTH
from test_reply_redo import ASKED, _conversation
from test_stream_persistence import events
from test_vision_capabilities import mock_detail_node


def node_routes(mock, capabilities):
    mock.get(f"{TEST_NODE_URL}/api/tags").respond(200, json={"models": [{"name": "image-model:latest"}]})
    mock.post(f"{TEST_NODE_URL}/api/show").respond(200, json={"capabilities": capabilities})
    mock.get(f"{TEST_NODE_URL}/api/ps").respond(200, json={"models": []})


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/stream"])
@pytest.mark.parametrize("images,capabilities,override,expected", [
    (["data:image/png;base64,aGVsbG8="], ["completion", "vision", "thinking"], None, False),
    (["data:image/png;base64,aGVsbG8="], ["completion", "vision", "thinking"], True, True),
    (["data:image/png;base64,aGVsbG8="], ["completion", "vision"], None, None),
    ([], ["completion", "vision", "thinking"], None, None),
    ([], ["completion", "vision", "thinking"], False, False),
])
def test_image_thinking_policy_reaches_native_ollama(router_factory, endpoint, images, capabilities, override, expected):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=False) as mock:
        node_routes(mock, capabilities)
        assert client.get("/nodes/node-test/models", headers=AUTH).status_code == 200
        reply = (ollama_chat_ndjson({"message": {"role": "assistant", "content": "Green square"}, "done": True})
                 if endpoint.endswith("stream") else ollama_chat_json("Green square"))
        chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=reply)
        body = {"conversation_id": "vision-policy", "node_id": "node-test", "model": "image-model:latest",
                "prompt": "Identify the shape", "images": images}
        if override is not None:
            body["think"] = override
        response = client.post(endpoint, headers=AUTH, json=body)
        assert response.status_code == 200
        payload = json.loads(chat.calls.last.request.content)
    if expected is None:
        assert "think" not in payload
    else:
        assert payload.get("think") is expected
    if images:
        assert payload["messages"][-1]["images"] == ["aGVsbG8="]


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/stream"])
def test_exhausted_thinking_does_not_save_an_empty_success(router_factory, endpoint):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=False) as mock:
        node_routes(mock, ["completion", "vision", "thinking"])
        assert client.get("/nodes/node-test/models", headers=AUTH).status_code == 200
        message = {"role": "assistant", "content": "", "thinking": "I need more time to think"}
        reply = (ollama_chat_ndjson({"message": message, "done": True, "done_reason": "length"})
                 if endpoint.endswith("stream") else ollama_chat_json("", message=message, done_reason="length"))
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=reply)
        response = client.post(endpoint, headers=AUTH, json={
            "conversation_id": "vision-budget", "node_id": "node-test", "model": "image-model:latest",
            "prompt": "Identify the image", "images": ["aGVsbG8="], "think": True, "max_tokens": 8,
        })
    if endpoint.endswith("stream"):
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert any("output limit" in event.get("error", "").lower() for event in events)
    else:
        assert response.status_code == 422
        assert "output limit" in response.json()["detail"].lower()
    assert not any(m.get("role") == "assistant" for m in router.CONVERSATIONS["vision-budget"]["messages"])


# DLQ-58: what the model that answered allows --------------------------------------------------

MODEL = "image-model:latest"
LIMIT = "Model reached its output limit before producing an answer."
DISABLE = f"{LIMIT} Disable thinking or increase max_tokens."
LOWER = f"{LIMIT} Lower thinking or increase max_tokens."
MORE = f"{LIMIT} Increase max_tokens."

THINKS = ["completion", "thinking"]
SWITCH = {"capabilities": THINKS, "thinking": {"values": [False, True], "default": True}}
ALWAYS_ON = {"capabilities": THINKS, "thinking": {"values": [True], "default": True}}
LEVELS = {"capabilities": THINKS, "thinking": {"values": ["low", "medium", "high"], "default": "medium"}}
LEVELS_DOWN = {"capabilities": THINKS, "thinking": {"values": ["high", "medium", "low"], "default": "high"}}
LEVELS_NO_DEFAULT = {"capabilities": THINKS, "thinking": {"values": ["low", "medium", "high"]}}
LEVELS_AND_MORE = {"capabilities": THINKS, "thinking": {"values": ["low", "medium", "high", "max"], "default": "max"}}
PLAIN_SWITCH = {"capabilities": THINKS}
NO_THINKING = {"capabilities": ["completion"]}
NOT_DESCRIBED = None


def describe(mock, show):
    """The node lists one model and describes it with `show`; with None the lookup fails."""
    mock.get(f"{TEST_NODE_URL}/api/tags").respond(200, json={"models": [{"name": MODEL}]})
    if show is None:
        mock.post(f"{TEST_NODE_URL}/api/show").respond(500, text="runner busy")
    else:
        mock.post(f"{TEST_NODE_URL}/api/show").respond(200, json=show)


@pytest.mark.parametrize("show,sent,thought,expected", [
    (SWITCH, None, True, [False]),  # the model's own default, on, was in use
    (SWITCH, True, True, [False]),
    (SWITCH, False, True, []),  # thinking was already off
    (SWITCH, None, False, []),  # no reasoning arrived, so the limit was not spent on thinking
    (ALWAYS_ON, None, True, []),  # the model lists no off value
    (LEVELS, "high", True, ["low", "medium"]),
    (LEVELS, "medium", True, ["low"]),
    (LEVELS, None, True, ["low"]),  # the listed default, medium, was in use
    (LEVELS, "low", True, []),  # already the lowest level
    (LEVELS, "high", False, []),
    (LEVELS_DOWN, None, True, ["low", "medium"]),  # in rising order, whatever order the node listed
    (LEVELS_NO_DEFAULT, None, True, []),  # the level in use is not known
    (LEVELS_AND_MORE, None, True, []),  # a name outside the known order is never called higher
    (LEVELS_AND_MORE, "high", True, ["low", "medium"]),  # and never lower
    (PLAIN_SWITCH, None, True, [False]),  # the capability with no listed values is the plain switch
    (PLAIN_SWITCH, False, True, []),
    (NO_THINKING, None, True, []),  # the model does not think
    (NOT_DESCRIBED, None, True, None),  # the router holds no list, so it cannot tell
    (NOT_DESCRIBED, None, False, []),
])
def test_the_thinking_settings_below_the_one_a_reply_used(router_factory, show, sent, thought, expected):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        describe(mock, show)
        assert client.get("/nodes/node-test/models", headers=AUTH).status_code == 200
    assert router.lower_thinking(router.NODE_CONFIGS[0], MODEL, sent, thought) == expected


@pytest.mark.parametrize("lower,sentence", [
    (None, DISABLE),  # as before: a switch passes for a model the router holds no list for
    ([False], DISABLE),
    (["low", "medium"], LOWER),  # the model lists no off value, so "disable" would be refused
    ([], MORE),
])
def test_the_output_limit_sentence_gives_advice_the_model_allows(router_factory, lower, sentence):
    router, _, _ = router_factory()
    assert router.output_limit_error(lower) == sentence


def out_of_room(endpoint, reasoning=True):
    """A node reply that reaches its limit with no answer, after reasoning or with none."""
    thinking = {"role": "assistant", "content": "", **({"thinking": "Still weighing it"} if reasoning else {})}
    if endpoint == "/chat":
        return ollama_chat_json("", message=thinking, done_reason="length")
    return ollama_chat_ndjson({"message": thinking, "done": False},
                              {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "length"})


def limit_failure(router, client, mock, endpoint, model, think, reasoning=True):
    """What a route answers for such a reply: the error text and, on a stream, every event it sent."""
    assert client.get("/nodes/node-test/models", headers=AUTH).status_code == 200
    mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=out_of_room(endpoint, reasoning))
    body = {"node_id": "node-test", "model": model, **({} if think is None else {"think": think})}
    if endpoint == "/chat/redo":
        body.update(conversation_id=_conversation(router, client, [ASKED]), mode="answer")
    else:
        body.update(conversation_id=f"limit-{len(router.CONVERSATIONS)}", prompt=ASKED["content"])
    response = client.post(endpoint, headers=AUTH, json=body)
    if endpoint == "/chat":
        assert response.status_code == 422, response.text
        return response.json()["detail"], None
    assert response.status_code == 200, response.text
    return next(event["error"] for event in events(response.text) if "error" in event), events(response.text)


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/stream", "/chat/redo"])
@pytest.mark.parametrize("show,think,reasoning,sentence,lower", [
    (SWITCH, None, True, DISABLE, [False]),
    (LEVELS, "high", True, LOWER, ["low", "medium"]),
    (LEVELS, "low", True, MORE, []),
    (SWITCH, None, False, MORE, []),
    (NOT_DESCRIBED, None, True, DISABLE, None),
])
def test_every_chat_route_says_what_the_model_that_answered_allows(router_factory, endpoint, show, think, reasoning, sentence, lower):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        describe(mock, show)
        text, sent = limit_failure(router, client, mock, endpoint, MODEL, think, reasoning)
    assert text == sentence
    if sent is not None:
        # One error event, then the unchanged terminal event.
        assert [event for event in sent if "error" in event] == [
            {"error": sentence, "reason": "output_limit", "lower_thinking": lower, "done": True}]
        assert sent[-1]["done"] is True and sent[-1]["token"] == ""
    # No empty reply is saved, as before.
    assert not any(m.get("role") == "assistant" for chat in router.CONVERSATIONS.values() for m in chat["messages"])


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/stream", "/chat/redo"])
def test_a_reply_that_used_its_whole_limit_is_one_scorecard_row_of_its_own_kind(router_factory, endpoint):
    """DLQ-79: one row, no `ok` row, and the scorecard names the kind."""
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        describe(mock, SWITCH)
        limit_failure(router, client, mock, endpoint, MODEL, None)
    with sqlite3.connect(router.PERFORMANCE_DB) as conn:
        rows = conn.execute("SELECT model_id, node_id, outcome, latency_ms FROM reply_outcomes").fetchall()
    assert [row[:3] for row in rows] == [(MODEL, "node-test", "output_limit")]
    assert rows[0][3] >= 0
    [row] = client.get("/monitoring/models", headers=AUTH).json()["models"]
    assert (row["replies"], row["failures"], row["output_limit"]) == (1, 1, 1)
    assert MODEL not in router.MODEL_HEALTH  # the node answered: this is no node failure


def test_an_image_question_whose_thinking_the_router_turned_off_is_offered_nothing_lower(router_factory):
    """The automatic off for image questions is the setting the reply used, so off is not below it."""
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        describe(mock, {"capabilities": ["completion", "vision", "thinking"], "thinking": {"values": [False, True], "default": True}})
        assert client.get("/nodes/node-test/models", headers=AUTH).status_code == 200
        # The node thinks all the same, which a node that ignores the setting would do.
        chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=out_of_room("/chat/stream"))
        response = client.post("/chat/stream", headers=AUTH, json={
            "conversation_id": "image-limit", "node_id": "node-test", "model": MODEL,
            "prompt": "Identify the shape", "images": ["data:image/png;base64,aGVsbG8="]})
        assert json.loads(chat.calls.last.request.content)["think"] is False
    [failed] = [event for event in events(response.text) if "error" in event]
    assert failed == {"error": MORE, "reason": "output_limit", "lower_thinking": [], "done": True}


def test_the_reason_goes_only_with_the_output_limit_sentence(router_factory):
    """An error that replaces the sentence after it was found, such as a failed close, is sent as it is."""
    router, _, _ = router_factory()
    found = {"error": MORE, "reason": "output_limit", "lower_thinking": [], "done": True}
    limit = {key: found[key] for key in ("error", "reason", "lower_thinking")}
    assert events(router.error_event(MORE, limit)) == [found]
    assert events(router.error_event("Node timed out", limit)) == [{"error": "Node timed out", "done": True}]
    assert events(router.error_event("Node timed out", None)) == [{"error": "Node timed out", "done": True}]


def test_other_stream_errors_carry_no_reason(router_factory):
    """The reason and the list belong to this one ending; every other error event is as it was."""
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        describe(mock, SWITCH)
        assert client.get("/nodes/node-test/models", headers=AUTH).status_code == 200
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=httpx.ConnectError("refused"))
        response = client.post("/chat/stream", headers=AUTH, json={
            "conversation_id": "refused", "node_id": "node-test", "model": MODEL, "prompt": "hello"})
    assert [event for event in events(response.text) if "error" in event] == [{"error": "Cannot connect to node", "done": True}]


# The page reads the same events: tests/test_thinking_control.mjs, tests/test_composer.mjs and
# tests/test_reply_redo.mjs take them from this file, and the models from the inventory fixture.
OUTPUT_LIMIT_FIXTURE = Path(__file__).parent / "fixtures" / "davellm" / "output_limit.json"
# The case, the model of tests/fixtures/davellm/model_inventory.json that answers, and the setting sent.
STORED_CASES = {
    "switch": ("qwen3.5:4b", None),
    "levels": ("gpt-oss:20b", "high"),
    "lowest": ("gpt-oss:20b", "low"),
    "plain_switch": ("thinker:8b", None),
    "no_thinking": ("llama3:latest", None),
    "not_described": ("flaky:latest", None),
}


def output_limit_exchange(router, client, endpoint, model, think):
    with respx.mock(assert_all_called=True) as mock:
        mock_detail_node(mock)
        return limit_failure(router, client, mock, endpoint, model, think)[1]


def test_the_stored_output_limit_events_are_what_the_stream_sends(router_factory):
    fixture = json.loads(OUTPUT_LIMIT_FIXTURE.read_text(encoding="utf-8"))
    assert set(fixture["cases"]) == set(STORED_CASES)
    for name, (model, think) in STORED_CASES.items():
        router, client, _ = router_factory()
        case = fixture["cases"][name]
        assert (case["model"], case["think"]) == (model, think), name
        assert output_limit_exchange(router, client, "/chat/stream", model, think) == case["events"], name


def test_a_redo_sends_the_same_error_event_as_a_first_send(router_factory):
    fixture = json.loads(OUTPUT_LIMIT_FIXTURE.read_text(encoding="utf-8"))
    for name, (model, think) in STORED_CASES.items():
        router, client, _ = router_factory()
        stored = [event for event in fixture["cases"][name]["events"] if "error" in event]
        sent = output_limit_exchange(router, client, "/chat/redo", model, think)
        assert [event for event in sent if "error" in event] == stored, name
