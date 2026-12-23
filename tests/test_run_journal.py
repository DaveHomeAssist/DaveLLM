"""DLQ-16: the run journal keeps metadata only, rotates at its cap, never raises, and feeds Cluster.

DLQ-25: a run's summary counts the tool calls it asked for and the tool calls that ran as two
numbers, so a rejected or refused call no longer reads as a run that asked for nothing.

DLQ-51: the journal works where Python has no O_NOFOLLOW (Windows), and still refuses a symlink
in place of its file there.
"""

import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from daveharness import ApprovalDecision, Harness, KNOWN_PERMISSIONS, RunRequest, ToolDefinition, ToolRegistry
from daveharness.events import RunEvent
from davellm_run_journal import RunJournal, recent_runs
from test_api_contracts import AUTH

NOW = datetime(2026, 12, 22, 3, 0, tzinfo=timezone.utc)
SECRET = "canary-argument-text-7f3a"


SUMMARY_KEYS = {
    "run_id", "started_at", "updated_at", "steps", "tool_calls", "tool_calls_requested", "approvals",
    "status", "reason_code",
}


def event(run_id, sequence, kind, *, status=None, reason=None, step=1, tool=None, call=None):
    return RunEvent(run_id=run_id, sequence=sequence, kind=kind, step=step, call_id=call, tool_name=tool,
                    status=status, reason_code=reason, timestamp=NOW.isoformat())


def tool_call(call_id, name):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps({"q": SECRET})}}


def write_tool(effects):
    """A registry whose one tool writes, so every call to it pauses for approval."""
    registry = ToolRegistry()
    registry.register(ToolDefinition(
        name="write", description="Write", parameters={"type": "object"},
        handler=lambda args: effects.append(args) or "ok",
        permission="write", approval_required=True, cancellation="bounded",
    ))
    return registry


def decision(paused, choice):
    pending = paused.snapshot.pending_call
    return ApprovalDecision(
        run_id=paused.snapshot.run_id, call_id=pending.call_id, digest=pending.digest,
        definition_fingerprint=pending.definition_fingerprint, permission=pending.permission,
        nonce=pending.nonce, decision_id="decision_1", decision=choice,
        issued_at=pending.created_at, expires_at=pending.expires_at,
    )


async def ended(journal):
    """Wait for the run's last event to reach the journal, then return its one summary."""
    for _ in range(100):
        if b'"terminal"' in (journal.path.read_bytes() if journal.path.exists() else b""):
            break
        await asyncio.sleep(0.01)
    [run] = recent_runs(journal)
    return run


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
    assert run["tool_calls_requested"] == 1 and set(run) == SUMMARY_KEYS
    assert SECRET not in json.dumps(run)


# DLQ-25: calls asked for and calls run are two numbers ----------------------------------------

@pytest.mark.asyncio
async def test_a_rejected_run_asked_for_one_call_and_ran_none(tmp_path):
    effects = []

    async def model(_messages, _schemas):
        return {"role": "assistant", "tool_calls": [tool_call("call_1", "write")]}

    journal = RunJournal(tmp_path / "run_journal.jsonl")
    harness = Harness(registry=write_tool(effects), invoke_model=model, clock=lambda: NOW, event_sink=journal)
    paused = await harness.start(RunRequest.create(
        [{"role": "user", "content": SECRET}], run_id="run_r", allowed_permissions=tuple(sorted(KNOWN_PERMISSIONS)),
    ))
    assert paused.status == "approval_required"
    assert (await harness.decide(decision(paused, "reject"))).status == "approval_rejected"
    run = await ended(journal)
    assert effects == []
    assert (run["tool_calls_requested"], run["tool_calls"], run["approvals"]) == (1, 0, 1)
    assert run["status"] == "approval_rejected" and set(run) == SUMMARY_KEYS
    assert SECRET not in journal.path.read_text() + json.dumps(run)


@pytest.mark.asyncio
async def test_an_approved_call_is_asked_for_once_and_run_once(tmp_path):
    effects = []

    async def model(messages, _schemas):
        if len(messages) == 1:
            return {"role": "assistant", "tool_calls": [tool_call("call_1", "write")]}
        return {"role": "assistant", "content": "done"}

    journal = RunJournal(tmp_path / "run_journal.jsonl")
    harness = Harness(registry=write_tool(effects), invoke_model=model, clock=lambda: NOW, event_sink=journal)
    paused = await harness.start(RunRequest.create(
        [{"role": "user", "content": "go"}], run_id="run_ok", allowed_permissions=tuple(sorted(KNOWN_PERMISSIONS)),
    ))
    assert (await harness.decide(decision(paused, "approve"))).status == "completed"
    run = await ended(journal)
    assert len(effects) == 1
    # The call is decided twice (paused, then allowed once approved) and still counts once.
    assert (run["tool_calls_requested"], run["tool_calls"], run["approvals"]) == (1, 1, 1)


