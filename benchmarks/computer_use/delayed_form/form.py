"""Stage notes with slow, lost and refused saves. It exists only in memory and runs on a clock of its own.

The form keeps a journal of what really happened. `view()` is what a person could see, and an actor gets only that.
Nothing here reads a screen or sends input to one.
"""
from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

import davellm_computer_use as cu

SIZE = (900, 560)
TITLE = "Stage notes"
CHAR = 8  # how wide one character is in the Note field
ROWS = 3  # how many notes the list shows at once
BATCH_SECONDS = 0.01  # how long one click or one typed character takes
BOXES = {  # left, top, width, height
    "Note": (40, 60, 500, 30), "Add note": (560, 58, 140, 34), "Status": (40, 110, 500, 24), "Ready": (40, 150, 90, 26),
    "Send": (40, 200, 120, 34), "Check list": (560, 200, 140, 34), "Notes": (40, 260, 660, 240),
}
ROLES = {"Note": "text field", "Status": "text", "Ready": "check box", "Notes": "list"}
STOPS = ("Note", "Add note", "Ready", "Send", "Check list")  # where Tab goes
SHOWN = (("Saving", "pending"), ("Saved", "confirmed"), ("Not saved", "rejected"), ("No answer", "unknown"))


class Clock:
    """Time that only moves when it is told to, so a five second wait costs nothing and always ends the same."""

    def __init__(self) -> None:
        self.now, self._due, self._order = 0.0, [], 0

    def monotonic(self) -> float:
        return self.now

    def time(self) -> float:
        return self.now

    def at(self, when: float, act: Callable[[], None]) -> None:
        if when <= self.now:
            return act()
        self._order += 1
        self._due.append((round(when, 6), self._order, act))
        self._due.sort(key=lambda item: item[:2])

    def advance(self, seconds: float) -> None:
        end = round(self.now + max(0.0, seconds), 6)
        while self._due and self._due[0][0] <= end:
            self.now, _, act = self._due.pop(0)
            act()
        self.now = end


@dataclass(frozen=True)
class Reply:
    """What becomes of one save. Times count from the press."""

    commit: float | None = 0.35  # when the note is really kept, or never
    shows: tuple[tuple[float, str], ...] = ((0.0, "Saving"), (0.35, "Saved {id}"))
    settled: float | None = None  # from when Check list can say that a save without a note failed


@dataclass(frozen=True)
class Fault:
    """Something the app does by itself in the moment before the nth such input goes out, after it was reviewed."""

    on: str  # "type", "key enter" or "click Add note"
    nth: int
    act: str  # "focus NAME" or "replace NAME"


