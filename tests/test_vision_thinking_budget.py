"""Image questions must not silently spend their entire answer budget on thinking."""
import json

import httpx
import pytest
import respx

from conftest import TEST_NODE_URL, ollama_chat_json, ollama_chat_ndjson
from test_api_contracts import AUTH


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
