"""Computer Use runtime: capture, coordinate mapping, and desktop input.

DaveLLM owns this module. It registers nothing and reads only the driver
selection the host passes in. Windows uses ctypes (GDI capture, SendInput,
per-monitor DPI awareness). Tests and CI use the mock driver. Other hosts
get an unavailable driver that reports capability and never raises into
the router.
"""
from __future__ import annotations

import base64
import json
import os
import re
import struct
import sys
import threading
import time
import zlib
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence

import numpy as np

VISION_MAX_EDGE = 1280
TYPE_MAX_CHARS = 2000
WAIT_MAX_SECONDS = 10.0
WINDOW_LIST_LIMIT = 40
COMPUTER_TOOL_FAILURE = "Computer Use action failed"
STOPPED_MESSAGE = "Computer Use stopped"
UNAVAILABLE_DEFAULT = "Desktop control is not available on this host"
OBSERVE_TOOLS = (
    "computer.screenshot",
    "computer.windows",
    "computer.active_window",
    "computer.wait",
)
ACTION_TOOLS = (
    "computer.move",
    "computer.click",
    "computer.drag",
    "computer.scroll",
    "computer.type",
    "computer.key",
    "computer.focus",
)
ALL_COMPUTER_TOOLS = OBSERVE_TOOLS + ACTION_TOOLS
HIGH_RISK_INTENTS = frozenset({
    "send", "submit", "delete", "close", "admin", "checkout", "post", "confirm",
})
ROUTINE_INTENTS = frozenset({"routine", "navigate", "read", "focus", ""})
RISKY_WORDS = re.compile(
    r"\b(send|submit|delete|remove|trash|discard|close|quit|post|publish|share|buy|pay|purchase|order|"
    r"checkout|confirm|accept|agree|allow|install|uninstall|format|erase|reset|sign|transfer|approve)\b", re.I)
# The only hotkeys that run without approval. Every other combination asks, so a combination nobody
# thought of asks too. Compared as sets after normalize_combo, so the order of modifiers is free.
SAFE_COMBOS = frozenset(frozenset(combo) for combo in (
    ("tab",), ("shift", "tab"), ("escape",),
    ("left",), ("right",), ("up",), ("down",), ("home",), ("end",), ("pageup",), ("pagedown",),
    ("shift", "left"), ("shift", "right"), ("shift", "up"), ("shift", "down"),
    ("ctrl", "a"), ("ctrl", "f"), ("win", "a"), ("win", "f"),
))
# Kinds of control the operating system itself reports under the pointer. A click on one of these
# places a caret or opens a list. Buttons, links and anything unknown ask first.
SAFE_CLICK_ROLES = frozenset({"text", "menu", "disclosure", "scrollbar"})
SETTLE_SECONDS = 0.15
CHANGED_PATCH_HALF = 24
CHANGED_PATCH_FRACTION = 0.25
SCREEN_CHANGED = ("The screen changed at that spot after the screenshot, so nothing was done. "
                  "Read the new screenshot and decide again.")
WINDOW_CHANGED = ("The window that was in front is no longer available, so nothing was done. "
                  "Read the new screenshot and decide again.")
WRONG_RUN = "Desktop tools only work inside a Live run"
AUTO_WITHDRAWN = "The control at that spot is no longer one that runs without approval, so nothing was done."
COORDINATE_SPACES = ("scaled", "normalized", "permille", "screen")
KEY_ALIASES = {
    "control": "ctrl",
    "ctl": "ctrl",
    "cmd": "win",
    "command": "win",
    "windows": "win",
    "super": "win",
    "option": "alt",
    "return": "enter",
    "esc": "escape",
    "del": "delete",
    "opt": "alt",
    "meta": "win",
    "page_up": "pageup", "page up": "pageup", "pgup": "pageup",
    "page_down": "pagedown", "page down": "pagedown", "pgdn": "pagedown",
    "arrowleft": "left", "arrowright": "right", "arrowup": "up", "arrowdown": "down",
    " ": "space",
}
MODIFIERS = frozenset({"ctrl", "shift", "alt", "win"})


class ComputerUseError(Exception):
    """A fixed, path-free message that may reach the model or the UI."""


class StoppedError(ComputerUseError):
    def __init__(self) -> None:
        super().__init__(STOPPED_MESSAGE)


@dataclass(frozen=True)
class MonitorInfo:
    id: int
    name: str
    origin_x: int
    origin_y: int
    width: int
    height: int
    dpi: int
    scale: float
    primary: bool


@dataclass
class Frame:
    monitor: MonitorInfo
    physical_width: int
    physical_height: int
    scaled_width: int
    scaled_height: int
    png: bytes
    captured_at: float
    rgb: bytes = b""

    @property
    def scale_x(self) -> float:
        return self.scaled_width / self.physical_width if self.physical_width else 1.0

    @property
    def scale_y(self) -> float:
        return self.scaled_height / self.physical_height if self.physical_height else 1.0

    def metadata(self) -> dict[str, Any]:
        return {
            "monitor": self.monitor.id,
            "monitor_name": self.monitor.name,
            "origin_x": self.monitor.origin_x,
            "origin_y": self.monitor.origin_y,
            "physical_width": self.physical_width,
            "physical_height": self.physical_height,
            "scaled_width": self.scaled_width,
            "scaled_height": self.scaled_height,
            "dpi": self.monitor.dpi,
            "scale": self.monitor.scale,
            "primary": self.monitor.primary,
            "captured_at": self.captured_at,
        }


@dataclass
class ActionRecord:
    name: str
    arguments: dict[str, Any]
    screen_x: int | None = None
    screen_y: int | None = None
    screen_x2: int | None = None
    screen_y2: int | None = None
    window: str = ""
    result: str = ""
    consequential: bool = False
    preview: str = ""


