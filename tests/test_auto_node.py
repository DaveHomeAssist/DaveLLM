"""DLQ-17: Auto node is opt-in, picks among nodes that list the model, and the legacy routes are gone."""

import asyncio
import json

import httpx
import respx

from conftest import TEST_NODE, TEST_NODE_URL
from test_api_contracts import AUTH, MODEL_ID, chat_body
from test_stream_persistence import line

OTHER_URL = "http://other.test:11434"
OTHER = {"id": "node-other", "name": "Other Ollama", "url": OTHER_URL}


def ndjson(*lines):
    return httpx.Response(200, headers={"content-type": "application/x-ndjson"}, content=b"".join(lines))


def two_nodes(router_factory, *, other_lists_model=True):
    router, client, _ = router_factory(nodes=[TEST_NODE, OTHER])
    router.MODEL_INVENTORY["node-test"] = {MODEL_ID}
    router.MODEL_INVENTORY["node-other"] = {MODEL_ID} if other_lists_model else {"something-else"}
    return router, client


def ps(*models):
    return httpx.Response(200, json={"models": [{"name": name, "model": name} for name in models]})


def pick(router, prompt_tokens=0):
    selected = router.get_node_by_id("node-test")
    return asyncio.run(router.pick_auto_node(selected, MODEL_ID, prompt_tokens)).id


def test_auto_prefers_the_node_with_the_model_in_memory(router_factory):
    router, _ = two_nodes(router_factory)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{TEST_NODE_URL}/api/ps").mock(return_value=ps())
        mock.get(f"{OTHER_URL}/api/ps").mock(return_value=ps(MODEL_ID))
        assert pick(router) == "node-other"


def test_then_fewer_replies_in_flight_then_the_profile_limit_then_the_selection(router_factory):
    router, _ = two_nodes(router_factory)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{TEST_NODE_URL}/api/ps").mock(return_value=ps(MODEL_ID))
        mock.get(f"{OTHER_URL}/api/ps").mock(return_value=ps(MODEL_ID))
        assert pick(router) == "node-test"  # a tie keeps the selected node
        router.NODE_ACTIVITY.start(TEST_NODE_URL)
        assert pick(router) == "node-other"
        router.NODE_ACTIVITY.finish(TEST_NODE_URL)
        router.NODE_PROFILES["node-test"] = router.NodeProfile(prompt_token_limit=100)
        assert pick(router, prompt_tokens=5000) == "node-other"
        assert pick(router, prompt_tokens=50) == "node-test"


def test_nodes_that_do_not_list_the_model_or_cannot_answer_never_win(router_factory):
    router, _ = two_nodes(router_factory, other_lists_model=False)
    assert pick(router) == "node-test"
    router.MODEL_INVENTORY["node-other"] = {MODEL_ID}
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{TEST_NODE_URL}/api/ps").mock(return_value=ps(MODEL_ID))
        mock.get(f"{OTHER_URL}/api/ps").mock(side_effect=httpx.ConnectError("down"))
        assert pick(router) == "node-test"


def test_manual_is_the_default_and_auto_reports_the_node_it_used(router_factory):
    router, client = two_nodes(router_factory)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{TEST_NODE_URL}/api/ps").mock(return_value=ps())
        mock.get(f"{OTHER_URL}/api/ps").mock(return_value=ps(MODEL_ID))
        selected = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ndjson(line("Hi"), line("", done=True)))
        other = mock.post(f"{OTHER_URL}/api/chat").mock(return_value=ndjson(line("Yo"), line("", done=True)))

        manual = client.post("/chat/stream", headers=AUTH, json=chat_body("manual"))
        assert manual.status_code == 200 and selected.call_count == 1 and other.call_count == 0
        assert '"node_id"' not in manual.text

        auto = client.post("/chat/stream", headers=AUTH, json=chat_body("auto", node_policy="auto"))
        assert auto.status_code == 200 and other.call_count == 1
        waiting = json.loads(auto.text.split("\n\n")[0][len("data: "):])
        assert waiting["status"] == "waiting" and waiting["node_id"] == "node-other"
        assert router.CONVERSATIONS["auto"]["messages"][-1]["origin"] == {"model": MODEL_ID, "node_id": "node-other"}

    assert client.post("/chat/stream", headers=AUTH, json=chat_body("bad", node_policy="random")).status_code == 422


def test_legacy_route_decision_endpoints_are_gone(router_factory):
    _, client, _ = router_factory()
    for path in ("/route/decision", "/route/decision/cascade"):
        assert client.post(path, headers=AUTH, json={"prompt": "hi"}).status_code in (404, 405)