@pytest.mark.asyncio
async def test_a_call_the_run_may_not_make_is_asked_for_and_not_run(tmp_path):
    effects = []

    async def model(messages, _schemas):
        if len(messages) == 1:
            return {"role": "assistant", "tool_calls": [tool_call("call_1", "write")]}
        return {"role": "assistant", "content": "done"}

    journal = RunJournal(tmp_path / "run_journal.jsonl")
    harness = Harness(registry=write_tool(effects), invoke_model=model, clock=lambda: NOW, event_sink=journal)
    result = await harness.start(RunRequest.create(
        [{"role": "user", "content": "go"}], run_id="run_denied", allowed_permissions=("read",),
    ))
    assert result.status == "completed"
    run = await ended(journal)
    assert effects == []
    assert (run["tool_calls_requested"], run["tool_calls"], run["approvals"]) == (1, 0, 0)


def test_a_call_that_ran_always_counts_as_asked_for(tmp_path):
    journal = RunJournal(tmp_path / "run_journal.jsonl")
    journal.append(event("run_e", 1, "tool_start", status="running", tool="lookup", call="call_1"))
    journal.append(event("run_e", 2, "tool_start", status="running", tool="lookup"))  # a line with no call id
    [run] = recent_runs(journal)
    assert (run["tool_calls_requested"], run["tool_calls"]) == (2, 2)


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


def no_nofollow_flag(monkeypatch):
    """A platform whose Python has no O_NOFOLLOW, as on Windows: the name is missing, not zero."""
    monkeypatch.delattr(os, "O_NOFOLLOW")
    monkeypatch.setattr(sys.modules[RunJournal.__module__], "_O_NOFOLLOW", 0, raising=False)


def line_of(run_id):
    """One journal line as the journal writes it, for a file the journal must not read."""
    return json.dumps(event(run_id, 1, "terminal", status="completed", reason="completed").to_dict()) + "\n"


def test_history_is_written_and_read_where_the_platform_has_no_nofollow_flag(tmp_path, monkeypatch):
    no_nofollow_flag(monkeypatch)
    journal = RunJournal(tmp_path / "run_journal.jsonl", max_bytes=1024)
    for n in range(1, 40):
        journal.append(event(f"run_{n % 4}", n, "tool_start", status="running"))
    assert journal.failures == 0
    assert journal.rotated.exists() and journal.path.stat().st_size <= 1024
    assert {run["run_id"] for run in recent_runs(journal)} == {"run_0", "run_1", "run_2", "run_3"}


@pytest.mark.parametrize("flag", ["present", "missing"])
def test_a_link_in_place_of_the_journal_gets_no_line_and_is_not_read(tmp_path, monkeypatch, flag):
    if flag == "missing":
        no_nofollow_flag(monkeypatch)
    target = tmp_path / "elsewhere"
    target.write_text(line_of("run_elsewhere"))
    link = tmp_path / "run_journal.jsonl"
    os.symlink(target, link)
    journal = RunJournal(link)
    journal.append(event("run_c", 1, "created"))
    assert journal.failures == 1 and target.read_text() == line_of("run_elsewhere")
    assert recent_runs(journal) == []


def swap_in_a_link_before_each_open(monkeypatch, path, target):
    """The moment between the journal's look at its path and its open: a link is put there."""
    real_open = os.open

    def swap_then_open(name, flags, mode=0o777, *, dir_fd=None):
        if Path(name) == path and not path.is_symlink():
            path.unlink(missing_ok=True)
            os.symlink(target, path)
        return real_open(name, flags, mode)

    monkeypatch.setattr(os, "open", swap_then_open)


def test_without_the_flag_a_link_put_there_after_the_look_gets_no_line(tmp_path, monkeypatch):
    no_nofollow_flag(monkeypatch)
    target = tmp_path / "elsewhere"
    target.write_text("")
    journal = RunJournal(tmp_path / "run_journal.jsonl")
    journal.append(event("run_f", 1, "created"))
    swap_in_a_link_before_each_open(monkeypatch, journal.path, target)
    journal.append(event("run_f", 2, "terminal", status="completed", reason="completed"))
    assert journal.failures == 1 and target.read_text() == ""


def test_without_the_flag_a_link_put_there_after_the_look_is_not_read(tmp_path, monkeypatch):
    no_nofollow_flag(monkeypatch)
    target = tmp_path / "elsewhere"
    target.write_text(line_of("run_elsewhere"))
    journal = RunJournal(tmp_path / "run_journal.jsonl")
    journal.append(event("run_g", 1, "created"))
    swap_in_a_link_before_each_open(monkeypatch, journal.path, target)
    assert recent_runs(journal) == []