class ActionGate:
    """Stop latch. After stop(), every later check fails and no input may run."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stopped = False
        self._generation = 0
        self._changed = threading.Event()

    @property
    def stopped(self) -> bool:
        with self._lock:
            return self._stopped

    def token(self) -> int:
        with self._lock:
            if self._stopped:
                raise StoppedError()
            return self._generation

    def check(self, token: int) -> None:
        with self._lock:
            if self._stopped or token != self._generation:
                raise StoppedError()

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            self._generation += 1
            self._changed.set()

    def reset(self) -> None:
        with self._lock:
            self._stopped = False
            self._generation += 1
            self._changed.clear()

    def wait(self, seconds: float, token: int) -> None:
        deadline = time.monotonic() + max(0.0, seconds)
        while True:
            self.check(token)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            self._changed.wait(timeout=min(0.05, remaining))


def encode_png(rgb: bytes, width: int, height: int) -> bytes:
    if width < 1 or height < 1 or len(rgb) != width * height * 3:
        raise ComputerUseError("Screenshot buffer is invalid")

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + rgb[row * width * 3:(row + 1) * width * 3] for row in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


def scale_rgb(rgb: bytes, width: int, height: int, max_edge: int = VISION_MAX_EDGE) -> tuple[bytes, int, int]:
    if width < 1 or height < 1:
        raise ComputerUseError("Screenshot size is invalid")
    longest = max(width, height)
    if longest <= max_edge:
        return rgb, width, height
    scale = max_edge / longest
    new_w = max(1, int(round(width * scale)))
    new_h = max(1, int(round(height * scale)))
    array = np.frombuffer(rgb, dtype=np.uint8).reshape(height, width, 3)
    ys = np.linspace(0, height - 1, new_h).astype(np.int32)
    xs = np.linspace(0, width - 1, new_w).astype(np.int32)
    scaled = array[ys][:, xs]
    return scaled.tobytes(), new_w, new_h


def clamp_int(value: float, low: int, high: int) -> int:
    if high < low:
        return low
    return int(max(low, min(high, round(value))))


def map_point(
    x: float,
    y: float,
    frame: Frame,
    space: str = "scaled",
) -> tuple[int, int]:
    """Map model coordinates onto physical virtual-desktop pixels and clamp."""
    space = (space or "scaled").strip().lower()
    monitor = frame.monitor
    if space == "normalized":
        px = monitor.origin_x + float(x) * max(0, frame.physical_width - 1)
        py = monitor.origin_y + float(y) * max(0, frame.physical_height - 1)
    elif space == "permille":
        px = monitor.origin_x + float(x) / 1000 * max(0, frame.physical_width - 1)
        py = monitor.origin_y + float(y) / 1000 * max(0, frame.physical_height - 1)
    elif space == "screen":
        px = float(x)
        py = float(y)
    else:
        # scaled: pixels of the vision frame the model saw
        px = monitor.origin_x + float(x) * frame.physical_width / max(1, frame.scaled_width)
        py = monitor.origin_y + float(y) * frame.physical_height / max(1, frame.scaled_height)
    left = monitor.origin_x
    top = monitor.origin_y
    right = monitor.origin_x + max(0, frame.physical_width - 1)
    bottom = monitor.origin_y + max(0, frame.physical_height - 1)
    return clamp_int(px, left, right), clamp_int(py, top, bottom)


def frame_point(screen_x: int, screen_y: int, frame: Frame) -> tuple[int, int]:
    """Physical screen pixel back to scaled-frame pixel, for the UI reticle."""
    local_x = screen_x - frame.monitor.origin_x
    local_y = screen_y - frame.monitor.origin_y
    fx = local_x * frame.scaled_width / max(1, frame.physical_width)
    fy = local_y * frame.scaled_height / max(1, frame.physical_height)
    return clamp_int(fx, 0, max(0, frame.scaled_width - 1)), clamp_int(fy, 0, max(0, frame.scaled_height - 1))


def normalize_combo(keys: str | Sequence[str]) -> tuple[str, ...]:
    if isinstance(keys, str):
        text = keys.strip() or keys
        if text in {"+", "-", " "}:
            parts = [text]
        elif text.endswith("++"):
            parts = [*text[:-2].split("+"), "+"]
        elif "+" in text:
            parts = text.split("+")
        elif "-" in text and KEY_ALIASES.get(text.split("-")[0].strip().lower(), text.split("-")[0].strip().lower()) in MODIFIERS:
            head, _, tail = text.rpartition("-")
            parts = [*head.rstrip("-").split("-"), tail or "-"]
        else:
            parts = [text]
    else:
        parts = [str(part) for part in keys]
    normalized = []
    for part in parts:
        token = part.strip().lower() or (" " if part else "")
        token = KEY_ALIASES.get(token, token)
        if token:
            normalized.append(token)
    return tuple(normalized)


def combo_label(combo: Sequence[str], meta: str = "win") -> str:
    return "+".join(meta if part == "win" else part for part in combo)


def typed_units(text: str) -> list[str]:
    """Split text into characters and the named keys Enter and Tab; refuse other control characters."""
    units: list[str] = []
    for character in text.replace("\r\n", "\n").replace("\r", "\n"):
        if character == "\n":
            units.append("enter")
        elif character == "\t":
            units.append("tab")
        elif ord(character) < 32 or 127 <= ord(character) < 160 or 0xD800 <= ord(character) <= 0xDFFF:
            raise ComputerUseError("Typed text holds a control character")
        else:
            units.append(character)
    return units


def classify_action(
    name: str, arguments: Mapping[str, Any] | None, element: Mapping[str, Any] | None = None,
    meta: str = "win",
) -> dict[str, Any]:
    """Say whether an action must be approved, and describe it in one line.

    `element` is what the operating system reports at the click point, or as focused for typing.
    The model's own `intent` and `target` can only add a reason to ask; they never remove one.
    """
    args = dict(arguments or {})
    intent = str(args.get("intent") or "routine").strip().lower()
    target = str(args.get("target") or "").strip()
    role = str((element or {}).get("role") or "")
    label = str((element or {}).get("label") or "").strip()
    combo = normalize_combo(args.get("keys") or args.get("key") or "") if name == "computer.key" else ()
    reasons: list[str] = []
    if intent not in ROUTINE_INTENTS:
        reasons.append(f"intent {intent[:40]}")
    if name in ACTION_TOOLS and (RISKY_WORDS.search(target) or RISKY_WORDS.search(label)):
        reasons.append("the target sounds consequential")
    if name == "computer.key" and frozenset(combo) not in SAFE_COMBOS:
        reasons.append("hotkey " + combo_label(combo, meta))
    if name == "computer.type":
        text = str(args.get("text") or "")
        if args.get("submit") is True:
            reasons.append("submit after typing")
        if any(ord(character) < 32 for character in text):
            reasons.append("the text presses Enter or Tab")
        if role != "text":
            reasons.append("no text field is confirmed as focused")
    if name == "computer.click":
        if str(args.get("button") or "left") != "left":
            reasons.append("right click")
        if role not in SAFE_CLICK_ROLES:
            reasons.append(f"it is a {role}" if role else "the control at this spot is not confirmed as safe")
    if name == "computer.drag":
        reasons.append("drag")
    if name not in ALL_COMPUTER_TOOLS:
        reasons.append("unknown action")
    preview_bits = [name]
    if role or label:
        preview_bits.append("on " + " ".join(bit for bit in (role, repr(label[:80]) if label else "") if bit))
    if target:
        preview_bits.append(f"(the model calls it {target[:80]!r})")
    if name in {"computer.click", "computer.move", "computer.scroll"} and "x" in args and "y" in args:
        preview_bits.append(f"at ({args.get('x')}, {args.get('y')})")
    if name == "computer.drag":
        preview_bits.append(
            f"from ({args.get('x')}, {args.get('y')}) to ({args.get('x2')}, {args.get('y2')})"
        )
    if name == "computer.type":
        text = str(args.get("text") or "")
        preview_bits.append(f"text {text!r}" + (" then Enter" if args.get("submit") is True else ""))
    if name == "computer.key":
        preview_bits.append("keys " + combo_label(combo, meta))
    if name == "computer.focus":
        preview_bits.append(f"window {args.get('title') or args.get('id') or ''}".strip())
    preview = " ".join(bit for bit in preview_bits if bit)
    consequential = bool(reasons)
    if consequential:
        preview = "Approval required: " + preview + f" ({', '.join(reasons)})"
    return {
        "consequential": consequential,
        "intent": intent or "routine",
        "preview": preview,
        "reasons": reasons,
    }


def encode_result(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class ComputerDriver:
    name = "base"
    meta_key = "win"  # what the operator's keyboard calls the key named "win" here
    settle_seconds = SETTLE_SECONDS

    def element_at(self, x: int, y: int) -> dict[str, Any] | None:
        """The control the operating system reports at a point: {"role", "label"}, or None if unknown."""
        return None

    def focused_element(self) -> dict[str, Any] | None:
        """The control that would receive typing, in the same shape, or None if unknown."""
        return None

    def stop_key_down(self) -> bool:
        """Whether Escape is held on this computer's keyboard. Holding it stops a run from any app."""
        return False

    def request_permissions(self) -> dict[str, Any]:
        """Ask the operating system to show its permission prompts, where it has any."""
        return self.capability()

    def capability(self) -> dict[str, Any]:
        raise NotImplementedError

    def monitors(self) -> list[MonitorInfo]:
        raise NotImplementedError

    def capture(self, monitor_id: int | None = None) -> Frame:
        raise NotImplementedError

    def move(self, x: int, y: int, gate: ActionGate, token: int) -> None:
        raise NotImplementedError

    def click(self, x: int, y: int, button: str, count: int, gate: ActionGate, token: int) -> None:
        raise NotImplementedError

    def drag(self, x: int, y: int, x2: int, y2: int, gate: ActionGate, token: int) -> None:
        raise NotImplementedError

    def scroll(self, x: int, y: int, dx: int, dy: int, gate: ActionGate, token: int) -> None:
        raise NotImplementedError

    def type_text(self, text: str, gate: ActionGate, token: int) -> None:
        raise NotImplementedError

    def key(self, combo: tuple[str, ...], gate: ActionGate, token: int) -> None:
        raise NotImplementedError

    def windows(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    def active_window(self) -> dict[str, Any]:
        raise NotImplementedError

    def focus(self, title: str | None, window_id: str | None, gate: ActionGate, token: int) -> dict[str, Any]:
        raise NotImplementedError


class UnavailableDriver(ComputerDriver):
    name = "unavailable"

    def __init__(self, reason: str = UNAVAILABLE_DEFAULT) -> None:
        self.reason = reason

    def capability(self) -> dict[str, Any]:
        return {
            "available": False,
            "driver": self.name,
            "platform": sys.platform,
            "reason": self.reason,
            "dpi_aware": False,
            "monitors": [],
        }

    def _fail(self) -> None:
        raise ComputerUseError(self.reason)

    def monitors(self) -> list[MonitorInfo]:
        return []

    def capture(self, monitor_id: int | None = None) -> Frame:
        self._fail()
        raise AssertionError

    def move(self, x: int, y: int, gate: ActionGate, token: int) -> None:
        self._fail()

    def click(self, x: int, y: int, button: str, count: int, gate: ActionGate, token: int) -> None:
        self._fail()

    def drag(self, x: int, y: int, x2: int, y2: int, gate: ActionGate, token: int) -> None:
        self._fail()

    def scroll(self, x: int, y: int, dx: int, dy: int, gate: ActionGate, token: int) -> None:
        self._fail()

    def type_text(self, text: str, gate: ActionGate, token: int) -> None:
        self._fail()

    def key(self, combo: tuple[str, ...], gate: ActionGate, token: int) -> None:
        self._fail()

    def windows(self) -> list[dict[str, Any]]:
        self._fail()
        raise AssertionError

    def active_window(self) -> dict[str, Any]:
        self._fail()
        raise AssertionError

    def focus(self, title: str | None, window_id: str | None, gate: ActionGate, token: int) -> dict[str, Any]:
        self._fail()
        raise AssertionError


def _solid_rgb(width: int, height: int, color: tuple[int, int, int], mark: tuple[int, int] | None = None) -> bytes:
    array = np.zeros((height, width, 3), dtype=np.uint8)
    array[:, :] = color
    if mark is not None:
        mx, my = mark
        x0, x1 = max(0, mx - 4), min(width, mx + 5)
        y0, y1 = max(0, my - 4), min(height, my + 5)
        array[y0:y1, x0:x1] = (240, 186, 62)
    return array.tobytes()


class MockDriver(ComputerDriver):
    """Headless desktop used by tests and CI. Records every committed action."""

    name = "mock"
    settle_seconds = 0.0

    def __init__(
        self,
        *,
        width: int = 1920,
        height: int = 1080,
        dpi: int = 144,
        second_monitor: bool = True,
    ) -> None:
        scale = dpi / 96.0
        self._monitors = [
            MonitorInfo(0, "Primary", 0, 0, width, height, dpi, scale, True),
        ]
        if second_monitor:
            self._monitors.append(
                MonitorInfo(1, "Secondary", width, 0, 1280, 720, 96, 1.0, False)
            )
        self.cursor = (0, 0)
        self.actions: list[dict[str, Any]] = []
        self.typed = ""
        self.focused = "DaveLLM Mock Window"
        self._windows = [
            {"id": "1", "title": "DaveLLM Mock Window", "active": True},
            {"id": "2", "title": "Notes", "active": False},
        ]
        self.element: dict[str, Any] | None = None
        self.focus_element: dict[str, Any] | None = None
        self.color = (12, 18, 28)
        self.stop_key = False
        self.hold: threading.Event | None = None
        self.entered: threading.Event | None = None
        self._lock = threading.Lock()

    def capability(self) -> dict[str, Any]:
        return {
            "available": True,
            "driver": self.name,
            "platform": sys.platform,
            "reason": "",
            "dpi_aware": True,
            "monitors": [monitor.__dict__ for monitor in self._monitors],
        }

    def element_at(self, x: int, y: int) -> dict[str, Any] | None:
        return self.element

    def stop_key_down(self) -> bool:
        return self.stop_key

    def focused_element(self) -> dict[str, Any] | None:
        return self.focus_element

    def monitors(self) -> list[MonitorInfo]:
        return list(self._monitors)

    def _monitor(self, monitor_id: int | None) -> MonitorInfo:
        if monitor_id is None:
            return self._monitors[0]
        for monitor in self._monitors:
            if monitor.id == monitor_id:
                return monitor
        raise ComputerUseError("Monitor is not available")

    def capture(self, monitor_id: int | None = None) -> Frame:
        monitor = self._monitor(monitor_id)
        local = (self.cursor[0] - monitor.origin_x, self.cursor[1] - monitor.origin_y)
        mark = local if 0 <= local[0] < monitor.width and 0 <= local[1] < monitor.height else None
        rgb = _solid_rgb(monitor.width, monitor.height, self.color, mark)
        scaled, sw, sh = scale_rgb(rgb, monitor.width, monitor.height)
        return Frame(
            monitor=monitor,
            physical_width=monitor.width,
            physical_height=monitor.height,
            scaled_width=sw,
            scaled_height=sh,
            png=encode_png(scaled, sw, sh),
            captured_at=time.time(),
            rgb=scaled,
        )

    def _commit(self, gate: ActionGate, token: int, record: dict[str, Any]) -> None:
        if self.entered is not None:
            self.entered.set()
        if self.hold is not None:
            while not self.hold.wait(0.05):
                gate.check(token)
        gate.check(token)
        with self._lock:
            gate.check(token)
            self.actions.append(record)

    def move(self, x: int, y: int, gate: ActionGate, token: int) -> None:
        self._commit(gate, token, {"action": "move", "x": x, "y": y})
        self.cursor = (x, y)

    def click(self, x: int, y: int, button: str, count: int, gate: ActionGate, token: int) -> None:
        self._commit(gate, token, {"action": "click", "x": x, "y": y, "button": button, "count": count})
        self.cursor = (x, y)

    def drag(self, x: int, y: int, x2: int, y2: int, gate: ActionGate, token: int) -> None:
        self._commit(gate, token, {"action": "drag", "x": x, "y": y, "x2": x2, "y2": y2})
        self.cursor = (x2, y2)

    def scroll(self, x: int, y: int, dx: int, dy: int, gate: ActionGate, token: int) -> None:
        self._commit(gate, token, {"action": "scroll", "x": x, "y": y, "dx": dx, "dy": dy})
        self.cursor = (x, y)

    def type_text(self, text: str, gate: ActionGate, token: int) -> None:
        for unit in typed_units(text):
            self._commit(gate, token, {"action": "type", "text": unit})
            self.typed += {"enter": "\n", "tab": "\t"}.get(unit, unit)

    def key(self, combo: tuple[str, ...], gate: ActionGate, token: int) -> None:
        self._commit(gate, token, {"action": "key", "keys": list(combo)})

    def windows(self) -> list[dict[str, Any]]:
        return [dict(item, active=item["title"] == self.focused) for item in self._windows]

    def active_window(self) -> dict[str, Any]:
        for item in self.windows():
            if item["active"]:
                return item
        return {"id": "", "title": "", "active": False}

    def focus(self, title: str | None, window_id: str | None, gate: ActionGate, token: int) -> dict[str, Any]:
        match = None
        for item in self._windows:
            if window_id and item["id"] == str(window_id):
                match = item
                break
            if title and title.lower() in item["title"].lower():
                match = item
                break
        if match is None:
            raise ComputerUseError("Window was not found")
        self._commit(gate, token, {"action": "focus", "id": match["id"], "title": match["title"]})
        self.focused = match["title"]
        return {"id": match["id"], "title": match["title"], "active": True}


def _enable_windows_dpi_awareness() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes
    user32 = ctypes.windll.user32
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return True
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return True
    except Exception:
        pass
    try:
        return bool(user32.SetProcessDPIAware())
    except Exception:
        return False


class WindowsDriver(ComputerDriver):
    """Native Win32 capture and input. Coordinates are physical pixels."""

    name = "windows"

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise ComputerUseError("Windows desktop control is only available on Windows")
        import ctypes
        from ctypes import wintypes

        self._ctypes = ctypes
        self._wintypes = wintypes
        self.dpi_aware = _enable_windows_dpi_awareness()
        self._define_structs()
        # Own library handles: signatures set here never change what other code in the process sees.
        self.user32 = ctypes.WinDLL("user32")
        self.gdi32 = ctypes.WinDLL("gdi32")
        self._declare_signatures()

    def _declare_signatures(self) -> None:
        """Handles are pointers. Without these, 64-bit Windows passes them as 32-bit integers."""
        c, handle = self._ctypes, self._ctypes.c_void_p
        for library, name, result, arguments in (
            (self.user32, "GetDC", handle, [handle]),
            (self.user32, "ReleaseDC", c.c_int, [handle, handle]),
            (self.user32, "GetForegroundWindow", handle, []),
            (self.user32, "SetForegroundWindow", c.c_int, [handle]),
            (self.user32, "BringWindowToTop", c.c_int, [handle]),
            (self.user32, "ShowWindow", c.c_int, [handle, c.c_int]),
            (self.user32, "IsWindow", c.c_int, [handle]),
            (self.user32, "IsIconic", c.c_int, [handle]),
            (self.user32, "IsWindowVisible", c.c_int, [handle]),
            (self.user32, "GetWindowTextLengthW", c.c_int, [handle]),
            (self.user32, "GetWindowTextW", c.c_int, [handle, c.c_wchar_p, c.c_int]),
            (self.user32, "GetMonitorInfoW", c.c_int, [handle, handle]),
            (self.user32, "GetWindowThreadProcessId", c.c_uint, [handle, handle]),
            (self.user32, "GetKeyboardLayout", handle, [c.c_uint]),
            (self.user32, "VkKeyScanExW", c.c_short, [c.c_wchar, handle]),
            (self.user32, "GetAsyncKeyState", c.c_short, [c.c_int]),
            (self.user32, "SendInput", c.c_uint, [c.c_uint, handle, c.c_int]),
            (self.gdi32, "CreateCompatibleDC", handle, [handle]),
            (self.gdi32, "CreateCompatibleBitmap", handle, [handle, c.c_int, c.c_int]),
            (self.gdi32, "SelectObject", handle, [handle, handle]),
            (self.gdi32, "DeleteObject", c.c_int, [handle]),
            (self.gdi32, "DeleteDC", c.c_int, [handle]),
            (self.gdi32, "BitBlt", c.c_int, [handle, c.c_int, c.c_int, c.c_int, c.c_int, handle, c.c_int, c.c_int, c.c_uint]),
            (self.gdi32, "GetDIBits", c.c_int, [handle, handle, c.c_uint, c.c_uint, handle, handle, c.c_uint]),
        ):
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments

    def _define_structs(self) -> None:
        ctypes = self._ctypes
        wintypes = self._wintypes

        class RECT(ctypes.Structure):
            _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                        ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

        class MONITORINFOEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", RECT),
                ("rcWork", RECT),
                ("dwFlags", wintypes.DWORD),
                ("szDevice", wintypes.WCHAR * 32),
            ]

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t),
            ]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

        class INPUTUNION(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", wintypes.DWORD), ("union", INPUTUNION)]

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        class BITMAPINFO(ctypes.Structure):
            _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

        self.RECT = RECT
        self.MONITORINFOEXW = MONITORINFOEXW
        self.INPUT = INPUT
        self.BITMAPINFO = BITMAPINFO
        self.BITMAPINFOHEADER = BITMAPINFOHEADER

    def capability(self) -> dict[str, Any]:
        try:
            monitors = [monitor.__dict__ for monitor in self.monitors()]
            available = bool(monitors)
            reason = "" if available else "No monitors were reported"
        except Exception:
            monitors = []
            available = False
            reason = "Windows desktop control could not read the display"
        return {
            "available": available,
            "driver": self.name,
            "platform": sys.platform,
            "reason": reason,
            "dpi_aware": bool(self.dpi_aware),
            "monitors": monitors,
        }

    def monitors(self) -> list[MonitorInfo]:
        ctypes = self._ctypes
        monitors: list[MonitorInfo] = []

        def callback(handle, _hdc, _rect, _data):
            info = self.MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(self.MONITORINFOEXW)
            if not self.user32.GetMonitorInfoW(handle, ctypes.byref(info)):
                return 1
            dpi = 96
            try:
                dpi_x = ctypes.c_uint()
                dpi_y = ctypes.c_uint()
                ctypes.windll.shcore.GetDpiForMonitor(ctypes.c_void_p(handle), 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y))
                dpi = int(dpi_x.value or 96)
            except Exception:
                dpi = int(self.user32.GetDpiForSystem()) if hasattr(self.user32, "GetDpiForSystem") else 96
            rect = info.rcMonitor
            monitors.append(MonitorInfo(
                id=len(monitors),
                name=str(info.szDevice),
                origin_x=int(rect.left),
                origin_y=int(rect.top),
                width=int(rect.right - rect.left),
                height=int(rect.bottom - rect.top),
                dpi=dpi,
                scale=dpi / 96.0,
                primary=bool(info.dwFlags & 1),
            ))
            return 1

        enum_proc = ctypes.WINFUNCTYPE(
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(self.RECT), ctypes.c_void_p
        )(callback)
        self.user32.EnumDisplayMonitors(0, 0, enum_proc, 0)
        if not monitors:
            width = int(self.user32.GetSystemMetrics(0))
            height = int(self.user32.GetSystemMetrics(1))
            monitors.append(MonitorInfo(0, "Primary", 0, 0, width, height, 96, 1.0, True))
        return monitors

    def _monitor(self, monitor_id: int | None) -> MonitorInfo:
        monitors = self.monitors()
        if monitor_id is None:
            for monitor in monitors:
                if monitor.primary:
                    return monitor
            return monitors[0]
        for monitor in monitors:
            if monitor.id == monitor_id:
                return monitor
        raise ComputerUseError("Monitor is not available")

    def capture(self, monitor_id: int | None = None) -> Frame:
        ctypes = self._ctypes
        monitor = self._monitor(monitor_id)
        width, height = monitor.width, monitor.height
        hdc_screen = self.user32.GetDC(0)
        hdc_mem = self.gdi32.CreateCompatibleDC(hdc_screen)
        bitmap = self.gdi32.CreateCompatibleBitmap(hdc_screen, width, height)
        previous = self.gdi32.SelectObject(hdc_mem, bitmap)
        try:
            self.gdi32.BitBlt(hdc_mem, 0, 0, width, height, hdc_screen, monitor.origin_x, monitor.origin_y, 0x00CC0020)
            info = self.BITMAPINFO()
            info.bmiHeader.biSize = ctypes.sizeof(self.BITMAPINFOHEADER)
            info.bmiHeader.biWidth = width
            info.bmiHeader.biHeight = -height
            info.bmiHeader.biPlanes = 1
            info.bmiHeader.biBitCount = 32
            info.bmiHeader.biCompression = 0
            buf = (ctypes.c_char * (width * height * 4))()
            got = self.gdi32.GetDIBits(hdc_mem, bitmap, 0, height, buf, ctypes.byref(info), 0)
            if got != height:
                raise ComputerUseError("Screenshot capture failed")
            bgra = np.frombuffer(buf, dtype=np.uint8).reshape(height, width, 4)
            rgb = bgra[:, :, 2::-1].tobytes()
        finally:
            self.gdi32.SelectObject(hdc_mem, previous)
            self.gdi32.DeleteObject(bitmap)
            self.gdi32.DeleteDC(hdc_mem)
            self.user32.ReleaseDC(0, hdc_screen)
        scaled, sw, sh = scale_rgb(rgb, width, height)
        return Frame(
            monitor=monitor,
            physical_width=width,
            physical_height=height,
            scaled_width=sw,
            scaled_height=sh,
            png=encode_png(scaled, sw, sh),
            captured_at=time.time(),
            rgb=scaled,
        )

    def stop_key_down(self) -> bool:
        return bool(self.user32.GetAsyncKeyState(0x1B) & 0x8000)

    def _virtual_screen(self) -> tuple[int, int, int, int]:
        return (
            int(self.user32.GetSystemMetrics(76)),
            int(self.user32.GetSystemMetrics(77)),
            int(self.user32.GetSystemMetrics(78)),
            int(self.user32.GetSystemMetrics(79)),
        )

    def _absolute(self, x: int, y: int) -> tuple[int, int]:
        left, top, width, height = self._virtual_screen()
        nx = int(round((x - left) * 65535 / max(1, width - 1)))
        ny = int(round((y - top) * 65535 / max(1, height - 1)))
        return clamp_int(nx, 0, 65535), clamp_int(ny, 0, 65535)

    def _send(self, inputs: list[Any], gate: ActionGate, token: int) -> None:
        gate.check(token)
        array = (self.INPUT * len(inputs))(*inputs)
        sent = self.user32.SendInput(len(inputs), array, self._ctypes.sizeof(self.INPUT))
        gate.check(token)
        if sent != len(inputs):
            raise ComputerUseError("Desktop input was not delivered")

    def _release(self, inputs: list[Any]) -> None:
        """Let go of held keys or buttons. Never gated: a stop must not leave Ctrl or a button down."""
        array = (self.INPUT * len(inputs))(*inputs)
        self.user32.SendInput(len(inputs), array, self._ctypes.sizeof(self.INPUT))

    def _mouse(self, x: int, y: int, flags: int, data: int = 0) -> Any:
        nx, ny = self._absolute(x, y)
        item = self.INPUT()
        item.type = 0
        item.union.mi.dx = nx
        item.union.mi.dy = ny
        item.union.mi.mouseData = data
        item.union.mi.dwFlags = flags | 0x0001 | 0x8000 | 0x4000  # MOVE | ABSOLUTE | VIRTUALDESK
        return item

    def move(self, x: int, y: int, gate: ActionGate, token: int) -> None:
        self._send([self._mouse(x, y, 0)], gate, token)

    def click(self, x: int, y: int, button: str, count: int, gate: ActionGate, token: int) -> None:
        down_up = {
            "left": (0x0002, 0x0004),
            "right": (0x0008, 0x0010),
        }.get(button, (0x0002, 0x0004))
        self._send([self._mouse(x, y, 0)], gate, token)
        for _ in range(max(1, count)):
            gate.check(token)
            try:
                self._send([self._mouse(x, y, down_up[0])], gate, token)
            finally:
                self._release([self._mouse(x, y, down_up[1])])

    def drag(self, x: int, y: int, x2: int, y2: int, gate: ActionGate, token: int) -> None:
        self._send([self._mouse(x, y, 0)], gate, token)
        at = (x, y)
        steps = 8
        try:
            self._send([self._mouse(x, y, 0x0002)], gate, token)
            for index in range(1, steps + 1):
                gate.wait(0.01, token)
                at = (int(round(x + (x2 - x) * index / steps)), int(round(y + (y2 - y) * index / steps)))
                self._send([self._mouse(*at, 0)], gate, token)
        finally:
            self._release([self._mouse(*at, 0x0004)])

    def scroll(self, x: int, y: int, dx: int, dy: int, gate: ActionGate, token: int) -> None:
        self._send([self._mouse(x, y, 0)], gate, token)
        if dy:
            gate.check(token)
            self._send([self._mouse(x, y, 0x0800, int(dy) * 120)], gate, token)
        if dx:
            gate.check(token)
            self._send([self._mouse(x, y, 0x01000, int(dx) * 120)], gate, token)

    def _vk(self, name: str) -> int:
        table = {
            "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "enter": 0x0D,
            "escape": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08,
            "delete": 0x2E, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
            "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
        }
        if name in table:
            return table[name]
        if len(name) == 1 and (name.isascii() and name.isalnum()):
            return ord(name.upper())
        if name.startswith("f") and name[1:].isdigit():
            number = int(name[1:])
            if 1 <= number <= 24:
                return 0x70 + number - 1
        raise ComputerUseError("Key is not supported")

    def _key_event(self, vk: int, up: bool = False) -> Any:
        item = self.INPUT()
        item.type = 1
        item.union.ki.wVk = vk
        # Arrows, Home/End, Page Up/Down, Delete and the Windows keys are "extended" keys.
        extended = 0x0001 if vk in {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C} else 0
        item.union.ki.dwFlags = extended | (0x0002 if up else 0)
        return item

    def _combo_vks(self, combo: tuple[str, ...]) -> list[int]:
        """Virtual keys for a combination. Punctuation follows the active layout, never its ASCII code."""
        vks: list[int] = []
        for name in combo:
            if len(name) == 1 and not (name.isascii() and name.isalnum()):
                thread = self.user32.GetWindowThreadProcessId(self.user32.GetForegroundWindow(), None)
                found = int(self.user32.VkKeyScanExW(name, self.user32.GetKeyboardLayout(thread)))
                if found == -1 or (found >> 8) & 0x06:
                    raise ComputerUseError("Key is not supported")
                if (found >> 8) & 0x01 and 0x10 not in vks:
                    vks.append(0x10)
                vks.append(found & 0xFF)
            else:
                vks.append(self._vk(name))
        return vks

    def type_text(self, text: str, gate: ActionGate, token: int) -> None:
        for unit in typed_units(text):
            gate.check(token)
            if unit in {"enter", "tab"}:
                self.key((unit,), gate, token)
                continue
            events = []
            data = unit.encode("utf-16-le")
            for start in range(0, len(data), 2):  # emoji are two units
                for up in (0, 0x0002):
                    item = self.INPUT()
                    item.type = 1
                    item.union.ki.wScan = int.from_bytes(data[start:start + 2], "little")
                    item.union.ki.dwFlags = 0x0004 | up  # UNICODE
                    events.append(item)
            self._send(events, gate, token)

    def key(self, combo: tuple[str, ...], gate: ActionGate, token: int) -> None:
        vks = self._combo_vks(combo)
        pressed: list[int] = []
        try:
            for vk in vks:
                gate.check(token)
                pressed.append(vk)
                self._send([self._key_event(vk, False)], gate, token)
        finally:
            if pressed:
                self._release([self._key_event(vk, True) for vk in reversed(pressed)])

    def windows(self) -> list[dict[str, Any]]:
        ctypes = self._ctypes
        found: list[dict[str, Any]] = []
        foreground = self.user32.GetForegroundWindow()

        def callback(hwnd, _data):
            if not self.user32.IsWindowVisible(hwnd):
                return 1
            length = self.user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return 1
            buf = ctypes.create_unicode_buffer(length + 1)
            self.user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if title:
                found.append({"id": str(int(hwnd)), "title": title[:200], "active": hwnd == foreground})
            return 1 if len(found) < WINDOW_LIST_LIMIT else 0

        enum_proc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(callback)
        self.user32.EnumWindows(enum_proc, 0)
        return found[:WINDOW_LIST_LIMIT]

    def active_window(self) -> dict[str, Any]:
        ctypes = self._ctypes
        hwnd = self.user32.GetForegroundWindow()
        if not hwnd:
            return {"id": "", "title": "", "active": False}
        length = self.user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        self.user32.GetWindowTextW(hwnd, buf, length + 1)
        return {"id": str(int(hwnd)), "title": buf.value[:200], "active": True}

    def focus(self, title: str | None, window_id: str | None, gate: ActionGate, token: int) -> dict[str, Any]:
        gate.check(token)
        target = None
        if window_id:
            try:
                target = int(window_id)
            except ValueError as exc:
                raise ComputerUseError("Window was not found") from exc
        else:
            for item in self.windows():
                if title and title.lower() in item["title"].lower():
                    target = int(item["id"])
                    break
        if not target:
            raise ComputerUseError("Window was not found")
        if not self.user32.IsWindow(target):
            raise ComputerUseError("Window was not found")
        if self.user32.IsIconic(target):
            self.user32.ShowWindow(target, 9)
        # Windows refuses a background process that takes the foreground unless it owns the last input.
        self._release([self._key_event(0x12, False), self._key_event(0x12, True)])
        self.user32.BringWindowToTop(target)
        self.user32.SetForegroundWindow(target)
        gate.wait(0.1, token)
        return self.active_window()


