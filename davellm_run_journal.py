"""Metadata-only journal of tool-run events, kept on the serving host (DLQ-16).

DaveHarness emits `RunEvent`s that carry identifiers, kinds, statuses, reason codes, counts and
timings, never arguments, results, message text or approval nonces. This sink appends each event
as one JSON line under the data folder, rotates the file at a size cap, and never raises into the
run. The journal is history only: nothing reads it back to restore or resume a run.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Set

from daveharness.events import RunEvent

JOURNAL_NAME = "run_journal.jsonl"
JOURNAL_MAX_BYTES = 2 * 1024 * 1024
RECENT_RUNS_LIMIT = 20
_TERMINAL_KINDS = frozenset({"terminal"})


class RunJournal:
    """An `EventSink` that appends events to `path`, keeping at most one rotated copy."""

    def __init__(self, path: Path, *, max_bytes: int = JOURNAL_MAX_BYTES) -> None:
        if max_bytes < 1024:
            raise ValueError("journal cap must be at least 1 KiB")
        self.path = Path(path)
        self.max_bytes = max_bytes
        self.failures = 0
        self._lock = threading.Lock()

    @property
    def rotated(self) -> Path:
        return self.path.with_name(self.path.name + ".1")

    async def emit(self, event: RunEvent) -> None:
        self.append(event)

    def append(self, event: RunEvent) -> None:
        try:
            line = (json.dumps(event.to_dict(), sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
            with self._lock:
                try:
                    size = self.path.stat().st_size
                except FileNotFoundError:
                    size = 0
                if size and size + len(line) > self.max_bytes:
                    os.replace(self.path, self.rotated)
                fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
                try:
                    os.write(fd, line)
                finally:
                    os.close(fd)
        except (OSError, TypeError, ValueError):
            # History must never stop or alter a run.
            self.failures += 1


def _events(path: Path, max_bytes: int) -> List[RunEvent]:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return []
    try:
        with os.fdopen(fd, "rb") as handle:
            raw = handle.read(max_bytes + 1)
    except OSError:
        return []
    events = []
    for line in raw[:max_bytes].splitlines():
        try:
            events.append(RunEvent.from_dict(json.loads(line)))
        except (ValueError, TypeError):
            continue
    return events


def recent_runs(journal: RunJournal, limit: int = RECENT_RUNS_LIMIT) -> List[Dict[str, Any]]:
    """The newest runs in the journal, one summary each: when, how far, and how they ended.

    `tool_calls_requested` counts the calls the run decided on (allowed, paused for approval or
    refused) and `tool_calls` the ones that started, so a rejected call reads as asked for and
    not run (DLQ-25). The journal has no event for a call still queued behind one that ended the
    run, so such calls are in neither count.
    """
    runs: Dict[str, Dict[str, Any]] = {}
    decided: Dict[str, Set[str]] = {}
    for event in _events(journal.rotated, journal.max_bytes) + _events(journal.path, journal.max_bytes):
        run = runs.setdefault(event.run_id, {
            "run_id": event.run_id, "started_at": event.timestamp, "updated_at": event.timestamp,
            "steps": 0, "tool_calls": 0, "tool_calls_requested": 0, "approvals": 0,
            "status": "running", "reason_code": None,
        })
        run["updated_at"] = event.timestamp
        run["steps"] = max(run["steps"], event.step)
        if event.call_id is not None:
            decided.setdefault(event.run_id, set()).add(event.call_id)
        if event.kind == "tool_start":
            run["tool_calls"] += 1
        elif event.kind == "approval_required":
            run["approvals"] += 1
            run["status"] = "approval_required"
        elif event.kind == "approval_decision":
            run["status"] = "running"
        elif event.kind in _TERMINAL_KINDS:
            run["status"] = event.status or "ended"
            run["reason_code"] = event.reason_code
    for run in runs.values():
        # A call that ran was asked for, whatever its journal line carries.
        run["tool_calls_requested"] = max(len(decided.get(run["run_id"], ())), run["tool_calls"])
    ordered = sorted(runs.values(), key=lambda item: item["updated_at"], reverse=True)
    return ordered[:max(0, limit)]