def test_without_the_flag_or_file_ids_a_link_put_there_after_the_look_gets_no_line(tmp_path, monkeypatch):
    # A file system that gives every file the same id: only the look at the path can tell.
    no_nofollow_flag(monkeypatch)
    monkeypatch.setattr(os.path, "samestat", lambda first, second: True)
    target = tmp_path / "elsewhere"
    target.write_text("")
    journal = RunJournal(tmp_path / "run_journal.jsonl")
    journal.append(event("run_l", 1, "created"))
    swap_in_a_link_before_each_open(monkeypatch, journal.path, target)
    journal.append(event("run_l", 2, "terminal", status="completed", reason="completed"))
    assert journal.failures == 1 and target.read_text() == ""


def test_without_the_flag_a_link_put_there_and_taken_away_again_gets_no_line(tmp_path, monkeypatch):
    # The open follows the link, and by the time the journal looks again a plain file is back.
    no_nofollow_flag(monkeypatch)
    target = tmp_path / "elsewhere"
    target.write_text("")
    journal = RunJournal(tmp_path / "run_journal.jsonl")
    real_open = os.open

    def link_during_the_open(name, flags, mode=0o777, *, dir_fd=None):
        os.symlink(target, journal.path)
        try:
            return real_open(name, flags, mode)
        finally:
            journal.path.unlink()
            journal.path.write_text("")

    monkeypatch.setattr(os, "open", link_during_the_open)
    journal.append(event("run_i", 1, "created"))
    assert journal.failures == 1 and target.read_text() == "" and journal.path.read_text() == ""


def test_without_the_flag_a_link_to_a_file_that_does_not_exist_creates_nothing(tmp_path, monkeypatch):
    no_nofollow_flag(monkeypatch)
    target = tmp_path / "not-there"
    link = tmp_path / "run_journal.jsonl"
    os.symlink(target, link)
    journal = RunJournal(link)
    journal.append(event("run_j", 1, "created"))
    assert journal.failures == 1 and not target.exists()
    assert recent_runs(journal) == []


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs a list of this process's open files")
def test_without_the_flag_a_refused_open_leaves_no_file_open(tmp_path, monkeypatch):
    no_nofollow_flag(monkeypatch)
    target = tmp_path / "elsewhere"
    target.write_text(line_of("run_elsewhere"))
    journal = RunJournal(tmp_path / "run_journal.jsonl")
    journal.append(event("run_k", 1, "created"))
    swap_in_a_link_before_each_open(monkeypatch, journal.path, target)
    before = len(os.listdir("/proc/self/fd"))
    for n in range(2, 12):
        journal.path.unlink()
        journal.path.write_text("")
        journal.append(event("run_k", n, "created"))
        journal.path.unlink()
        journal.path.write_text("")
        assert recent_runs(journal) == []
    assert journal.failures == 10 and len(os.listdir("/proc/self/fd")) == before


def test_an_error_nobody_expected_is_counted_and_never_raised(tmp_path):
    class Unwritable:
        def to_dict(self):
            raise RuntimeError("no line for this one")

    journal = RunJournal(tmp_path / "run_journal.jsonl")
    journal.append(Unwritable())
    assert journal.failures == 1 and not journal.path.exists()


def test_every_open_asks_for_binary_mode_where_the_platform_has_a_text_mode(tmp_path, monkeypatch):
    # Windows opens a file in text mode unless O_BINARY is given, and a text mode write turns each
    # line end into two bytes. The flag does not exist here, so a spare bit stands in for it.
    binary = 1 << 30
    asked = []
    real_open = os.open

    def recording_open(name, flags, mode=0o777, *, dir_fd=None):
        asked.append(bool(flags & binary))
        return real_open(name, flags & ~binary, mode)

    monkeypatch.setattr(sys.modules[RunJournal.__module__], "_O_BINARY", binary, raising=False)
    monkeypatch.setattr(os, "open", recording_open)
    journal = RunJournal(tmp_path / "run_journal.jsonl")
    journal.append(event("run_h", 1, "terminal", status="completed", reason="completed"))
    assert [run["run_id"] for run in recent_runs(journal)] == ["run_h"]
    assert asked and all(asked)


def test_the_run_list_answers_where_the_platform_has_no_nofollow_flag(router_factory, monkeypatch):
    router, client, _ = router_factory()
    no_nofollow_flag(monkeypatch)
    router.RUN_JOURNAL.append(event("run_w", 1, "terminal", status="completed", reason="completed"))
    answer = client.get("/monitoring/runs", headers=AUTH)
    assert answer.status_code == 200
    assert answer.json()["runs"][0]["run_id"] == "run_w" and answer.json()["write_failures"] == 0


def test_route_is_protected_and_the_harness_writes_to_the_journal(router_factory):
    router, client, _ = router_factory()
    assert router.HARNESS.event_sink is router.RUN_JOURNAL
    assert router.RUN_JOURNAL.path == router.BASE_DIR / "run_journal.jsonl"
    router.RUN_JOURNAL.append(event("run_d", 1, "terminal", status="completed", reason="completed"))
    body = client.get("/monitoring/runs", headers=AUTH).json()
    assert body["runs"][0]["run_id"] == "run_d" and body["write_failures"] == 0
    assert client.get("/monitoring/runs").status_code in (401, 403)