def _mac_driver() -> ComputerDriver:
    try:
        from davellm_computer_mac import MacDriver
        return MacDriver()
    except Exception:
        return UnavailableDriver("macOS desktop control could not start")


def select_driver(choice: str | None = None) -> ComputerDriver:
    selected = (choice or os.getenv("DAVE_COMPUTER_USE_DRIVER") or "auto").strip().lower()
    if selected == "mock":
        return MockDriver()
    if selected == "unavailable":
        return UnavailableDriver("Computer Use driver is disabled")
    if selected == "windows":
        if sys.platform != "win32":
            return UnavailableDriver("Windows desktop control is only available on Windows")
        try:
            return WindowsDriver()
        except Exception:
            return UnavailableDriver("Windows desktop control could not start")
    if selected == "mac":
        if sys.platform != "darwin":
            return UnavailableDriver("macOS desktop control is only available on a Mac")
        return _mac_driver()
    if sys.platform == "win32":
        try:
            return WindowsDriver()
        except Exception:
            return UnavailableDriver("Windows desktop control could not start")
    if sys.platform == "darwin":
        return _mac_driver()
    return UnavailableDriver("Computer Use works on Windows and macOS. This computer cannot be controlled.")


class ComputerRuntime:
    """Process-wide driver, last frame, and stop gate used by tool handlers."""

    def __init__(self, driver: ComputerDriver | None = None) -> None:
        self.driver = driver or select_driver()
        self.gate = ActionGate()
        self.frame: Frame | None = None
        self.monitor_id: int | None = None
        self.last_action: ActionRecord | None = None
        self.history: list[ActionRecord] = []
        self.owner: str | None = None
        self.default_space = "scaled"
        self.expected_window: dict[str, Any] = {}
        self._auto: tuple[str, str] | None = None
        self._lock = threading.Lock()
        self._action_lock = threading.Lock()

    def begin(self, run_id: str, monitor_id: int | None, default_space: str = "scaled") -> None:
        """Hand the desktop to one run and clear what the last run left behind."""
        with self._lock:
            self.owner = run_id
            self.monitor_id = monitor_id
            self.default_space = default_space
            self.frame = None
            self.last_action = None
            self.history = []
            self.expected_window = {}
            self._auto = None
        self.gate.reset()

    def observe(self) -> Frame:
        """The screenshot the model reasons over. Later points in this step map onto this frame."""
        frame = self.capture()
        self.note_window()
        return frame

    def note_window(self) -> None:
        try:
            self.expected_window = dict(self.driver.active_window())
        except Exception:
            self.expected_window = {}

    def element_for(self, name: str, args: Mapping[str, Any]) -> dict[str, Any] | None:
        """What the operating system says this action would touch. None means unknown, so ask."""
        try:
            if name == "computer.click" and self.frame is not None:
                return self.driver.element_at(*map_point(
                    float(args["x"]), float(args["y"]), self.frame, args.get("space") or self.default_space))
            if name == "computer.type":
                return self.driver.focused_element()
        except Exception:
            return None
        return None

    def classify(self, name: str, args: Mapping[str, Any]) -> dict[str, Any]:
        return classify_action(name, args, self.element_for(name, args), self.driver.meta_key)

    def arm_auto(self, name: str, args: Mapping[str, Any]) -> None:
        """Mark the next matching call as approved by rule, so the rule is checked again as it runs."""
        self._auto = (name, encode_result(dict(args)))

    def take_auto(self, name: str, args: Mapping[str, Any]) -> bool:
        armed, self._auto = self._auto, None
        return armed == (name, encode_result(dict(args)))

    def restore_window(self, token: int) -> None:
        """Bring back the window the model was looking at.

        Pressing Approve in DaveLLM puts DaveLLM in front, so without this the approved keystrokes
        would land in DaveLLM instead of the window the person approved them for.
        """
        wanted = str(self.expected_window.get("id") or "")
        if not wanted or str(self.driver.active_window().get("id") or "") == wanted:
            return
        try:
            self.driver.focus(None, wanted, self.gate, token)
        except StoppedError:
            raise
        except ComputerUseError as exc:
            raise ComputerUseError(WINDOW_CHANGED) from exc
        self.gate.wait(self.driver.settle_seconds, token)
        if str(self.driver.active_window().get("id") or "") != wanted:
            raise ComputerUseError(WINDOW_CHANGED)

    def require_unchanged(self, x: int, y: int) -> None:
        """Refuse when the pixels around the point differ from the screenshot the point came from."""
        seen = self.require_frame()
        now = self.driver.capture(seen.monitor.id)
        if patch_changed(seen, now, x, y):
            raise ComputerUseError(SCREEN_CHANGED)

    def reset_gate(self) -> None:
        self.gate.reset()

    def stop(self) -> None:
        self.gate.stop()

    def capability(self) -> dict[str, Any]:
        payload = self.driver.capability()
        payload["stopped"] = self.gate.stopped
        return payload

    def capture(self, monitor_id: int | None = None) -> Frame:
        token = self.gate.token()
        frame = self.driver.capture(self.monitor_id if monitor_id is None else monitor_id)
        self.gate.check(token)
        with self._lock:
            self.frame = frame
        return frame

    def require_frame(self) -> Frame:
        if self.frame is None:
            return self.capture()
        return self.frame

    def record(self, action: ActionRecord) -> None:
        with self._lock:
            self.last_action = action
            self.history.append(action)
            if len(self.history) > 200:
                self.history = self.history[-200:]


