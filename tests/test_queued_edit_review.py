"""DLQ-49: what a paused run tells the app about the edits waiting behind the pending one.

`tests/fixtures/davellm/approval_pause_two_edits.json` is the part of a paused run's snapshot that
the approval card reads. Two tests share it: this file proves the router still reports a pause that
way, and `tests/test_approval_preview.mjs` proves the app lists the waiting edit from it. Change the
fixture only together with both.
"""
import json
from pathlib import Path

import httpx
import pytest
import respx

from conftest import TEST_NODE_URL
from test_agent_lifecycle_api import AUTH, inventory, new_run, settled
from test_notion_tools import _persistent_loop

FIXTURE = Path(__file__).parent / "fixtures" / "davellm" / "approval_pause_two_edits.json"
DECISION_FIELDS = ("call_id", "digest", "definition_fingerprint", "permission", "nonce")


def edit_call(call_id, old_text, new_text):
    return {"id": call_id, "type": "function", "function": {
        "name": "file.edit", "arguments": {"path": "notes.txt", "old_text": old_text, "new_text": new_text},
    }}


def review_view(snapshot):
    """The part of a paused run's snapshot that the approval card's list of waiting edits reads."""
    pending = snapshot["pending_call"]
    return {
        "status": snapshot["status"],
        "queued_calls": snapshot["queued_calls"],
        "pending_call": {key: pending[key] for key in ("call_id", "tool_name", "arguments", "remaining_calls")},
    }


@pytest.fixture
def two_edit_run(router_factory, monkeypatch, tmp_path):
    """A run paused on the first of two `file.edit` calls that one model step asked for."""
    root = tmp_path / "allowed"
    root.mkdir()
    notes = root / "notes.txt"
    notes.write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
    monkeypatch.setenv("DAVE_ENABLE_EXTENDED_TOOLS", "true")
    _, client, _ = router_factory(tools=True, tool_roots=[str(root)])
    calls = [edit_call("call_first", "alpha", "ALPHA"), edit_call("call_second", "gamma", "GAMMA")]
    with respx.mock(assert_all_called=True) as mock, _persistent_loop(client):
        inventory(client, mock)
        route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=httpx.Response(
            200, json={"message": {"role": "assistant", "content": "", "tool_calls": calls}, "done": True},
        ))
        created = new_run(client, selected_tools=["file.edit"])
        assert created.status_code == 200, created.text
        run_id = created.json()["run_id"]
        yield client, run_id, settled(client, run_id), notes, route


def test_a_paused_run_reports_the_edits_waiting_behind_the_pending_one(two_edit_run):
    _, _, paused, notes, route = two_edit_run

    assert review_view(paused["snapshot"]) == json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert notes.read_text(encoding="utf-8") == "alpha\nbeta\ngamma\n"
    assert len(route.calls) == 1


def test_the_waiting_edit_pauses_for_its_own_approval(two_edit_run):
    client, run_id, paused, notes, route = two_edit_run
    pending = paused["snapshot"]["pending_call"]

    decided = client.post(
        f"/tools/agent/runs/{run_id}/decisions", headers=AUTH,
        json={**{key: pending[key] for key in DECISION_FIELDS}, "decision": "approve"},
    )

    assert decided.status_code == 200, decided.text
    after = settled(client, run_id)["snapshot"]
    assert after["status"] == "approval_required"
    assert after["pending_call"]["call_id"] == "call_second"
    assert after["pending_call"]["remaining_calls"] == []
    assert notes.read_text(encoding="utf-8") == "ALPHA\nbeta\ngamma\n"
    assert len(route.calls) == 1, "the second edit came from the same model step"
