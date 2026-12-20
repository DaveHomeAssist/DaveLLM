"""DLQ-10: an image added to a chat is stored as a library reference, never as image bytes."""

from conftest import TEST_API_KEY

AUTH = {"X-API-Key": TEST_API_KEY}


def _conversation(client):
    return client.post("/conversations/from_template", headers=AUTH, json={
        "template_name": "general",
    }).json()["conversation_id"]


def _router(router_factory, monkeypatch):
    monkeypatch.delenv("DAVE_IMAGE_DIR", raising=False)
    monkeypatch.delenv("DAVE_IMAGE_RETENTION_DAYS", raising=False)
    return router_factory()


def test_added_image_is_saved_as_a_reference_and_survives_a_reload(router_factory, monkeypatch):
    router, client, data_dir = _router(router_factory, monkeypatch)
    saved = router.IMAGE_STORE.save(b"\x89PNG fake", {"stage": "draft"})
    cid = _conversation(client)

    res = client.post(f"/conversations/{cid}/images", headers=AUTH, json={"image_id": saved["id"]})
    assert res.status_code == 200, res.text
    message = res.json()["message"]
    assert message["type"] == "image_ref"
    assert message["image_id"] == saved["id"]
    assert message["role"] == "assistant"
    assert "data:" not in str(message)

    stored = (data_dir / "dave_conversations.json").read_text(encoding="utf-8")
    assert saved["id"] in stored and "base64" not in stored

    reloaded = client.get(f"/conversations/{cid}", headers=AUTH).json()["messages"]
    assert reloaded[-1]["type"] == "image_ref" and reloaded[-1]["image_id"] == saved["id"]


def test_unknown_image_and_foreign_conversation_are_refused(router_factory, monkeypatch):
    router, client, _ = _router(router_factory, monkeypatch)
    saved = router.IMAGE_STORE.save(b"png", {"stage": "draft"})
    cid = _conversation(client)

    assert client.post(f"/conversations/{cid}/images", json={"image_id": saved["id"]}).status_code == 401
    missing = client.post(f"/conversations/{cid}/images", headers=AUTH, json={"image_id": "img_does_not_exist"})
    assert missing.status_code == 404
    assert client.post("/conversations/nope/images", headers=AUTH, json={"image_id": saved["id"]}).status_code == 404
    router.CONVERSATIONS[cid]["user_id"] = "someone-else"
    assert client.post(f"/conversations/{cid}/images", headers=AUTH, json={"image_id": saved["id"]}).status_code == 403
    assert all(m.get("type") != "image_ref" for m in router.CONVERSATIONS[cid]["messages"])


def test_image_references_never_reach_the_model(router_factory, monkeypatch):
    router, _, _ = _router(router_factory, monkeypatch)
    history = [
        {"role": "user", "content": "draw a stage"},
        {"role": "assistant", "type": "image_ref", "image_id": "img_x", "content": "[image]"},
        {"role": "user", "content": "now describe it"},
    ]
    prepared = router.prepare_history_for_prompt(history)
    assert all(m.get("type") != "image_ref" for m in prepared)
    assert [m["content"] for m in prepared] == ["draw a stage", "now describe it"]