def patch_changed(seen: Frame, now: Frame, x: int, y: int) -> bool:
    if (seen.scaled_width, seen.scaled_height) != (now.scaled_width, now.scaled_height) or seen.monitor != now.monitor:
        return True
    if not seen.rgb or not now.rgb:
        return False
    fx, fy = frame_point(x, y, seen)
    half = CHANGED_PATCH_HALF
    rows = slice(max(0, fy - half), fy + half + 1)
    columns = slice(max(0, fx - half), fx + half + 1)
    shape = (seen.scaled_height, seen.scaled_width, 3)
    before = np.frombuffer(seen.rgb, dtype=np.uint8).reshape(shape)[rows, columns].astype(np.int16)
    after = np.frombuffer(now.rgb, dtype=np.uint8).reshape(shape)[rows, columns].astype(np.int16)
    return float((np.abs(before - after).max(axis=2) > 40).mean()) > CHANGED_PATCH_FRACTION


RUNTIME = ComputerRuntime(UnavailableDriver("Computer Use is off"))


def configure_runtime(enabled: bool, driver_name: str | None = None) -> ComputerRuntime:
    global RUNTIME
    driver = select_driver(driver_name) if enabled else UnavailableDriver("Computer Use is off")
    RUNTIME = ComputerRuntime(driver)
    return RUNTIME