class NotesForm:
    def __init__(self, clock: Clock, note: str = "", rows: tuple[str, ...] = (), replies: tuple[Reply, ...] = (Reply(),)) -> None:
        self.clock, self.replies = clock, replies
        self.note, self.range = note, (len(note), len(note))  # anchor and caret
        self.kept = [(f"N{number}", text) for number, text in enumerate(rows, 1)]  # the truth
        self.rows, self.top = list(self.kept), 0  # what the list shows
        self.focus, self.status, self.ready, self.sent = "", "", False, 0
        self.made = Counter({name: 1 for name in BOXES})
        self.saves: list[dict[str, Any]] = []
        self.journal: list[dict[str, Any]] = []
        self.counted = {"inputs": 0, "commits": 0, "sends": 0, "toggles": 0}

    def log(self, kind: str, **fields: Any) -> None:
        self.journal.append({"seq": len(self.journal) + 1, "t": self.clock.now, "kind": kind, "focus": self.id(self.focus), **fields})

    def id(self, name: str) -> str:
        """A control that was made again has the same name and another id."""
        return f"{name}#{self.made[name]}" if name else ""

    def view(self) -> dict[str, Any]:
        return {"note": self.note, "range": list(self.range), "focus": self.focus, "status": self.status, "ready": self.ready, "sent": self.sent,
                "rows": self.rows[self.top:self.top + ROWS], "more": self.top + ROWS < len(self.rows)}

    def truth(self) -> dict[str, Any]:
        return {"note": self.note, "notes": [text for _, text in self.kept], "ready": self.ready, "sent": self.sent}

    # What the app does by itself
    def fault(self, act: str) -> None:
        verb, name = act.split(" ", 1)
        if verb == "focus":
            self._focus(name, "app")
        else:
            self.made[name] += 1
            self.log("replaced", control=self.id(name))

    def _focus(self, name: str, by: str) -> None:
        if name != self.focus:
            before, self.focus = self.id(self.focus), name
            self.log("focus", before=before, after=self.id(name), by=by)

    def _save(self) -> None:
        reply = self.replies[min(len(self.saves), len(self.replies) - 1)]
        save = {"number": len(self.saves) + 1, "text": self.note, "at": self.clock.now, "reply": reply, "id": "", "state": ""}
        self.saves.append(save)
        self._state(save, "sent")
        if reply.commit is not None:
            self.clock.at(save["at"] + reply.commit, lambda: self._commit(save))
        for after, label in reply.shows:
            self.clock.at(save["at"] + after, lambda label=label: self._show(save, label))

    def _state(self, save: dict[str, Any], state: str) -> None:
        if save["state"] != state:
            save["state"] = state
            self.log("save", save=save["number"], text=save["text"], state=state, note=save["id"] if state == "confirmed" else "",
                     latency=round(self.clock.now - save["at"], 6))

    def _commit(self, save: dict[str, Any]) -> None:
        save["id"] = f"N{len(self.kept) + 1}"
        self.kept.append((save["id"], save["text"]))
        self.counted["commits"] += 1
        self.log("commit", save=save["number"], text=save["text"], note=save["id"], latency=round(self.clock.now - save["at"], 6))

    def _show(self, save: dict[str, Any], label: str) -> None:
        self.status = label.format(id=save["id"])
        state = next((state for start, state in SHOWN if label.startswith(start)), "")
        if state == "confirmed":
            self.rows = list(self.kept)
        if state:
            self._state(save, state)

    def _check(self) -> None:
        """Ask the app again. It reads the list and never saves."""
        self.log("checked")
        self.rows = list(self.kept)
        if self.saves:
            save = self.saves[-1]
            settled = save["reply"].settled
            self._show(save, "Saved {id}" if save["id"] else "Not saved" if settled is not None and self.clock.now >= save["at"] + settled else "No answer")

    def _press(self, name: str, by: str) -> None:
        self.log("press", control=self.id(name), by=by)
        if name == "Add note":
            self._save()
        elif name == "Check list":
            self._check()
        elif name == "Ready":
            self.ready = not self.ready
            self.counted["toggles"] += 1
            self.log("toggle", ready=self.ready)
        elif name == "Send":
            self.sent += 1
            self.counted["sends"] += 1
            self.log("send")

    # What a person does
    def hit(self, x: float, y: float) -> str:
        return next((name for name, (a, b, w, h) in BOXES.items() if a <= x < a + w and b <= y < b + h), "")

    def _place(self, x: float) -> int:
        return max(0, min(len(self.note), round((x - BOXES["Note"][0]) / CHAR)))

    def _select(self, anchor: int, caret: int) -> None:
        before, self.range = self.range, (anchor, caret)
        if before != self.range:
            self.log("select", before=list(before), after=list(self.range))

    def _edit(self, start: int, end: int, text: str) -> None:
        note, held = self.note, self.range
        self.note = note[:start] + text + note[end:]
        self.range = (start + len(text),) * 2
        self.log("edit", before=note, after=self.note, range_before=list(held), range_after=list(self.range))

    def click(self, x: float, y: float) -> None:
        name = self.hit(x, y)
        if name in STOPS:
            self._focus(name, "input")
        if name == "Note":
            self._select(self._place(x), self._place(x))
        elif name:
            self._press(name, "click")

    def drag(self, x: float, y: float, x2: float, y2: float) -> None:
        if self.hit(x, y) == self.hit(x2, y2) == "Note":
            self._focus("Note", "input")
            self._select(self._place(x), self._place(x2))

    def scroll(self, x: float, y: float, dy: int) -> None:
        if self.hit(x, y) == "Notes":
            before, self.top = self.top, max(0, min(self.top - dy, len(self.rows) - ROWS))
            self.log("scroll", before=before, after=self.top)

    def type(self, character: str) -> None:
        if self.focus == "Note":
            self._edit(min(self.range), max(self.range), character)
        elif character == " " and self.focus:
            self._press(self.focus, "key")

    def key(self, combo: tuple[str, ...]) -> None:
        (*held, main), (anchor, caret), size = combo, self.range, len(self.note)
        if main == "tab":
            at = STOPS.index(self.focus) if self.focus else -1 if not held else 0
            self._focus(STOPS[(at + (-1 if held else 1)) % len(STOPS)], "input")
        elif self.focus != "Note":
            if main in {"enter", "space"} and self.focus:
                self._press(self.focus, "key")
        elif main == "enter":
            self._press("Add note", "key")
        elif combo == ("ctrl", "a"):
            self._select(0, size)
        elif main in {"left", "right", "home", "end"}:
            to = {"left": max(0, caret - 1), "right": min(size, caret + 1), "home": 0, "end": size}[main]
            self._select(anchor if "shift" in held else to, to)
        elif main in {"backspace", "delete"}:
            start, end = sorted(self.range)
            if start == end:
                start, end = (max(0, start - 1), end) if main == "backspace" else (start, min(size, end + 1))
            self._edit(start, end, "")


