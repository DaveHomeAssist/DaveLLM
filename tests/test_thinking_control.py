"""DLQ-33: a thinking setting reaches Ollama unchanged, and only when the model lists it.

Ollama lists a model's thinking control under `thinking` in `/api/show`: on and off switches, or
named levels the model defines (gpt-oss lists low, medium and high). The inventory publishes that
list (DLQ-31) and the app's Thinking control offers exactly those values. The chat routes take the
chosen value as `think`, check it against the list the router holds, and pass it on as sent.

A model whose list the router does not hold keeps the earlier contract: a switch is passed on as
before, and a named level is refused, because no list names it.
"""
import json

import httpx
import pytest
import respx

from conftest import TEST_NODE, TEST_NODE_URL, ollama_chat_json, ollama_chat_ndjson
from test_api_contracts import AUTH

LEVELS, SWITCH, CAPABLE = "levels:latest", "switch:latest", "capable:latest"
PLAIN, UNDESCRIBED = "plain:latest", "undescribed:latest"
SHOW = {
    LEVELS: httpx.Response(200, json={"capabilities": ["completion", "vision", "thinking"],
                                      "thinking": {"values": ["low", "medium", "high"], "default": "medium"}}),
    SWITCH: httpx.Response(200, json={"capabilities": ["completion", "vision", "thinking"],
                                      "thinking": {"values": [True, False], "default": True}}),
    # An Ollama that reports the capability and lists no values.
    CAPABLE: httpx.Response(200, json={"capabilities": ["completion", "vision", "thinking"]}),
    PLAIN: httpx.Response(200, json={"capabilities": ["completion"]}),
    UNDESCRIBED: httpx.Response(500, text="runner busy"),
}
ENDPOINTS = ["/chat", "/chat/stream", "/chat/redo"]
IMAGE = ["data:image/png;base64,aGVsbG8="]
QUESTION = "Name three lights"


@pytest.fixture
def thinking_router(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{TEST_NODE_URL}/api/tags").mock(return_value=httpx.Response(
            200, json={"models": [{"name": name, "model": name} for name in SHOW]}))
        mock.post(f"{TEST_NODE_URL}/api/show").mock(
            side_effect=lambda request: SHOW[json.loads(request.content)["model"]])
        mock.get(f"{TEST_NODE_URL}/api/ps").respond(200, json={"models": []})
        listed = client.get("/nodes/node-test/models", headers=AUTH)
        assert listed.status_code == 200
        # The inventory is built through the real route, so the router holds what a node would send.
        assert {model["id"]: model["thinking"] for model in listed.json()["models"]} == {
            LEVELS: {"values": ["low", "medium", "high"], "default": "medium"},
            SWITCH: {"values": [True, False], "default": True},
            CAPABLE: None, PLAIN: None, UNDESCRIBED: None,
        }
        yield router, client, mock


def ask(router, client, mock, endpoint, model, **fields):
    """Send one question on `endpoint` and return the response, the node route and the chat id."""
    streamed = endpoint != "/chat"
    reply = (ollama_chat_ndjson({"message": {"role": "assistant", "content": "Par, Fresnel, Leko"}, "done": True})
             if streamed else ollama_chat_json("Par, Fresnel, Leko"))
    chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=reply)
    cid = client.post("/conversations/from_template", headers=AUTH,
                      json={"template_name": "general"}).json()["conversation_id"]
    body = {"conversation_id": cid, "node_id": "node-test", "model": model, **fields}
    if endpoint == "/chat/redo":
        # Ask again: the chat holds a question that has no reply yet.
        router.CONVERSATIONS[cid]["messages"] = [{"role": "user", "content": QUESTION}]
        router.save_conversations(router.CONVERSATIONS)
        body["mode"] = "answer"
    else:
        body["prompt"] = QUESTION
    return client.post(endpoint, headers=AUTH, json=body), chat, cid


def sent(chat):
    return json.loads(chat.calls.last.request.content)


def saved(router, cid):
    return json.loads(router.DATA_FILE.read_text()).get(cid, {}).get("messages", [])


@pytest.mark.parametrize("endpoint", ENDPOINTS)
@pytest.mark.parametrize("model, value", [
    (LEVELS, "low"), (LEVELS, "medium"), (LEVELS, "high"), (SWITCH, True), (SWITCH, False),
])
def test_each_listed_value_reaches_ollama_as_sent(thinking_router, endpoint, model, value):
    router, client, mock = thinking_router
    response, chat, _ = ask(router, client, mock, endpoint, model, think=value)
    assert response.status_code == 200, response.text
    assert chat.call_count == 1
    assert sent(chat)["think"] == value and type(sent(chat)["think"]) is type(value)


