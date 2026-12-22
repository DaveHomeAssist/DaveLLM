"""DLQ-16: the run journal keeps metadata only, rotates at its cap, never raises, and feeds Cluster."""

import asyncio
import json
import os
from datetime import datetime, timezone

import pytest

from daveharness import Harness, KNOWN_PERMISSIONS, RunRequest, ToolDefinition, ToolRegistry
from daveharness.events import RunEvent
from davellm_run_journal import RunJournal, recent_runs
from test_api_contracts import AUTH

NOW = datetime(2026, 12, 22, 3, 0, tzinfo=timezone.utc)
SECRET = "canary-argument-text-7f3a"


def event(run_id, sequence, kind, *, status=None, reason=None, step=1, tool=None):
    return RunEvent(run_id=run_id, sequence=sequence, kind=kind, step=step, call_id=None, tool_name=tool,
                    status=status, reason_code=reason, timestamp=NOW.isoformat())


@pytest.mark.asyncio
async def test_a_real_run_journals_metadata_and_never_its_content(tmp_path):
    registry = ToolRegistry()
    registry.register(ToolDefinition(
        name="lookup", description="Lookup", parameters={"type": "object"},
        handler=lambda args: SECRET + " result", permission="read", cancellation="abandon",
    ))

    async def model(messages, _schemas):
        if len(messages) == 1:
            call = {"id": "call_1", "type": "function", "function": {"name": "lookup", "arguments": json.dumps({"q": SECRET})}}
            return {"role": "assistant", "tool_calls": [call]}
        return {"role": "assistant", "content": SECRET + " answer"}

    journal = RunJournal(tmp_path / "run_journal.jsonl")
    harness = Harness(registry=registry, invoke_model=model, clock=lambda: NOW, event_sink=journal)
    request = RunRequest.create([{"role": "user", "content": SECRET}], run_id="run_a",
                                allowed_permissions=tuple(sorted(KNOWN_PERMISSIONS)))
    assert (await harness.start(request)).status == "completed"
    for _ in range(50):
        if b'"terminal"' in (journal.path.read_bytes() if journal.path.exists() else b""):
            break
        await asyncio.sleep(0.01)
    raw = journal.path.read_text()
    assert SECRET not in raw
    kinds = [json.loads(line)["kind"] for line in raw.splitlines()]
    assert kinds[0] == "created" and kinds[-1] == "terminal" and "tool_start" in kinds
    assert oct(journal.path.stat().st_mode & 0o777) == "0o600"
    [run] = recent_runs(journal)
    assert run["run_id"] == "run_a" and run["status"] == "completed" and run["tool_calls"] == 1


def test_rotation_keeps_one_older_file_and_summaries_span_both(tmp_path):
    journal = RunJournal(tmp_path / "run_journal.jsonl", max_bytes=1024)
    for n in range(1, 40):
        journal.append(event(f"run_{n % 4}", n, "tool_start", status="running"))
    assert journal.rotated.exists() and journal.path.stat().st_size <= 1024
    assert journal.rotated.stat().st_size <= 1024
    assert not (tmp_path / "run_journal.jsonl.2").exists()
    assert {run["run_id"] for run in recent_runs(journal)} == {"run_0", "run_1", "run_2", "run_3"}


def test_approval_and_terminal_states_and_bad_lines(tmp_path):
    journal = RunJournal(tmp_path / "run_journal.jsonl")
    journal.append(event("run_b", 1, "approval_required", status="approval_required", reason="approval_required"))
    with open(journal.path, "a") as handle:
        handle.write("not json\n" + json.dumps({"run_id": "x", "secret": SECRET}) + "\n")
    [paused] = recent_runs(journal)
    assert paused["status"] == "approval_required" and paused["approvals"] == 1
    journal.append(event("run_b", 2, "approval_decision", status="reject", reason="rejected"))
    journal.append(event("run_b", 3, "terminal", status="approval_rejected", reason="approval_rejected"))
    [ended] = recent_runs(journal)
    assert ended["status"] == "approval_rejected" and ended["reason_code"] == "approval_rejected"
    assert SECRET not in json.dumps(recent_runs(journal))
    assert recent_runs(journal, limit=0) == []


def test_write_failures_never_raise(tmp_path):
    target = tmp_path / "elsewhere"
    target.write_text("")
    link = tmp_path / "run_journal.jsonl"
    os.symlink(target, link)
    journal = RunJournal(link)
    journal.append(event("run_c", 1, "created"))
    assert journal.failures == 1 and target.read_text() == ""
    assert recent_runs(journal) == []


def test_route_is_protected_and_the_harness_writes_to_the_journal(router_factory):
    router, client, _ = router_factory()
    assert router.HARNESS.event_sink is router.RUN_JOURNAL
    assert router.RUN_JOURNAL.path == router.BASE_DIR / "run_journal.jsonl"
    router.RUN_JOURNAL.append(event("run_d", 1, "terminal", status="completed", reason="completed"))
    body = client.get("/monitoring/runs", headers=AUTH).json()
    assert body["runs"][0]["run_id"] == "run_d" and body["write_failures"] == 0
    assert client.get("/monitoring/runs").status_code in (401, 403)