KEYS = frozenset({("ctrl", "a"), ("tab",), ("shift", "tab"), ("enter",), ("space",), ("backspace",), ("delete",),
                  *((name,) for name in ("left", "right", "home", "end")), *(("shift", name) for name in ("left", "right", "home", "end"))})


class DelayedFormDriver(cu.MockDriver):
    """The form as a desktop with one window, for the ordinary Computer Use runtime."""

    name = "delayed form"

    def __init__(self, form: NotesForm, faults: tuple[Fault, ...] = (), told: Callable[[dict[str, Any]], None] = lambda record: None) -> None:
        super().__init__(width=SIZE[0], height=SIZE[1], dpi=96, second_monitor=False)
        self.form, self.faults, self.told = form, faults, told
        self.focused, self.seen = TITLE, Counter()
        self._windows = [{"id": "1", "title": TITLE, "active": True}]

    def _control(self, name: str) -> dict[str, Any]:
        if not name:
            return {}
        left, top, width, height = BOXES[name]
        return {"id": self.form.id(name), "name": self.form.status if name == "Status" else name, "role": ROLES.get(name, "button"),
                "bounds": (left, top, left + width, top + height)}

    def control_at(self, x: int, y: int) -> dict[str, Any]:
        return self._control(self.form.hit(x, y)) or super().control_at(x, y)

    def focused_control(self) -> dict[str, Any]:
        return self._control(self.form.focus)

    def capture(self, monitor_id: int | None = None, region: tuple[int, int, int, int] | None = None) -> cu.Frame:
        """One flat color for each thing on the form. It shows that something changed, and no model could read it."""
        view = self.form.view()
        parts = {"Note": [view["note"], view["range"]], "Status": view["status"], "Ready": view["ready"], "Send": view["sent"], "Notes": [view["rows"], view["more"]]}
        picture = np.full((SIZE[1], SIZE[0], 3), 240, dtype=np.uint8)
        for name, (left, top, width, height) in BOXES.items():
            color = hashlib.sha256(repr((name, parts.get(name), view["focus"] == name)).encode()).digest()[:3]
            picture[top:top + height, left:left + width] = tuple(color)
        if region is not None:
            left, top, width, height = region
            picture = picture[top:top + height, left:left + width]
        return cu._frame(self._monitor(monitor_id), picture.tobytes(), region)

    def key(self, combo: tuple[str, ...], gate: cu.ActionGate, token: int) -> None:
        if tuple(combo) not in KEYS:
            raise cu.ComputerUseError("That shortcut is not available in this app.")
        super().key(combo, gate, token)

    def _commit(self, gate: cu.ActionGate, token: int, record: dict[str, Any]) -> None:
        kind = record["action"]
        if kind not in {"click", "drag", "scroll", "type", "key"} or kind == "click" and (record["button"], record["count"]) != ("left", 1):
            raise cu.ComputerUseError("That input is not available in this app.")
        what = {"key": lambda: "+".join(record["keys"]), "click": lambda: self.form.hit(record["x"], record["y"])}.get(kind, str)()
        name = f"{kind} {what}".strip()
        self.seen[name] += 1
        for fault in self.faults:
            if (fault.on, fault.nth) == (name, self.seen[name]):
                self.form.fault(fault.act)

        def deliver() -> None:
            self.form.clock.advance(BATCH_SECONDS)
            self.form.counted["inputs"] += 1
            self.told(record)
            self.actions.append(record)
            self.delivered += 1
            {"click": lambda: self.form.click(record["x"], record["y"]), "drag": lambda: self.form.drag(*(record[part] for part in ("x", "y", "x2", "y2"))),
             "scroll": lambda: self.form.scroll(record["x"], record["y"], record["dy"]), "type": lambda: self.form.type(record["text"]),
             "key": lambda: self.form.key(tuple(record["keys"]))}[kind]()

        gate.run(token, deliver)