@pytest.mark.parametrize("endpoint", ENDPOINTS)
@pytest.mark.parametrize("model, value", [
    (LEVELS, "max"), (LEVELS, "Low"), (LEVELS, True), (LEVELS, False), (SWITCH, "high"), (SWITCH, "true"),
])
def test_a_setting_the_model_does_not_list_is_refused_before_any_node_call(thinking_router, endpoint, model, value):
    router, client, mock = thinking_router
    response, chat, cid = ask(router, client, mock, endpoint, model, think=value)
    assert response.status_code == 422
    assert response.json()["detail"] == router.THINKING_NOT_LISTED
    assert chat.call_count == 0
    # Refused before anything was saved: a first send leaves no question, a redo leaves the one it had.
    assert saved(router, cid) == ([{"role": "user", "content": QUESTION}] if endpoint == "/chat/redo" else [])


@pytest.mark.parametrize("endpoint", ENDPOINTS)
@pytest.mark.parametrize("model", [CAPABLE, PLAIN, UNDESCRIBED])
def test_a_named_level_is_refused_when_the_router_holds_no_list_for_the_model(thinking_router, endpoint, model):
    router, client, mock = thinking_router
    response, chat, _ = ask(router, client, mock, endpoint, model, think="high")
    assert response.status_code == 422
    assert response.json()["detail"] == router.THINKING_LEVELS_UNKNOWN
    assert chat.call_count == 0


def test_the_two_refusals_name_no_model_node_or_value(thinking_router):
    router, _, _ = thinking_router
    for message in (router.THINKING_NOT_LISTED, router.THINKING_LEVELS_UNKNOWN):
        assert not any(word in message for word in (LEVELS, "node-test", TEST_NODE_URL, "high", "max"))
    assert router.THINKING_NOT_LISTED != router.THINKING_LEVELS_UNKNOWN


@pytest.mark.parametrize("endpoint", ENDPOINTS)
@pytest.mark.parametrize("model", [CAPABLE, PLAIN, UNDESCRIBED])
@pytest.mark.parametrize("value", [True, False])
def test_a_switch_is_passed_on_as_before_when_the_router_holds_no_list(thinking_router, endpoint, model, value):
    router, client, mock = thinking_router
    response, chat, _ = ask(router, client, mock, endpoint, model, think=value)
    assert response.status_code == 200, response.text
    assert sent(chat)["think"] is value


@pytest.mark.parametrize("endpoint", ENDPOINTS)
@pytest.mark.parametrize("model", [LEVELS, SWITCH, CAPABLE, PLAIN, UNDESCRIBED])
def test_no_setting_sends_no_think_field_so_the_model_default_applies(thinking_router, endpoint, model):
    router, client, mock = thinking_router
    for fields in ({}, {"think": None}):
        response, chat, _ = ask(router, client, mock, endpoint, model, **fields)
        assert response.status_code == 200, response.text
        assert "think" not in sent(chat)


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/stream"])
@pytest.mark.parametrize("model, chosen, expected", [
    (SWITCH, None, False),    # the image default: thinking off, so the answer budget is not spent on it
    (CAPABLE, None, False),   # the same for a model whose list the router does not hold
    (LEVELS, None, None),     # off is not a value this model lists, so its own default applies
    (PLAIN, None, None),
    (SWITCH, True, True),     # the user's choice wins over the image default
    (LEVELS, "low", "low"),
])
def test_the_image_default_applies_only_without_a_choice_and_only_where_off_is_offered(
        thinking_router, endpoint, model, chosen, expected):
    router, client, mock = thinking_router
    fields = {"images": IMAGE, **({} if chosen is None else {"think": chosen})}
    response, chat, _ = ask(router, client, mock, endpoint, model, **fields)
    assert response.status_code == 200, response.text
    if expected is None:
        assert "think" not in sent(chat)
    else:
        assert sent(chat)["think"] == expected and type(sent(chat)["think"]) is type(expected)


@pytest.mark.parametrize("endpoint", ENDPOINTS)
@pytest.mark.parametrize("value", [1, 0, 2.5, "", " high", "x" * 33, ["high"], {"level": "high"}])
def test_a_value_that_is_neither_a_switch_nor_a_short_name_is_refused(thinking_router, endpoint, value):
    router, client, mock = thinking_router
    response, chat, _ = ask(router, client, mock, endpoint, LEVELS, think=value)
    assert response.status_code == 422
    assert chat.call_count == 0


def test_reasoning_text_still_never_reaches_the_app(thinking_router):
    router, client, mock = thinking_router
    secret = "First I will count the fixtures"
    mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ollama_chat_ndjson(
        {"message": {"role": "assistant", "content": "", "thinking": secret}, "done": False},
        {"message": {"role": "assistant", "content": "Par, Fresnel, Leko"}, "done": True},
    ))
    cid = client.post("/conversations/from_template", headers=AUTH,
                      json={"template_name": "general"}).json()["conversation_id"]
    streamed = client.post("/chat/stream", headers=AUTH, json={
        "conversation_id": cid, "node_id": "node-test", "model": LEVELS, "prompt": QUESTION, "think": "high",
    })
    assert streamed.status_code == 200
    assert secret not in streamed.text and '"status": "thinking"' in streamed.text
    assert secret not in json.dumps(saved(router, cid))
    mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ollama_chat_json(
        "Par, Fresnel, Leko", message={"role": "assistant", "content": "Par, Fresnel, Leko", "thinking": secret}))
    plain = client.post("/chat", headers=AUTH, json={
        "conversation_id": cid, "node_id": "node-test", "model": LEVELS, "prompt": QUESTION, "think": "high",
    })
    assert plain.status_code == 200
    assert secret not in plain.text


