"""DLQ-11: each project reply names the context it used (names only), and the names never reach the model."""

import json

import httpx
import respx

from conftest import TEST_NODE_URL, ollama_chat_json
from test_project_context import AUTH, MODEL_ID, create_project, load_inventory
from test_stream_persistence import events, line


def _project_with_context(client):
    project_id = create_project(client)["project_id"]
    brain = client.put(f"/projects/{project_id}/brain", headers=AUTH, json={
        "pinned_text": "Use the launch checklist.", "active_text": "", "recent_text": "",
        "expected_revision": 1,
    })
    assert brain.status_code == 200, brain.text
    uploaded = client.post(f"/projects/{project_id}/files", headers=AUTH,
                           files={"file": ("launch.md", b"Launch checklist: test, review, deploy.", "text/markdown")})
    assert uploaded.status_code == 200, uploaded.text
    conversation_id = client.post("/conversations/from_template", headers=AUTH, json={
        "template_name": "general", "project_id": project_id,
    }).json()["conversation_id"]
    return project_id, conversation_id, brain.json()["revision"]


def _chat(client, mock, conversation_id, project_id, prompt, reply):
    route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ollama_chat_json(reply))
    response = client.post("/chat", headers=AUTH, json={
        "conversation_id": conversation_id, "prompt": prompt, "node_id": "node-test",
        "model": MODEL_ID, "project_id": project_id,
    })
    assert response.status_code == 200, response.text
    return response.json(), json.loads(route.calls.last.request.content)["messages"]


def test_chat_reply_names_its_sources_and_the_model_never_sees_them(router_factory):
    _, client, _ = router_factory()
    project_id, conversation_id, revision = _project_with_context(client)
    with respx.mock(assert_all_called=True) as mock:
        load_inventory(client, mock)
        body, _ = _chat(client, mock, conversation_id, project_id, "Use the launch checklist", "First answer")
        assert body["sources"] == {"brain_revision": revision, "files": ["launch.md"], "artifacts": []}

        _, second_payload = _chat(client, mock, conversation_id, project_id, "And again", "Second answer")

    saved = client.get(f"/conversations/{conversation_id}", headers=AUTH).json()["messages"]
    assert saved[1]["sources"]["files"] == ["launch.md"]
    assert all("sources" not in message for message in second_payload)
    assert "launch.md" not in json.dumps([m for m in second_payload if m["role"] != "system"])


def test_stream_sends_sources_before_the_end_and_saves_them(router_factory):
    router, client, _ = router_factory()
    project_id, conversation_id, revision = _project_with_context(client)
    with respx.mock(assert_all_called=True) as mock:
        load_inventory(client, mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=httpx.Response(
            200, headers={"content-type": "application/x-ndjson"},
            content=line("Streamed ") + line("answer") + line("", done=True)))
        response = client.post("/chat/stream", headers=AUTH, json={
            "conversation_id": conversation_id, "prompt": "Use the launch checklist",
            "node_id": "node-test", "model": MODEL_ID, "project_id": project_id,
        })
    sent = events(response.text)
    sources = [e["sources"] for e in sent if "sources" in e]
    assert sources == [{"brain_revision": revision, "files": ["launch.md"], "artifacts": []}]
    assert sent[-1]["done"] is True
    stored = json.loads(router.DATA_FILE.read_text())[conversation_id]["messages"]
    assert stored[-1]["content"] == "Streamed answer"
    assert stored[-1]["sources"] == sources[0]


def test_chat_without_a_project_carries_no_sources(router_factory):
    _, client, _ = router_factory()
    conversation_id = client.post("/conversations/from_template", headers=AUTH, json={
        "template_name": "general",
    }).json()["conversation_id"]
    with respx.mock(assert_all_called=True) as mock:
        load_inventory(client, mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ollama_chat_json("Plain"))
        response = client.post("/chat", headers=AUTH, json={
            "conversation_id": conversation_id, "prompt": "hi", "node_id": "node-test", "model": MODEL_ID,
        })
    assert "sources" not in response.json()
    saved = client.get(f"/conversations/{conversation_id}", headers=AUTH).json()["messages"]
    assert saved[-1] == {"role": "assistant", "content": "Plain"} or "sources" not in saved[-1]