def run_computer_tool(name: str, params: Mapping[str, Any], run_id: str | None = None) -> dict[str, Any]:
    """Run one desktop tool. `run_id` must be the run that owns the desktop, once one does."""
    runtime = RUNTIME
    if runtime.owner is not None and run_id != runtime.owner:
        raise ComputerUseError(WRONG_RUN)
    with runtime._action_lock:
        return _run_computer_tool(runtime, name, dict(params))


def _run_computer_tool(runtime: ComputerRuntime, name: str, args: dict[str, Any]) -> dict[str, Any]:
    token = runtime.gate.token()
    window = ""
    try:
        window = str(runtime.driver.active_window().get("title") or "")
    except ComputerUseError:
        window = ""

    if name == "computer.screenshot":
        # The next screenshot the model sees comes from this monitor. The frame that points in this
        # step map onto stays the one the model has already seen.
        monitor = args.get("monitor")
        if monitor is not None:
            frame = runtime.driver.capture(monitor)
            runtime.monitor_id = monitor
        else:
            frame = runtime.require_frame()
        payload = {"ok": True, **frame.metadata(), "window": window}
        runtime.record(ActionRecord(name, args, window=window, result="captured", preview="Captured the screen"))
        return payload
    if name == "computer.windows":
        listing = runtime.driver.windows()
        runtime.record(ActionRecord(name, args, window=window, result=f"{len(listing)} windows", preview="Listed windows"))
        return {"ok": True, "windows": listing}
    if name == "computer.active_window":
        active = runtime.driver.active_window()
        runtime.record(ActionRecord(name, args, window=str(active.get("title") or ""), result="inspected", preview="Read the active window"))
        return {"ok": True, **active}
    if name == "computer.wait":
        seconds = float(args.get("seconds") or 0.5)
        if seconds < 0 or seconds > WAIT_MAX_SECONDS:
            raise ComputerUseError("Wait is outside the allowed range")
        runtime.gate.wait(seconds, token)
        runtime.record(ActionRecord(name, args, window=window, result=f"waited {seconds}s", preview=f"Waited {seconds} seconds"))
        return {"ok": True, "waited": seconds}

    auto = runtime.take_auto(name, args)
    frame = runtime.require_frame()
    space = args.get("space") or runtime.default_space
    if name != "computer.focus":
        runtime.restore_window(token)
    screen_x = screen_y = screen_x2 = screen_y2 = None
    if "x" in args and "y" in args and args.get("x") is not None and args.get("y") is not None:
        screen_x, screen_y = map_point(float(args["x"]), float(args["y"]), frame, space)
    if name == "computer.drag":
        screen_x2, screen_y2 = map_point(float(args["x2"]), float(args["y2"]), frame, space)

    classification = runtime.classify(name, args)
    if auto and classification["consequential"]:
        raise ComputerUseError(AUTO_WITHDRAWN)
    if name in {"computer.click", "computer.drag"}:
        runtime.require_unchanged(screen_x, screen_y)
        if name == "computer.drag":
            runtime.require_unchanged(screen_x2, screen_y2)

    if name == "computer.move":
        runtime.driver.move(screen_x, screen_y, runtime.gate, token)
        result = f"moved to {screen_x},{screen_y}"
    elif name == "computer.click":
        button = str(args.get("button") or "left")
        count = int(args.get("count") or 1)
        runtime.driver.click(screen_x, screen_y, button, count, runtime.gate, token)
        result = f"{button} click x{count} at {screen_x},{screen_y}"
    elif name == "computer.drag":
        runtime.driver.drag(screen_x, screen_y, screen_x2, screen_y2, runtime.gate, token)
        result = f"dragged {screen_x},{screen_y} to {screen_x2},{screen_y2}"
    elif name == "computer.scroll":
        runtime.driver.scroll(screen_x or 0, screen_y or 0, int(args.get("dx") or 0), int(args.get("dy") or 0), runtime.gate, token)
        result = f"scrolled dx={args.get('dx') or 0} dy={args.get('dy') or 0}"
    elif name == "computer.type":
        text = str(args.get("text") or "")
        if not text or len(text) > TYPE_MAX_CHARS:
            raise ComputerUseError("Typed text is empty or too long")
        runtime.driver.type_text(text, runtime.gate, token)
        if args.get("submit") is True:
            runtime.gate.check(token)
            runtime.driver.key(("enter",), runtime.gate, token)
        result = f"typed {len(text)} characters"
    elif name == "computer.key":
        combo = normalize_combo(args.get("keys") or args.get("key") or "")
        if not combo:
            raise ComputerUseError("Key combo is empty")
        runtime.driver.key(combo, runtime.gate, token)
        result = "pressed " + combo_label(combo, runtime.driver.meta_key)
    elif name == "computer.focus":
        focused = runtime.driver.focus(args.get("title"), args.get("id"), runtime.gate, token)
        window = str(focused.get("title") or window)
        result = f"focused {window}"
    else:
        raise ComputerUseError("Unknown Computer Use tool")

    record = ActionRecord(
        name, args, screen_x, screen_y, screen_x2, screen_y2, window, result,
        classification["consequential"], classification["preview"],
    )
    runtime.record(record)  # recorded before the stop check: it already happened
    runtime.gate.wait(runtime.driver.settle_seconds, token)
    runtime.note_window()
    payload = {
        "ok": True,
        "action": name,
        "result": result,
        "window": window,
        "screen_x": screen_x,
        "screen_y": screen_y,
        "consequential": classification["consequential"],
        "preview": classification["preview"],
    }
    if screen_x2 is not None:
        payload["screen_x2"] = screen_x2
        payload["screen_y2"] = screen_y2
    if frame is not None and screen_x is not None and screen_y is not None:
        fx, fy = frame_point(screen_x, screen_y, frame)
        payload["frame_x"] = fx
        payload["frame_y"] = fy
    return payload


def thumbnail_png(frame: Frame, max_edge: int = 480) -> bytes:
    rgb, width, height = scale_rgb(frame.rgb or b"", frame.scaled_width, frame.scaled_height, max_edge) if frame.rgb else (b"", 0, 0)
    if not rgb:
        return frame.png
    return encode_png(rgb, width, height)


def png_data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")