@pytest.mark.parametrize("endpoint", ENDPOINTS)
def test_the_first_message_after_a_router_restart_can_carry_a_level(router_factory, endpoint):
    """The app can still hold a choice from before the restart, so the inventory rebuild reads the list."""
    router, client, _ = router_factory()
    assert router.MODEL_INVENTORY == {} and router.SHOW_CAPABILITIES_CACHE == {}
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{TEST_NODE_URL}/api/tags").mock(return_value=httpx.Response(
            200, json={"models": [{"name": name, "model": name} for name in SHOW]}))
        mock.post(f"{TEST_NODE_URL}/api/show").mock(
            side_effect=lambda request: SHOW[json.loads(request.content)["model"]])
        mock.get(f"{TEST_NODE_URL}/api/ps").respond(200, json={"models": []})
        response, chat, _ = ask(router, client, mock, endpoint, LEVELS, think="high")
        assert response.status_code == 200, response.text
        assert sent(chat)["think"] == "high"
        # A value the model does not list is still refused, against the list just read.
        refused, chat, _ = ask(router, client, mock, endpoint, LEVELS, think="max")
        assert refused.status_code == 422 and refused.json()["detail"] == router.THINKING_NOT_LISTED
        assert chat.call_count == 1  # only the accepted message reached the node


# Auto node (DLQ-17) and a thinking setting ------------------------------------------------

OTHER_URL = "http://other.test:11434"
OTHER = {"id": "node-other", "name": "Other Ollama", "url": OTHER_URL}


@pytest.fixture
def two_thinking_nodes(router_factory):
    """Two nodes list one model. The selected node lists its levels; the other, an older Ollama, lists none.

    The other node holds the model in memory, so Auto node would choose it.
    """
    router, client, _ = router_factory(nodes=[TEST_NODE, OTHER])
    with respx.mock(assert_all_called=False) as mock:
        for url, show in ((TEST_NODE_URL, SHOW[LEVELS]), (OTHER_URL, SHOW[CAPABLE])):
            mock.get(f"{url}/api/tags").respond(200, json={"models": [{"name": LEVELS, "model": LEVELS}]})
            mock.post(f"{url}/api/show").mock(return_value=show)
        mock.get(f"{TEST_NODE_URL}/api/ps").respond(200, json={"models": []})
        mock.get(f"{OTHER_URL}/api/ps").respond(200, json={"models": [{"name": LEVELS, "model": LEVELS}]})
        listed = {node: client.get(f"/nodes/{node}/models", headers=AUTH).json()["models"][0]["thinking"]
                  for node in ("node-test", "node-other")}
        assert listed == {"node-test": {"values": ["low", "medium", "high"], "default": "medium"}, "node-other": None}
        yield router, client, mock


def ask_auto(client, mock, endpoint, **fields):
    streamed = endpoint != "/chat"
    reply = (ollama_chat_ndjson({"message": {"role": "assistant", "content": "Par, Fresnel, Leko"}, "done": True})
             if streamed else ollama_chat_json("Par, Fresnel, Leko"))
    selected = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=reply)
    other = mock.post(f"{OTHER_URL}/api/chat").mock(return_value=reply)
    cid = client.post("/conversations/from_template", headers=AUTH,
                      json={"template_name": "general"}).json()["conversation_id"]
    response = client.post(endpoint, headers=AUTH, json={
        "conversation_id": cid, "node_id": "node-test", "model": LEVELS, "prompt": QUESTION,
        "node_policy": "auto", **fields,
    })
    return response, selected, other


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/stream"])
def test_auto_node_never_moves_a_message_to_a_node_that_does_not_offer_its_thinking_setting(
        two_thinking_nodes, endpoint):
    _, client, mock = two_thinking_nodes
    response, selected, other = ask_auto(client, mock, endpoint, think="high")
    assert response.status_code == 200, response.text
    assert (selected.call_count, other.call_count) == (1, 0)
    assert sent(selected)["think"] == "high"


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/stream"])
def test_auto_node_still_moves_a_message_that_carries_no_thinking_setting(two_thinking_nodes, endpoint):
    _, client, mock = two_thinking_nodes
    response, selected, other = ask_auto(client, mock, endpoint)
    assert response.status_code == 200, response.text
    assert (selected.call_count, other.call_count) == (0, 1)
    assert "think" not in sent(other)
