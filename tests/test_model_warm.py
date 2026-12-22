"""DLQ-22: Warm loads the chosen model ahead of the first message and reports residency.

A warm request is Ollama's documented load call (``/api/chat`` with no messages). It sends the
same ``num_ctx`` and ``keep_alive`` as plain chat, because a different Runner option would make
the first real message reload the model and waste the warm-up.
"""

import json

import httpx
import respx

from conftest import TEST_NODE_URL
from test_api_contracts import AUTH, MODEL_ID, mock_inventory


def _warm(client, mock, reply, model=MODEL_ID):
    mock_inventory(mock)
    route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=reply)
    return client.post("/nodes/node-test/models/warm", headers=AUTH, json={"model": model}), route


def test_warm_sends_a_load_call_with_the_chat_options(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{TEST_NODE_URL}/api/ps").mock(return_value=httpx.Response(200, json={"models": [{"name": MODEL_ID}]}))
        response, route = _warm(client, mock, httpx.Response(200, json={"model": MODEL_ID, "done": True, "done_reason": "load"}))
    assert response.status_code == 200, response.text
    assert response.json() == {"node_id": "node-test", "model": MODEL_ID, "warmed": True, "loaded": True}
    body = json.loads(route.calls.last.request.content)
    assert body["model"] == MODEL_ID and body["messages"] == [] and body["stream"] is False
    assert body["keep_alive"] == router.CHAT_KEEP_ALIVE
    assert body["options"] == {"num_ctx": router.chat_num_ctx(MODEL_ID)}


def test_warm_refuses_a_model_the_node_does_not_list(router_factory):
    _, client, _ = router_factory()
    with respx.mock(assert_all_called=False) as mock:
        response, route = _warm(client, mock, httpx.Response(200, json={}), model="not-there")
    assert response.status_code == 400
    assert not route.called


def test_warm_reports_a_node_failure_without_its_text(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=False) as mock:
        response, _ = _warm(client, mock, httpx.Response(500, text="secret internals"))
    assert response.status_code == 502
    assert response.json()["detail"] == "The node could not load that model"
    assert "secret" not in response.text


def test_loaded_lists_resident_models_and_is_null_when_unknown(router_factory):
    _, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        ps = mock.get(f"{TEST_NODE_URL}/api/ps")
        ps.mock(return_value=httpx.Response(200, json={"models": [{"name": "b:latest"}, {"name": "a:7b"}]}))
        assert client.get("/nodes/node-test/loaded", headers=AUTH).json() == {"node_id": "node-test", "loaded": ["a:7b", "b:latest"]}
        ps.mock(side_effect=httpx.ConnectError("down"))
        assert client.get("/nodes/node-test/loaded", headers=AUTH).json() == {"node_id": "node-test", "loaded": None}
    assert client.get("/nodes/nope/loaded", headers=AUTH).status_code == 404
    assert client.get("/nodes/node-test/loaded").status_code in (401, 403)
