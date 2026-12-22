"""DLQ-19: editing a past user turn forks a new conversation up to that turn; the original is untouched."""

import json

from test_api_contracts import AUTH

HISTORY = [
    {"role": "user", "content": "First question"},
    {"role": "assistant", "content": "First answer", "sources": {"files": ["a.md"]}},
    {"role": "user", "content": "Second question"},
    {"role": "assistant", "content": "Second answer"},
]


def _conversation(router, client, messages=HISTORY):
    cid = client.post("/conversations/from_template", headers=AUTH, json={"template_name": "general"}).json()["conversation_id"]
    convo = router.CONVERSATIONS[cid]
    convo.update(title="Lights", messages=[dict(m) for m in messages], summary="old summary", tool_activity={"r": 1})
    router.save_conversations(router.CONVERSATIONS)
    return cid


def test_fork_copies_the_turns_before_the_edited_one_and_returns_its_text(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client)
    before = json.loads(router.DATA_FILE.read_text())[cid]
    response = client.post(f"/conversations/{cid}/fork", headers=AUTH, json={"message_index": 2})
    assert response.status_code == 200, response.text
    body = response.json()
    fork = body["conversation_id"]
    assert fork != cid and body["draft"] == "Second question"
    assert body["messages"] == HISTORY[:2] and body["title"] == "Lights (edited)"
    saved = json.loads(router.DATA_FILE.read_text())
    assert saved[cid] == before
    assert saved[fork]["messages"] == HISTORY[:2]
    assert saved[fork]["forked_from"] == {"conversation_id": cid, "message_index": 2}
    assert saved[fork]["system_prompt"] == before["system_prompt"]
    for dropped in ("summary", "tool_activity", "last_summary_at"):
        assert dropped not in saved[fork]
    assert saved[fork]["user_id"] == before["user_id"]


def test_fork_from_the_first_turn_starts_empty(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client)
    body = client.post(f"/conversations/{cid}/fork", headers=AUTH, json={"message_index": 0}).json()
    assert body["messages"] == [] and body["draft"] == "First question"


def test_fork_refuses_anything_but_a_user_turn(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client)
    for index in (1, 3, 4, -1):
        response = client.post(f"/conversations/{cid}/fork", headers=AUTH, json={"message_index": index})
        assert response.status_code in (400, 422), index
    assert client.post("/conversations/missing/fork", headers=AUTH, json={"message_index": 0}).status_code == 404
    assert len(router.CONVERSATIONS) == 1


def test_fork_respects_ownership(router_factory):
    router, client, _ = router_factory()
    cid = _conversation(router, client)
    router.CONVERSATIONS[cid]["user_id"] = "someone-else"
    assert client.post(f"/conversations/{cid}/fork", headers=AUTH, json={"message_index": 0}).status_code == 403
