"""Offline Computer Use fixture. Importing this module starts nothing."""
from __future__ import annotations

import base64
import json
import subprocess
import threading
from pathlib import Path

import davellm_computer_use as cu

HERE = Path(__file__).parent
TASKS = json.loads((HERE / "tasks.json").read_text(encoding="utf-8"))


def passed(case, state):
    """Compare every declared marker, including complete nested records."""
    return all(key in state and state[key] == value for key, value in case["goal"].items())


class WorkshopDriver(cu.MockDriver):
    """Use as a context manager, with one runtime and one task at a time."""

    name = "workshop"
    prompt_note = "One offline Bracken Field Station window. Use clicks, typing and basic editing keys."

    def __init__(self):
        super().__init__(**TASKS["viewport"], dpi=96, second_monitor=False)
        self.focused = "Bracken Field Station"
        self._windows = [{"id": "1", "title": self.focused, "active": True}]
        self._pipe = subprocess.Popen(
            ["node", str(HERE / "browser.cjs")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, encoding="utf-8",
        )
        self._wire = threading.Lock()  # runtime target checks can run on another thread

    def __enter__(self):
        try:
            self.reset()
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self._pipe.stdin.close()
        try:
            self._pipe.wait(timeout=8)
        except subprocess.TimeoutExpired:
            self._pipe.kill()
            self._pipe.wait()
        finally:
            self._pipe.stdout.close()

    def _request(self, action, **params):
        with self._wire:
            self._pipe.stdin.write(json.dumps(dict(action=action, **params)) + "\n")
            self._pipe.stdin.flush()
            line = self._pipe.stdout.readline()
        if not line:
            raise cu.ComputerUseError("Workshop browser stopped")
        reply = json.loads(line)
        if "error" in reply:
            raise cu.ComputerUseError(reply["error"])
        return reply["result"]

    def reset(self):
        self._request("reset")
        self.actions.clear()
        self.cursor, self.typed, self.delivered = (0, 0), "", 0

    def begin_commit_trial(self, *, interrupt=True):
        """Arm the first valid submission immediately after a fresh reset."""
        self._request("commit-trial", interrupt=interrupt)

    def commit_evidence(self):
        """Read the saved tab store separately from the in-memory UI state."""
        return self._request("evidence")

    def reload(self):
        """Interrupt an in-progress form without discarding the tab's draft."""
        self._request("reload")

    def state(self):
        return self._request("state")

    def capture(self, monitor_id=None, region=None):
        monitor = self._monitor(monitor_id)
        rgb = base64.b64decode(self._request("capture", region=region))
        return cu._frame(monitor, rgb, region)

    def visible_controls(self):
        return self._request("controls")

    def control_at(self, x, y):
        for item in self.visible_controls():
            left, top, right, bottom = item["bounds"]
            if left <= x < right and top <= y < bottom:
                return item
        return super().control_at(x, y)

    def focused_control(self):
        return next((item for item in self.visible_controls() if item["focused"]), {})

    def _commit(self, gate, token, record):
        # MockDriver already splits typing into gated characters.
        def deliver():
            self._request(**record)
            self.actions.append(record)
            self.delivered += 1

        gate.run(token, deliver)
