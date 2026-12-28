"""DLQ-99: a project can be renamed and deleted. Its chats stay, with nothing of the project in them."""

import pytest
import respx

from conftest import ollama_chat_ndjson
from test_api_contracts import AUTH, chat_body, mock_inventory

EARLIER = "2026-01-01T00:00:00"


@pytest.fixture
def project(router_factory):
    router, client, data_dir = router_factory()
    created = client.post("/projects", json={"name": "Juniper", "system_prompt": "Always answer in haiku."}, headers=AUTH)
    project_id = created.json()["project_id"]
    chat = router.new_conversation_record("default", project_id)
    chat["updated_at"] = EARLIER
    chat["messages"] = [{"role": "user", "content": "first"}, {"role": "assistant", "content": "answer"}]
    router.CONVERSATIONS["chat-1"] = chat
    return router, client, data_dir, project_id


def test_a_rename_keeps_everything_else(project):
    router, client, _, project_id = project
    url = f"/projects/{project_id}"
    before = client.get(url, headers=AUTH).json()
    after = client.put(url, json={"name": "  Juniper tour  "}, headers=AUTH)
    assert after.status_code == 200
    changed = {key for key, value in after.json().items() if before.get(key) != value}
    assert changed - {"updated_at"} == {"name"}
    assert after.json()["name"] == "Juniper tour"
    for blank in ("", "   "):
        assert client.put(url, json={"name": blank}, headers=AUTH).status_code == 422
    assert client.get(url, headers=AUTH).json()["name"] == "Juniper tour"


@pytest.mark.parametrize("older_record", [False, True])
def test_a_deleted_project_leaves_its_chats_and_nothing_else(project, older_record):
    router, client, data_dir, project_id = project
    chat = router.CONVERSATIONS["chat-1"]
    if older_record:  # a chat saved before the instructions had layers holds one text with the project's in it
        chat.pop("session_override", None)
        chat.pop("instruction_mode", None)
        chat["system_prompt"] = router.compose_system_instructions(router.get_global_system_prompt(), "Always answer in haiku.", "")
    client.put(f"/projects/{project_id}/notepad", json={"content": "load in at 8"}, headers=AUTH)
    sent = client.post(f"/projects/{project_id}/files", files={"file": ("a.md", b"# Notes", "text/markdown")}, headers=AUTH)
    assert sent.status_code == 200

    assert client.delete(f"/projects/{project_id}", headers=AUTH).status_code == 200

    assert client.get(f"/projects/{project_id}", headers=AUTH).status_code == 404
    assert client.get("/projects", headers=AUTH).json()["projects"] == []
    assert not [path for path in (data_dir / "project_uploads").rglob("*") if path.is_file()]
    stored = router.load_conversations()["chat-1"]
    for kept in (chat, stored):
        assert kept["project_id"] is None
        assert [message["content"] for message in kept["messages"]] == ["first", "answer"]
        assert "haiku" not in kept["system_prompt"]
        assert kept["updated_at"] == EARLIER, "the chat keeps its place in the list"
    layers = client.get("/conversations/chat-1/instructions", headers=AUTH)
    assert layers.status_code == 200 and "haiku" not in layers.json()["effective"]
    assert client.delete(f"/projects/{project_id}", headers=AUTH).status_code == 404


def test_a_project_deleted_while_the_model_writes_keeps_the_reply(project, monkeypatch):
    router, client, _, project_id = project
    build = router.build_project_messages_for_node

    def build_then_delete(*args, **kwargs):
        built = build(*args, **kwargs)
        router.delete_project(project_id, "default")
        return built

    monkeypatch.setattr(router, "build_project_messages_for_node", build_then_delete)
    with respx.mock as mock:
        mock_inventory(mock)
        client.get("/nodes/node-test/models", headers=AUTH)
        done = {"message": {"role": "assistant", "content": "done"}, "done": True, "done_reason": "stop"}
        mock.post(url__regex=r".*/api/chat$").mock(return_value=ollama_chat_ndjson(done))
        sent = client.post("/chat/stream", json=chat_body("chat-1"), headers=AUTH)
    assert sent.status_code == 200
    assert '"error"' not in sent.text
    stored = router.load_conversations()["chat-1"]
    assert [m["content"] for m in stored["messages"]] == ["first", "answer", "hello", "done"]
    assert stored["project_id"] is None
    assert not router.RECENT_ERRORS
