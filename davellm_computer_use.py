"""Computer Use runtime: capture, coordinate mapping, and desktop input.

DaveLLM owns this module. It registers nothing and reads only the driver
selection the host passes in. Windows uses ctypes (GDI capture, SendInput,
per-monitor DPI awareness). A Mac uses davellm_computer_mac.py. Tests and CI
use the mock driver. Other hosts
get an unavailable driver that reports capability and never raises into
the router.
"""
from __future__ import annotations

import base64
import json
import math
import os
import re
import struct
import sys
import threading
import time
import zlib
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

import numpy as np

VISION_MAX_EDGE = 1280
TYPE_MAX_CHARS = 2000
WAIT_MAX_SECONDS = 10.0
EXPECT_WAIT_SECONDS = 5.0  # how long to wait for a named result when the model sets no time
EXPECT_POLL_SECONDS = 0.2
LABEL_REACH = (120, 10)  # how far around its point a label is compared, across and down, in pixels of the screenshot
CONTROL_NAME_SECONDS = 2.0  # an app that does not answer by then has no name to compare
CLOSE_UP_PIXELS = 1280 * 800  # enlarging stops here, so a small square costs no more than a screenshot
MIN_ZOOM_EDGE = 128  # a smaller area, or a single point, is widened to this many screen pixels
WINDOW_LIST_LIMIT = 40
COMPUTER_TOOL_FAILURE = "Computer Use action failed"
STOPPED_MESSAGE = "Computer Use stopped"
UNAVAILABLE_DEFAULT = "Desktop control is not available on this host"
SCREEN_UNAVAILABLE = (
    "Windows would not share the screen. It is locked or showing a protected prompt, such as an administrator request."
)
INPUT_REFUSED = "Windows did not accept the input. The screen may be locked."
STILL_HELD = "A key or mouse button may still be held down. Press and release it yourself."
OWN_WINDOW_REFUSED = (
    "That is DaveLLM's own window, so nothing was sent. Focus the app you mean first, or choose a point outside DaveLLM."
)
OBSERVE_TOOLS = (
    "computer.screenshot",
    "computer.windows",
    "computer.active_window",
    "computer.wait",
    "computer.zoom",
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
GRID = 1000  # the model gives points from 0 to GRID on each axis, whatever the screenshot size
SPACES = ("grid", "scaled")
# Live Auto runs a click, drag or typed text only when the model says it is one of these.
ROUTINE_INTENTS = frozenset({"routine", "navigate", "read", "focus"})
INTENTS = ("routine", "navigate", "send", "submit", "delete", "close", "purchase", "admin", "other")
# Words on a control that mean the click may send, buy, remove, confirm or put something on air.
RISKY_WORDS = re.compile(
    r"\b(send|submit|post|publish|reply|share|forward|delete|remove|discard|erase|trash|recycle|empty|uninstall"
    r"|install|format (?:disk|drive)|reset|revert|overwrite|replace|merge|deploy|buy|purchase|pay|payment|checkout|check out|order"
    r"|subscribe|unsubscribe|donate|transfer|withdraw|book|reserve|confirm|ok|yes|agree|accept|allow|approve"
    r"|authorize|grant|sign in|sign out|log in|log out|login|logout|run|execute|close|quit|exit|end task"
    r"|shut down|shutdown|restart|power off|don[’']?t save"
    r"|clear(?! (?:the )?(?:search|filters?|selection)\b)|go live|fire|take|black ?out|fade to black|record|panic"
    r"|(?:start|stop|end) (?:the )?(?:show|stream|streaming|recording|broadcast)|stop all)\b"
    r"|^\W*(?:the )?(?:go|cut)(?: button)?\W*$",  # alone on a button these run a cue or put a picture on air
    re.IGNORECASE,
)
# Every other key or combination asks first: Enter and Space press buttons, and Alt+letter picks menu items.
ROUTINE_COMBOS = frozenset(
    [(key,) for key in ("tab", "escape", "backspace", "up", "down", "left", "right", "home", "end",
                        "pageup", "pagedown", "win", "f5")]
    + [("shift", key) for key in ("tab", "up", "down", "left", "right", "home", "end", "pageup", "pagedown")]
    + [("ctrl", key) for key in ("a", "c", "x", "v", "z", "y", "f", "l", "t", "n", "o", "s", "b", "i", "u", "0",
                                 "+", "-", "=", "tab", "up", "down", "left", "right", "home", "end")]
    + [("ctrl", "shift", key) for key in ("tab", "left", "right", "home", "end")]
    + [("alt", key) for key in ("tab", "left", "right", "up")]
    + [("win", key) for key in ("d", "e", "s", "up", "down", "left", "right")]
)


@dataclass(frozen=True)
class KeyRules:
    """What shortcuts mean on one desktop: which run unasked, which it answers itself, and what keys are called."""

    routine: frozenset[tuple[str, ...]]
    system: Callable[[Sequence[str]], bool]  # answered by the desktop, whichever app is in front
    names: Mapping[str, str] = field(default_factory=dict)

    def label(self, combo: Sequence[str]) -> str:
        return "+".join(self.names.get(name, name) for name in combo)


def _goes_to_windows(combo: Sequence[str]) -> bool:
    """Keys that Windows answers itself, such as Start and Alt+Tab, whichever app is in front."""
    return "win" in combo or tuple(combo) in {("alt", "tab"), ("alt", "shift", "tab"), ("ctrl", "escape")}


WINDOWS_KEYS = KeyRules(ROUTINE_COMBOS, _goes_to_windows)
KEY_ALIASES = {
    "control": "ctrl", "ctl": "ctrl", "cmd": "win", "command": "win", "windows": "win", "super": "win",
    "meta": "win", "option": "alt", "return": "enter", "esc": "escape", "del": "delete", "ins": "insert",
    "spacebar": "space", "pgup": "pageup", "pgdn": "pagedown", "pgdown": "pagedown", "arrowup": "up",
    "arrowdown": "down", "arrowleft": "left", "arrowright": "right", "uparrow": "up", "downarrow": "down",
    "leftarrow": "left", "rightarrow": "right", "plus": "+", "minus": "-", "period": ".", "comma": ",",
}
VIRTUAL_KEYS = {
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "enter": 0x0D, "escape": 0x1B, "tab": 0x09,
    "space": 0x20, "backspace": 0x08, "delete": 0x2E, "insert": 0x2D, "left": 0x25, "up": 0x26,
    "right": 0x27, "down": 0x28, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    **{f"f{number}": 0x6F + number for number in range(1, 25)},
}
# Keys that sit apart from the number pad. Without the extended flag, Shift+arrow drops Shift under Num Lock.
EXTENDED_KEYS = frozenset({0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B})
# The page sets its title to the open view, so this matches the app and a browser tab, not a file named DaveLLM.
TASKBAR_CLASSES = frozenset({"Shell_TrayWnd", "Shell_SecondaryTrayWnd"})
CHANGE_TILE = 16  # changed pixels are looked up in tiles of this many screenshot pixels
OWN_WINDOW = re.compile(r"^(Chat|Projects|Cluster|Live|Settings) · DaveLLM\b")


class ComputerUseError(Exception):
    """A fixed, path-free message that may reach the model or the UI."""


class StoppedError(ComputerUseError):
    def __init__(self) -> None:
        super().__init__(STOPPED_MESSAGE)


class TargetChanged(ComputerUseError):
    """An approval cannot be reused after the desktop target becomes uncertain."""

    def __init__(self, reason: str = "The control changed or could not be verified.") -> None:
        super().__init__(reason + " A fresh review is required before sending more input.")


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
    encoded: bytes  # the PNG once somebody asked for it: most looks are only compared
    captured_at: float
    rgb: bytes = b""
    region: tuple[int, int, int, int] | None = None  # left, top, width, height on the monitor, for a close-up

    @property
    def png(self) -> bytes:
        if not self.encoded and self.rgb:
            self.encoded = encode_png(self.rgb, self.scaled_width, self.scaled_height)
        return self.encoded

    @property
    def left(self) -> int:
        """Where this picture starts on the virtual desktop."""
        return self.monitor.origin_x + (self.region[0] if self.region else 0)

    @property
    def top(self) -> int:
        return self.monitor.origin_y + (self.region[1] if self.region else 0)

    def shows(self, screen_x: int, screen_y: int) -> bool:
        return (self.left <= screen_x < self.left + self.physical_width
                and self.top <= screen_y < self.top + self.physical_height)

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
            "region": dict(zip(("x", "y", "width", "height"), self.region)) if self.region else None,
        }


@dataclass(frozen=True)
class Expectation:
    """What the model said an action would lead to. Every part it named has to hold."""

    window: str = ""  # part of the title or app of the window in front
    gone: str = ""  # part of the title or app of a window that is no longer open
    label: str = ""  # words in the name of the control at `point`, see `_bears_label`
    point: tuple[int, int] | None = None


@dataclass
class Outcome:
    """Whether a named result came: met, timed_out, already (true beforehand, or nothing shows it is new) or interrupted (by a pause)."""

    status: str
    text: str
    seconds: float = 0.0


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
    status: str = "done"  # running, done, partial, failed or stopped
    role: str = ""  # the kind of control under its point, when the desktop said
    expectation: Expectation | None = None
    expected: Outcome | None = None


@dataclass(frozen=True)
class ControlIdentity:
    """Driver evidence only. Never include native references or document IDs in the transcript."""

    id: object
    role: str
    name: str
    bounds: tuple[float, ...]
    native_role: object
    document_generation: object


def _identity(control: Mapping[str, Any], window_id: str, point: tuple[int, int] | None) -> ControlIdentity | None:
    stable = control.get("id")
    role, name = control.get("role"), control.get("name")
    native = control.get("native_role")
    bounds = control.get("bounds")
    if not window_id.strip() or control.get("window_id", window_id) != window_id:
        return None
    if "window_pid" in control and (window_id.split(":", 1)[0] != str(control["window_pid"]) or window_id.endswith(":0")):
        return None
    if type(stable) not in (int, str, tuple) or not stable or isinstance(stable, str) and not stable.strip():
        return None
    if not isinstance(role, str) or not (role.strip() or native) or not isinstance(name, str):
        return None
    if (not isinstance(bounds, (tuple, list)) or len(bounds) != 4
            or not all(type(value) in (float, int) and math.isfinite(value) for value in bounds)):
        return None
    left, top, right, bottom = bounds
    if left >= right or top >= bottom or point and not (left <= point[0] < right and top <= point[1] < bottom):
        return None
    return ControlIdentity(stable, role, name, tuple(bounds), native, control.get("document_generation"))


@dataclass(frozen=True)
class ExpectedWindow:
    """One reviewed point or the focus at the time of the screenshot."""

    id: str
    title: str
    point: tuple[int, int] | None
    control: ControlIdentity | None
    document_generation: object


UNREAD_WINDOW = ExpectedWindow("", "", None, None, None)


@dataclass(frozen=True)
class Look:
    """One screenshot and the windows that were open then, kept to tell whether an action changed anything."""

    frame: Frame
    active: str
    windows: frozenset[tuple[str, str]]


@dataclass
class RunLog:
    """What one run saw and did. Each run has its own, so a later run cannot rewrite an earlier one."""

    monitor_id: int | None = None
    space: str = "grid"
    frame: Frame | None = None
    frame_number: int = 0
    history: list[ActionRecord] = field(default_factory=list)
    pictures: dict[int, Frame] = field(default_factory=dict)  # the last whole screenshot sent and its close-ups, by number
    zoom: tuple[int, int, int, int] | None = None  # the area to show next, in pixels of the monitor
    active: dict[str, Any] = field(default_factory=dict)  # the window in front when `frame` was taken
    focused: ExpectedWindow = UNREAD_WINDOW
    mode: str | None = None  # set by the Live loop, absent for standalone driver calls
    label: str | None = None  # the control under the proposed point, when it is known
    role: str = ""  # and what kind of control that is
    expected: ExpectedWindow | None = None
    drop: ExpectedWindow | None = None
    review_required: bool = False
    review_failure: str = ""
    described: dict[str, Any] | None = None  # how the proposed action was judged, for its timeline entry
    sent: bool = False  # whether any input went out
    before: Frame | None = None  # the whole screen just before the last input, when it could be read


class ActionGate:
    """Stop latch. After stop(), every later check fails and no input may run."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stopped = False
        self._generation = 0
        self._changed = threading.Event()
        self._inflight = 0
        self._sender: int | None = None
        self._idle = threading.Event()
        self._idle.set()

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

    def run(self, token: int, deliver):
        """Admit one input batch. stop() from another thread waits until this batch finishes."""
        with self._lock:
            if self._stopped or token != self._generation:
                raise StoppedError()
            self._inflight += 1
            self._sender = threading.get_ident()
            self._idle.clear()
        try:
            return deliver()
        finally:
            with self._lock:
                self._inflight -= 1
                if self._inflight == 0:
                    self._sender = None
                    self._idle.set()

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            self._generation += 1
            self._changed.set()
            # SendInput may itself ask for Stop, as the recorded driver does. Waiting then would deadlock.
            reentrant = self._sender == threading.get_ident()
        if not reentrant:
            self._idle.wait()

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


class _ReviewedGate:
    """Only the current action uses this view of the gate. Stop can interrupt a slow lookup."""

    def __init__(self, gate: ActionGate, verify: Callable[[], bool]) -> None:
        self.gate, self.verify = gate, verify
        self.wait, self.check = gate.wait, gate.check

    def run(self, token: int, deliver):
        self.check(token)
        try:
            matched = _read_desktop(self.verify, CONTROL_NAME_SECONDS)
        except TimeoutError:
            matched = False
        self.check(token)
        if not matched:
            raise TargetChanged()
        return self.gate.run(token, deliver)


def _read_desktop(read: Callable, seconds: float):
    """Bound a read without giving a late answer any path to change the review or send input."""
    answers = []

    def ask() -> None:
        try:
            answers.append(read())
        except Exception:
            answers.append(None)  # platform diagnostics can include private desktop data

    thread = threading.Thread(target=ask, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        raise TimeoutError
    return answers[0]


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


def closeup_size(width: int, height: int, scale: float) -> tuple[int, int]:
    """Picture size for a screen area: every real pixel kept and shown as a whole number of picture pixels, if it fits."""
    real_w, real_h = width * scale, height * scale
    longest = max(real_w, real_h, 1)
    if longest > VISION_MAX_EDGE:
        factor = VISION_MAX_EDGE / longest
    else:
        factor = max(1, min(VISION_MAX_EDGE // longest, int((CLOSE_UP_PIXELS / (real_w * real_h)) ** 0.5)))
    return max(1, round(real_w * factor)), max(1, round(real_h * factor))


def closeup_rgb(rgb: bytes, width: int, height: int) -> tuple[bytes, int, int]:
    """A small area enlarged without smoothing, or a large one scaled down like a whole screenshot."""
    new_w, new_h = closeup_size(width, height, 1.0)
    if new_w <= width:
        return scale_rgb(rgb, width, height)
    array = np.frombuffer(rgb, dtype=np.uint8).reshape(height, width, 3)
    return array.repeat(new_h // height, axis=0).repeat(new_w // width, axis=1).tobytes(), new_w, new_h


def clamp_int(value: float, low: int, high: int) -> int:
    if high < low:
        return low
    return int(max(low, min(high, round(value))))


def map_point(
    x: float,
    y: float,
    frame: Frame,
    space: str = "grid",
) -> tuple[int, int]:
    """Map model coordinates onto physical virtual-desktop pixels and clamp to what the picture shows."""
    px, py = _screen_position(x, y, frame, space)
    right = frame.left + max(0, frame.physical_width - 1)
    bottom = frame.top + max(0, frame.physical_height - 1)
    return clamp_int(px, frame.left, right), clamp_int(py, frame.top, bottom)


def _screen_position(x: float, y: float, frame: Frame, space: str) -> tuple[float, float]:
    # grid: 0 to GRID across the picture. scaled: pixels of the picture the model saw.
    width, height = (GRID, GRID) if space == "grid" else (max(1, frame.scaled_width), max(1, frame.scaled_height))
    return frame.left + float(x) * frame.physical_width / width, frame.top + float(y) * frame.physical_height / height


def zoom_region(x: float, y: float, x2: float, y2: float, frame: Frame, space: str) -> tuple[int, int, int, int]:
    """The area between two corners, in pixels of the monitor, widened when it is tiny and kept on the monitor."""
    first, second = _screen_position(x, y, frame, space), _screen_position(x2, y2, frame, space)
    monitor, spans = frame.monitor, []
    for one, other, origin, size in (
        (first[0], second[0], monitor.origin_x, monitor.width), (first[1], second[1], monitor.origin_y, monitor.height),
    ):
        low, high = sorted((round(one - origin), round(other - origin)))
        length = min(size, max(high - low, MIN_ZOOM_EDGE))
        spans.append((clamp_int((low + high - length) / 2, 0, size - length), length))
    return spans[0][0], spans[1][0], spans[0][1], spans[1][1]


def require_on_scale(x: float, y: float, frame: Frame, space: str) -> None:
    """A point off the scale means the model used another one. Moving it to the edge would click the wrong thing."""
    width, height = (GRID, GRID) if space == "grid" else (frame.scaled_width, frame.scaled_height)
    if not (0 <= x <= width and 0 <= y <= height):
        raise ComputerUseError(
            f"The point ({x:g}, {y:g}) is outside the screenshot, which runs from 0 to {width} across "
            f"and 0 to {height} down. Nothing was sent."
        )


def frame_point(screen_x: int, screen_y: int, frame: Frame) -> tuple[int, int]:
    """Physical screen pixel back to scaled-frame pixel, for the UI reticle."""
    local_x = screen_x - frame.left
    local_y = screen_y - frame.top
    fx = local_x * frame.scaled_width / max(1, frame.physical_width)
    fy = local_y * frame.scaled_height / max(1, frame.physical_height)
    return clamp_int(fx, 0, max(0, frame.scaled_width - 1)), clamp_int(fy, 0, max(0, frame.scaled_height - 1))


def normalize_combo(keys: str | Sequence[str]) -> tuple[str, ...]:
    """The named keys, in order. "+" separates keys, and "-" does when there is no "+": ctrl+-, ctrl-c."""
    if isinstance(keys, str):
        text = keys.strip() or keys
        if _key_name(text) in VIRTUAL_KEYS or len(text) == 1:
            parts = [text]
        else:
            separator = "+" if "+" in text else "-"
            parts = text.split(separator)
            if len(parts) > 1 and not parts[-1].strip():  # "ctrl++" and "ctrl--" name the separator key itself
                parts = [part for part in parts if part.strip()] + [separator]
    else:
        parts = [str(part) for part in keys]
    return tuple(_key_name(part) for part in parts if part == " " or part.strip())


def _key_name(part: str) -> str:
    if part == " ":
        return "space"
    token = part.strip().lower()
    if len(token) > 1:
        token = re.sub(r"[\s_-]", "", token)
    return KEY_ALIASES.get(token, token)


def validate_combo(combo: Sequence[str]) -> None:
    for name in combo:
        if name not in VIRTUAL_KEYS and len(name) != 1:
            raise ComputerUseError(f"Key is not supported: {name[:20]}")


def typing_units(text: str) -> list[tuple[str, tuple[int, ...]]]:
    """One entry for each typed character: its UTF-16 units, or the key that makes a line break or a tab."""
    units: list[tuple[str, tuple[int, ...]]] = []
    for character in text.replace("\r\n", "\n").replace("\r", "\n"):
        if character in "\n\t":
            units.append(("key", (VIRTUAL_KEYS["enter" if character == "\n" else "tab"],)))
        else:
            encoded = character.encode("utf-16-le", "surrogatepass")
            units.append(("text", struct.unpack(f"<{len(encoded) // 2}H", encoded)))
    return units


NAME_NOISE = frozenset({"the", "a", "an", "button", "icon", "link", "menu", "tab", "item", "option", "in", "on", "of", "to"})
# What the real control under the pointer is worth: text people click, never a window or a document title.
CLICKABLE_ROLES = frozenset({"button", "link", "menu item", "check box", "radio button", "list item", "tree item", "tab"})
LABEL_ROLES = CLICKABLE_ROLES | {"text", "graphic"}


def _names_differ(target: str, label: str) -> bool:
    def words(value: str) -> list[str]:
        return [word for word in re.findall(r"\w+", value.lower()) if word not in NAME_NOISE]

    wanted, found = words(target), words(label)
    return bool(wanted and found) and not any(
        one.startswith(other) or other.startswith(one) for one in wanted for other in found
    )


def bears_name(target: str, control: Mapping[str, str]) -> bool:
    """Whether this is a real control with exactly the name the model gave, give or take words like "button"."""
    def words(value: str) -> list[str]:
        return [word for word in re.findall(r"\w+", value.lower()) if word not in NAME_NOISE]

    wanted = words(target)
    return bool(wanted) and control.get("role") in CLICKABLE_ROLES and wanted == words(str(control.get("name") or ""))


def missed_its_target(target: str, control: Mapping[str, str]) -> bool:
    """Whether a click named one control and points at another, or at nothing the desktop can name."""
    label, role = str(control.get("name") or "").strip(), str(control.get("role") or "")
    if role in CLICKABLE_ROLES:
        return bool(label) and _names_differ(target, label)
    return role != "text field" and (role not in LABEL_ROLES or not label)


def classify_action(
    name: str, arguments: Mapping[str, Any] | None, control: Mapping[str, str] | None = None,
    reasons: Sequence[str] = (), keys: KeyRules = WINDOWS_KEYS,
) -> dict[str, Any]:
    """Whether an action must ask first, why, and a plain preview sentence.

    Only what is known to be routine runs by itself. A missing or unknown label asks. `control` is
    what the desktop itself reports under the pointer, and it overrides what the model called it.
    `reasons` are any the caller already has for asking. `keys` are the driver's shortcut rules.
    """
    args = dict(arguments or {})
    stated = str(args.get("intent") or "").strip().lower()
    target = str(args.get("target") or "").strip()
    label = str((control or {}).get("name") or "").strip()
    role = str((control or {}).get("role") or "")
    if role not in LABEL_ROLES or len(label) > 80:
        label = ""
    combo = normalize_combo(str(args.get("keys") or args.get("key") or "")) if name == "computer.key" else ()
    reasons = list(reasons)
    if stated and stated not in ROUTINE_INTENTS:
        reasons.append(f"it says it will {stated}")
    if name in {"computer.click", "computer.drag", "computer.type"} and not stated:
        reasons.append("it did not say what this does")
    if name in {"computer.click", "computer.drag"}:
        if not target and not label:
            reasons.append("it did not name what it is clicking")
        elif control and not label and role != "text field":
            reasons.append("the desktop could not confirm what is there")
        for text in dict.fromkeys((target, label, str((control or {}).get("drop") or "").strip())):
            if RISKY_WORDS.search(text):
                reasons.append(f"the control is “{text}”")
        if target and label and role in CLICKABLE_ROLES and _names_differ(target, label):
            reasons.append(f"it asked for “{target}” but that point is “{label}”")
    if name == "computer.key" and combo not in keys.routine:
        reasons.append(keys.label(combo) + " can press a button, send or close something")
    if name == "computer.type":
        text = str(args.get("text") or "")
        if args.get("submit") is True or re.search(r"[\r\n]", text):
            reasons.append("it presses Enter")
        elif re.search(r"[\x00-\x1f\x7f]", text) or text[:1].isspace():
            reasons.append("it can move to a button and press it")
    summary = _action_summary(name, args, target or label, keys.label(combo))
    preview = f"{summary}. Asking first because {'; '.join(reasons)}." if reasons else summary
    return {"consequential": bool(reasons), "intent": stated or "unstated", "summary": summary, "preview": preview,
            "reasons": reasons}


def _action_summary(name: str, args: Mapping[str, Any], label: str, combo: str) -> str:
    """One plain phrase for the approval card and the timeline."""
    on = f"“{label}”" if label else ""
    if name == "computer.click":
        verb = {2: "Double-click", 3: "Triple-click"}.get(int(args.get("count") or 1), "Click")
        verb = f"Right-{verb.lower()}" if args.get("button") == "right" else verb
        return f"{verb} {on or 'an unnamed spot'}"
    if name == "computer.type":
        text = str(args.get("text") or "")
        shown = " ".join((text if len(text) <= 80 else text[:77] + "...").split())
        return f"Type “{shown}”" + (f" into {on}" if on else "") + (" and press Enter" if args.get("submit") is True else "")
    if name == "computer.key":
        return "Press " + combo + (f" on {on}" if on else "")
    if name == "computer.drag":
        return f"Drag {on or 'an unnamed item'}"
    if name == "computer.focus":
        return f"Bring “{args.get('title') or args.get('id') or label or 'a window'}” to the front"
    return {"computer.move": "Move the pointer", "computer.scroll": "Scroll"}.get(name, name) + (f" over {on}" if on else "")


def expectation_from(args: Mapping[str, Any], point: tuple[int, int] | None) -> Expectation | None:
    window, gone, label = (str(args.get(f"expect_{name}") or "").strip() for name in ("window", "gone", "label"))
    if label and point is None:
        raise ComputerUseError("expect_label needs x and y, the point where that control is")
    return Expectation(window, gone, label, point) if window or gone or label else None


def _names_window(wanted: str, window: Mapping[str, Any]) -> bool:
    """DaveLLM's own window shows the task in words, so it never counts."""
    title = str(window.get("title") or "")
    return not OWN_WINDOW.match(title) and wanted.lower() in f"{title}\n{window.get('app') or ''}".lower()


DENIALS = re.compile(r"\b(?:not|never|none|nothing|no longer|cannot|unable|fail(?:ed|s|ure)?|errors?)\b|n['\u2019]t\b", re.IGNORECASE)


def _bears_label(wanted: str, name: str) -> bool:
    """Whether a control's name says what was wanted: the same whole words, and no "not" or "failed" nobody asked for.

    Only scripts with capitals put spaces between words, so a wanted text may stand inside a longer run of any other.
    """
    def joined(pair: str) -> bool:
        return len(pair) == 2 and all(sign.isdigit() or sign.lower() != sign.upper() for sign in pair)

    wanted, name = wanted.lower(), name.lower()
    if {word.group() for word in DENIALS.finditer(name)} - {word.group() for word in DENIALS.finditer(wanted)}:
        return False
    at = name.find(wanted)
    while at >= 0:
        end = at + len(wanted)
        if not joined(name[max(0, at - 1):at + 1] if at else "") and not joined(name[end - 1:end + 1]):
            return True
        at = name.find(wanted, at + 1)
    return False


def encode_result(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class ComputerDriver:
    name = "base"
    keys = WINDOWS_KEYS
    prompt_note = ""  # what the model must know about this desktop
    delivered = 0  # input steps the current action has sent, so a cut-short action can say how far it got

    def capability(self) -> dict[str, Any]:
        raise NotImplementedError

    def monitors(self) -> list[MonitorInfo]:
        raise NotImplementedError

    def capture(self, monitor_id: int | None = None, region: tuple[int, int, int, int] | None = None) -> Frame:
        """The whole monitor, or a close-up of `region` (left, top, width, height on that monitor)."""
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

    def window_at(self, x: int, y: int) -> dict[str, Any]:
        """The top-level window under a screen point."""
        raise NotImplementedError

    def focused_control(self) -> dict[str, Any]:
        """The current keyboard recipient, with the same evidence as control_at."""
        return {}

    def control_at(self, x: int, y: int) -> dict[str, Any]:
        """The control at a point. Input also needs its stable id and screen bounds."""
        return {"name": "", "role": ""}


    def redraws_by_itself(self, x: int, y: int) -> bool:
        """True where the screen changes whatever the last action did, such as DaveLLM's own Live view."""
        return bool(OWN_WINDOW.match(str(self.window_at(x, y).get("title") or "")))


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

    def capture(self, monitor_id: int | None = None, region: tuple[int, int, int, int] | None = None) -> Frame:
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

    def window_at(self, x: int, y: int) -> dict[str, Any]:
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


def _frame(monitor: MonitorInfo, rgb: bytes, region: tuple[int, int, int, int] | None = None) -> Frame:
    """A picture for the model from the real pixels of a monitor, or of one region of it."""
    width, height = region[2:] if region else (monitor.width, monitor.height)
    scaled, sw, sh = (closeup_rgb if region else scale_rgb)(rgb, width, height)
    return Frame(monitor, width, height, sw, sh, b"", time.time(), scaled, region)


class MockDriver(ComputerDriver):
    """Headless desktop used by tests and CI. Records every committed action."""

    name = "mock"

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
            {"id": "3", "title": "Live · DaveLLM", "active": False},
        ]
        self.controls: list[dict[str, Any]] = []  # {"box": (left, top, right, bottom), "name", "role"}
        self.refuse_focus = False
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

    def monitors(self) -> list[MonitorInfo]:
        return list(self._monitors)

    def _monitor(self, monitor_id: int | None) -> MonitorInfo:
        if monitor_id is None:
            return self._monitors[0]
        for monitor in self._monitors:
            if monitor.id == monitor_id:
                return monitor
        raise ComputerUseError("Monitor is not available")

    def capture(self, monitor_id: int | None = None, region: tuple[int, int, int, int] | None = None) -> Frame:
        monitor = self._monitor(monitor_id)
        local = (self.cursor[0] - monitor.origin_x, self.cursor[1] - monitor.origin_y)
        mark = local if 0 <= local[0] < monitor.width and 0 <= local[1] < monitor.height else None
        rgb = _solid_rgb(monitor.width, monitor.height, (12, 18, 28), mark)
        if region is not None:
            left, top, width, height = region
            screen = np.frombuffer(rgb, dtype=np.uint8).reshape(monitor.height, monitor.width, 3)
            return _frame(monitor, screen[top:top + height, left:left + width].tobytes(), region)
        return _frame(monitor, rgb)

    def _commit(self, gate: ActionGate, token: int, record: dict[str, Any]) -> None:
        if self.entered is not None:
            self.entered.set()
        if self.hold is not None:
            while not self.hold.wait(0.05):
                gate.check(token)

        def deliver() -> None:
            with self._lock:
                self.actions.append(record)
                self.delivered += 1

        gate.run(token, deliver)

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
        for character in text:
            self._commit(gate, token, {"action": "type", "text": character})
            self.typed += character

    def key(self, combo: tuple[str, ...], gate: ActionGate, token: int) -> None:
        validate_combo(combo)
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
        if self.refuse_focus:
            raise ComputerUseError(f"Windows did not let “{match['title']}” come to the front")
        self._commit(gate, token, {"action": "focus", "id": match["id"], "title": match["title"]})
        self.focused = match["title"]
        return {"id": match["id"], "title": match["title"], "active": True}

    def window_at(self, x: int, y: int) -> dict[str, Any]:
        return self.active_window()  # the mock desktop shows one full-screen window at a time

    def focused_control(self) -> dict[str, Any]:
        return {"id": "field", "name": "", "role": "text field", "bounds": (0, 0, 200, 40)}

    def control_at(self, x: int, y: int) -> dict[str, Any]:
        for item in self.controls:
            left, top, right, bottom = item["box"]
            if left <= x < right and top <= y < bottom:
                return {"id": id(item), "bounds": item["box"], **item}
        for monitor in self._monitors:
            left, top = monitor.origin_x, monitor.origin_y
            if left <= x < left + monitor.width and top <= y < top + monitor.height:
                return {"id": "canvas", "name": "", "role": "", "native_role": "canvas",
                        "bounds": (left, top, left + monitor.width, top + monitor.height)}
        return {"name": "", "role": ""}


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
        # Private library handles, so the signatures below apply to this driver only.
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        self._define_structs()
        self._declare_signatures()
        try:
            self._accessibility = _Accessibility(ctypes, wintypes)
        except Exception:
            self._accessibility = None  # observation still works, reviewed input needs identity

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
        self.POINT = wintypes.POINT
        self.MONITORINFOEXW = MONITORINFOEXW
        self.INPUT = INPUT
        self.BITMAPINFO = BITMAPINFO
        self.BITMAPINFOHEADER = BITMAPINFOHEADER

    def _declare_signatures(self) -> None:
        """Handles are pointer sized. Without these, ctypes cuts them to 32 bits on 64-bit Windows."""
        c, w = self._ctypes, self._wintypes
        pointer = c.c_void_p
        for library, name, result, arguments in (
            (self.user32, "GetDC", pointer, [pointer]),
            (self.user32, "ReleaseDC", c.c_int, [pointer, pointer]),
            (self.user32, "GetForegroundWindow", pointer, []),
            (self.user32, "SetForegroundWindow", w.BOOL, [pointer]),
            (self.user32, "BringWindowToTop", w.BOOL, [pointer]),
            (self.user32, "ShowWindow", w.BOOL, [pointer, c.c_int]),
            (self.user32, "IsWindow", w.BOOL, [pointer]),
            (self.user32, "IsIconic", w.BOOL, [pointer]),
            (self.user32, "IsWindowVisible", w.BOOL, [pointer]),
            (self.user32, "WindowFromPoint", pointer, [w.POINT]),
            (self.user32, "GetAncestor", pointer, [pointer, w.UINT]),
            (self.user32, "GetWindowTextLengthW", c.c_int, [pointer]),
            (self.user32, "GetWindowTextW", c.c_int, [pointer, w.LPWSTR, c.c_int]),
            (self.user32, "GetClassNameW", c.c_int, [pointer, w.LPWSTR, c.c_int]),
            (self.user32, "GetWindowThreadProcessId", w.DWORD, [pointer, pointer]),
            (self.user32, "AttachThreadInput", w.BOOL, [w.DWORD, w.DWORD, w.BOOL]),
            (self.user32, "OpenInputDesktop", pointer, [w.DWORD, w.BOOL, w.DWORD]),
            (self.user32, "CloseDesktop", w.BOOL, [pointer]),
            (self.user32, "VkKeyScanW", c.c_short, [w.WCHAR]),
            (self.user32, "MapVirtualKeyW", w.UINT, [w.UINT, w.UINT]),
            (self.user32, "SendInput", w.UINT, [w.UINT, pointer, c.c_int]),
            (self.user32, "GetMonitorInfoW", w.BOOL, [pointer, pointer]),
            (self.gdi32, "CreateCompatibleDC", pointer, [pointer]),
            (self.gdi32, "CreateCompatibleBitmap", pointer, [pointer, c.c_int, c.c_int]),
            (self.gdi32, "SelectObject", pointer, [pointer, pointer]),
            (self.gdi32, "BitBlt", w.BOOL, [pointer, c.c_int, c.c_int, c.c_int, c.c_int,
                                            pointer, c.c_int, c.c_int, w.DWORD]),
            (self.gdi32, "GetDIBits", c.c_int, [pointer, pointer, w.UINT, w.UINT, pointer, pointer, w.UINT]),
            (self.gdi32, "DeleteObject", w.BOOL, [pointer]),
            (self.gdi32, "DeleteDC", w.BOOL, [pointer]),
        ):
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments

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
                ctypes.windll.shcore.GetDpiForMonitor(handle, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y))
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

    def capture(self, monitor_id: int | None = None, region: tuple[int, int, int, int] | None = None) -> Frame:
        ctypes = self._ctypes
        monitor = self._monitor(monitor_id)
        left, top, width, height = region or (0, 0, monitor.width, monitor.height)
        # The lock screen and administrator prompts live on another desktop, which this process cannot open.
        desktop = self.user32.OpenInputDesktop(0, False, 0x0100)
        if not desktop:
            raise ComputerUseError(SCREEN_UNAVAILABLE)
        self.user32.CloseDesktop(desktop)
        hdc_screen = self.user32.GetDC(None)
        if not hdc_screen:
            raise ComputerUseError(SCREEN_UNAVAILABLE)
        hdc_mem = self.gdi32.CreateCompatibleDC(hdc_screen)
        bitmap = self.gdi32.CreateCompatibleBitmap(hdc_screen, width, height)
        previous = self.gdi32.SelectObject(hdc_mem, bitmap)
        try:
            if not self.gdi32.BitBlt(
                hdc_mem, 0, 0, width, height, hdc_screen, monitor.origin_x + left, monitor.origin_y + top, 0x00CC0020,
            ):
                raise ComputerUseError(SCREEN_UNAVAILABLE)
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
            self.user32.ReleaseDC(None, hdc_screen)
        return _frame(monitor, rgb, region)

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

    def _deliver(self, inputs: list[Any]) -> int:
        array = (self.INPUT * len(inputs))(*inputs)
        return int(self.user32.SendInput(len(inputs), array, self._ctypes.sizeof(self.INPUT)))

    def _send(self, inputs: list[Any], gate: ActionGate, token: int) -> None:
        """Send one batch. Windows never puts other input inside a batch, and Stop waits for a batch already started."""

        def deliver() -> None:
            sent = self._deliver(inputs)
            if sent != len(inputs):
                self._release([item for item in inputs[sent:] if self._is_release(item)])
                raise ComputerUseError(INPUT_REFUSED)
            self.delivered += 1

        gate.run(token, deliver)

    def _is_release(self, item: Any) -> bool:
        if item.type == 0:
            return bool(item.union.mi.dwFlags & (0x0004 | 0x0010))
        return bool(item.union.ki.dwFlags & 0x0002)

    def _release(self, inputs: list[Any]) -> None:
        """Let go of what is held. This is the only input that may follow Stop."""
        for _ in range(3):
            if not inputs:
                return
            inputs = inputs[self._deliver(inputs):]
            if inputs:
                time.sleep(0.02)
        if inputs:
            raise ComputerUseError(STILL_HELD)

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
        down, up = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010)}.get(button, (0x0002, 0x0004))
        presses = [self._mouse(x, y, flag) for _ in range(max(1, count)) for flag in (down, up)]
        self._send([self._mouse(x, y, 0), *presses], gate, token)

    def drag(self, x: int, y: int, x2: int, y2: int, gate: ActionGate, token: int) -> None:
        self._send([self._mouse(x, y, 0), self._mouse(x, y, 0x0002)], gate, token)
        try:
            steps = 8
            for index in range(1, steps + 1):
                ix = int(round(x + (x2 - x) * index / steps))
                iy = int(round(y + (y2 - y) * index / steps))
                self._send([self._mouse(ix, iy, 0)], gate, token)
                gate.wait(0.01, token)  # apps start a drag only after they have seen the pointer move
            self._send([self._mouse(x2, y2, 0x0004)], gate, token)
        except BaseException:
            # Let go where the drag began, so what was being dragged is not dropped somewhere new.
            self._release([self._mouse(x, y, 0), self._mouse(x, y, 0x0004)])
            raise

    def scroll(self, x: int, y: int, dx: int, dy: int, gate: ActionGate, token: int) -> None:
        self._send([self._mouse(x, y, 0)], gate, token)
        if dy:
            gate.check(token)
            self._send([self._mouse(x, y, 0x0800, int(dy) * 120)], gate, token)
        if dx:
            gate.check(token)
            self._send([self._mouse(x, y, 0x01000, int(dx) * 120)], gate, token)

    def _keys_for(self, name: str) -> list[int]:
        """The virtual keys that produce one named key, with Shift or AltGr first when the layout needs it."""
        if name in VIRTUAL_KEYS:
            return [VIRTUAL_KEYS[name]]
        if len(name) == 1:
            scanned = int(self.user32.VkKeyScanW(name))
            if scanned != -1 and scanned & 0xFF != 0xFF:
                state = scanned >> 8
                held = [vk for bit, vk in ((1, 0x10), (2, 0x11), (4, 0x12)) if state & bit]
                return [*held, scanned & 0xFF]
            if name.isascii() and name.isalnum():
                return [ord(name.upper())]  # layouts such as Russian have no key for a Latin letter
        raise ComputerUseError(f"Key is not supported: {name[:20]}")

    def _key_event(self, vk: int, up: bool = False) -> Any:
        item = self.INPUT()
        item.type = 1
        item.union.ki.wVk = vk
        item.union.ki.wScan = self.user32.MapVirtualKeyW(vk, 0)
        item.union.ki.dwFlags = (0x0002 if up else 0) | (0x0001 if vk in EXTENDED_KEYS else 0)
        return item

    def _unit_event(self, unit: int, up: bool = False) -> Any:
        item = self.INPUT()
        item.type = 1
        item.union.ki.wScan = unit
        item.union.ki.dwFlags = 0x0004 | (0x0002 if up else 0)  # UNICODE
        return item

    def type_text(self, text: str, gate: ActionGate, token: int) -> None:
        for kind, values in typing_units(text):
            make = self._key_event if kind == "key" else self._unit_event
            self._send([make(value, up) for value in values for up in (False, True)], gate, token)

    def key(self, combo: tuple[str, ...], gate: ActionGate, token: int) -> None:
        vks = list(dict.fromkeys(vk for name in combo for vk in self._keys_for(name)))
        self._send(
            [self._key_event(vk) for vk in vks] + [self._key_event(vk, True) for vk in reversed(vks)], gate, token,
        )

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

    def _describe(self, hwnd: int | None) -> dict[str, Any]:
        if not hwnd:
            return {"id": "", "title": "", "active": False}
        length = self.user32.GetWindowTextLengthW(hwnd)
        buffer = self._ctypes.create_unicode_buffer(length + 1)
        self.user32.GetWindowTextW(hwnd, buffer, length + 1)
        return {"id": str(int(hwnd)), "title": buffer.value[:200], "active": hwnd == self.user32.GetForegroundWindow()}

    def active_window(self) -> dict[str, Any]:
        return self._describe(self.user32.GetForegroundWindow())

    def window_at(self, x: int, y: int) -> dict[str, Any]:
        hwnd = self.user32.WindowFromPoint(self.POINT(x, y))
        return self._describe(self.user32.GetAncestor(hwnd, 2) if hwnd else None)  # GA_ROOT

    def redraws_by_itself(self, x: int, y: int) -> bool:
        if super().redraws_by_itself(x, y):
            return True
        root = self.user32.GetAncestor(self.user32.WindowFromPoint(self.POINT(x, y)), 2)  # GA_ROOT
        if not root:
            return False
        name = self._ctypes.create_unicode_buffer(64)
        self.user32.GetClassNameW(root, name, 64)
        return name.value in TASKBAR_CLASSES  # its clock ticks

    def _recipient(self, control: dict[str, Any]) -> dict[str, Any]:
        if control.get("hwnd"):
            root = self.user32.GetAncestor(control["hwnd"], 2)  # GA_ROOT
            return {**control, "window_id": str(root or "")}
        return control or {"name": "", "role": ""}

    def focused_control(self) -> dict[str, Any]:
        return self._recipient(self._accessibility.focused_control()) if self._accessibility else {}

    def control_at(self, x: int, y: int) -> dict[str, Any]:
        if self._accessibility is None:
            return {"name": "", "role": ""}
        return self._recipient(self._accessibility.control_at(x, y))

    def _came_forward(self, target: int) -> bool:
        deadline = time.monotonic() + 0.5
        while True:
            if self.user32.GetForegroundWindow() == target:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.02)

    def focus(self, title: str | None, window_id: str | None, gate: ActionGate, token: int) -> dict[str, Any]:
        gate.check(token)
        target = 0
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
        if not target or not self.user32.IsWindow(target):
            raise ComputerUseError("Window was not found")
        if self.user32.IsIconic(target):
            self.user32.ShowWindow(target, 9)  # SW_RESTORE would also shrink a maximized window
        self.user32.SetForegroundWindow(target)
        if not self._came_forward(target):
            # Windows refuses a background process. Sharing the front window's input state for a moment allows it.
            gate.check(token)
            front = self.user32.GetWindowThreadProcessId(self.user32.GetForegroundWindow(), None)
            own = self.user32.GetWindowThreadProcessId(target, None)
            attached = bool(front and own and front != own and self.user32.AttachThreadInput(own, front, True))
            try:
                self.user32.BringWindowToTop(target)
                self.user32.SetForegroundWindow(target)
            finally:
                if attached:
                    self.user32.AttachThreadInput(own, front, False)
            if not self._came_forward(target):
                raise ComputerUseError(f"Windows did not let “{self._describe(target)['title'][:80]}” come to the front")
        self.delivered += 1
        return self._describe(target)


class _Accessibility:
    """Windows UI Automation. Read name, role, bounds and runtime ID from one IUIAutomationElement."""

    ROLES = {
        50000: "button", 50002: "check box", 50004: "text field",
        50005: "link", 50006: "graphic", 50007: "list item", 50011: "menu item", 50013: "radio button",
        50019: "tab", 50020: "text", 50024: "tree item", 50030: "document", 50031: "button", 50032: "window",
    }

    def __init__(self, ctypes: Any, wintypes: Any) -> None:
        from uuid import UUID

        self.ctypes, self.POINT, self.RECT = ctypes, wintypes.POINT, wintypes.RECT
        guid = ctypes.c_byte * 16
        self.clsid = guid.from_buffer_copy(UUID("ff48dba4-60ef-4201-aa87-54103eef594e").bytes_le)
        self.iid = guid.from_buffer_copy(UUID("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee").bytes_le)
        self.ole32 = ctypes.WinDLL("ole32")
        self.oleaut32 = ctypes.WinDLL("oleaut32")
        pointer, result = ctypes.c_void_p, ctypes.c_long
        for function, returns, args in (
            (self.ole32.CoInitializeEx, result, [pointer, wintypes.DWORD]),
            (self.ole32.CoUninitialize, None, []),
            (self.ole32.CoCreateInstance, result, [pointer, pointer, wintypes.DWORD, pointer, pointer]),
            (self.oleaut32.SysFreeString, None, [pointer]),
            (self.oleaut32.SafeArrayGetLBound, result, [pointer, wintypes.UINT, pointer]),
            (self.oleaut32.SafeArrayGetUBound, result, [pointer, wintypes.UINT, pointer]),
            (self.oleaut32.SafeArrayAccessData, result, [pointer, pointer]),
            (self.oleaut32.SafeArrayUnaccessData, result, [pointer]),
            (self.oleaut32.SafeArrayDestroy, result, [pointer]),
        ):
            function.restype, function.argtypes = returns, args

    def _method(self, obj, slot, *types):
        c = self.ctypes
        table = c.cast(obj, c.POINTER(c.POINTER(c.c_void_p))).contents
        return c.WINFUNCTYPE(c.c_long, c.c_void_p, *types)(table[slot])

    def _release(self, obj):
        if obj.value:
            self._method(obj, 2)(obj)  # IUnknown::Release

    def _get(self, obj, slot, result, *args):
        c = self.ctypes
        value = result()
        read = self._method(obj, slot, *(type(arg) for arg in args), c.POINTER(result))
        if read(obj, *args, c.byref(value)) != 0:
            raise ComputerUseError("Could not read the Windows control")
        return value

    def _runtime_id(self, element) -> tuple[int, ...]:
        c, api = self.ctypes, self.oleaut32
        array = self._get(element, 4, c.c_void_p)  # GetRuntimeId, SAFEARRAY of int
        if not array.value:
            return ()
        try:
            low, high, data = c.c_long(), c.c_long(), c.POINTER(c.c_int)()
            if (api.SafeArrayGetLBound(array, 1, c.byref(low)) or api.SafeArrayGetUBound(array, 1, c.byref(high))
                    or api.SafeArrayAccessData(array, c.byref(data))):
                return ()
            try:
                return tuple(data[:high.value - low.value + 1])
            finally:
                api.SafeArrayUnaccessData(array)
        finally:
            api.SafeArrayDestroy(array)

    def _name(self, element) -> str:
        c = self.ctypes
        text = self._get(element, 23, c.c_void_p)  # CurrentName, never the value of an edit box
        try:
            return c.wstring_at(text.value) if text.value else ""
        finally:
            self.oleaut32.SysFreeString(text)

    def _describe(self, automation, element) -> dict[str, Any]:
        c = self.ctypes
        pid = self._get(element, 20, c.c_int).value  # CurrentProcessId
        kind = self._get(element, 21, c.c_int).value  # CurrentControlType
        bounds = self._get(element, 43, self.RECT)  # CurrentBoundingRectangle
        stable = self._runtime_id(element)
        # Virtual controls have no HWND. Walk to their host, noting the enclosing document if present.
        document = stable if kind == 50030 else None
        seen = {stable}
        current, walker = element, c.c_void_p()
        try:
            hwnd = self._get(current, 36, c.c_void_p).value  # CurrentNativeWindowHandle
            if not hwnd:
                walker = self._get(automation, 16, c.c_void_p)  # RawViewWalker
            while not hwnd and walker.value:
                parent = self._get(walker, 3, c.c_void_p, current)  # GetParentElement
                if current is not element:
                    self._release(current)
                current = parent
                if not current.value:
                    break
                parent_id = self._runtime_id(current)
                if not parent_id or parent_id in seen:
                    return {}  # no reliable path to a host window
                seen.add(parent_id)
                if document is None and self._get(current, 21, c.c_int).value == 50030:
                    document = parent_id
                hwnd = self._get(current, 36, c.c_void_p).value
        finally:
            if current is not element:
                self._release(current)
            self._release(walker)
        return {"id": (pid, stable) if pid and stable and hwnd else None, "hwnd": hwnd,
                "name": self._name(element), "role": self.ROLES.get(kind, ""), "native_role": kind,
                "bounds": (bounds.left, bounds.top, bounds.right, bounds.bottom), "document_generation": document}

    def _control(self, point=None) -> dict[str, Any]:
        c, ole = self.ctypes, self.ole32
        started = ole.CoInitializeEx(None, 0)
        automation, element = c.c_void_p(), c.c_void_p()
        try:
            if ole.CoCreateInstance(self.clsid, None, 1, self.iid, c.byref(automation)) or not automation.value:
                return {}
            # ElementFromPoint and GetFocusedElement on the calling thread's IUIAutomation.
            element = (self._get(automation, 7, c.c_void_p, point) if point is not None
                       else self._get(automation, 8, c.c_void_p))
            return self._describe(automation, element) if element.value else {}
        except ComputerUseError:
            return {}
        finally:
            self._release(element)
            self._release(automation)
            if started >= 0:
                ole.CoUninitialize()

    def focused_control(self) -> dict[str, Any]:
        return self._control()

    def control_at(self, x: int, y: int) -> dict[str, Any]:
        return self._control(self.POINT(x, y))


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
    if sys.platform == "win32":
        try:
            return WindowsDriver()
        except Exception:
            return UnavailableDriver("Windows desktop control could not start")
    if selected == "mac" and sys.platform != "darwin":
        return UnavailableDriver("Mac desktop control is only available on a Mac")
    if sys.platform == "darwin":
        try:
            from davellm_computer_mac import MacDriver
            driver = MacDriver()
            driver.request_access()
            return driver
        except Exception:
            return UnavailableDriver("Mac desktop control could not start")
    return UnavailableDriver("Computer Use desktop control is available on Windows and Mac. This host reports capability and does not crash.")


def _expected(window: Mapping[str, Any], control: Mapping[str, Any], point: tuple[int, int] | None) -> ExpectedWindow:
    window_id = str(window.get("id") or "")
    return ExpectedWindow(window_id, str(window.get("title") or ""), point, _identity(control, window_id, point),
                          window.get("document_generation"))


def _around() -> list[tuple[int, int]]:
    """Steps away from a missed click: a wide look first, nearest first, then between its columns.

    The second look is for a control of which only a strip shows, and a slow app is asked about the likely places first.
    """
    down, wide, narrow = (range(-96, NEARBY_REACH, step) for step in (12, 32, 12))
    looks = (wide, [dx for dx in narrow if dx not in wide])
    return [step for across in looks for step in sorted(
        ((dx, dy) for dx in across for dy in down if (dx, dy) != (0, 0)), key=lambda step: step[0] ** 2 + step[1] ** 2)]


class ComputerRuntime:
    """Process-wide driver and stop gate, plus the log of the run that holds the desktop now."""

    def __init__(self, driver: ComputerDriver | None = None) -> None:
        self.driver = driver or select_driver()
        self.gate = ActionGate()
        self.log = RunLog()
        self._lock = threading.Lock()

    def begin(self, log: RunLog) -> None:
        """Hand the desktop to a new run. Anything still running for the last one fails its next gate check."""
        self.gate.reset()
        log.zoom = None
        log.expected = log.drop = log.described = None
        log.focused = UNREAD_WINDOW
        log.review_failure = ""
        self.log = log

    def stop(self) -> None:
        self.gate.stop()

    def capability(self) -> dict[str, Any]:
        payload = self.driver.capability()
        payload["stopped"] = self.gate.stopped
        return payload

    def capture(self) -> Frame:
        log, token = self.log, self.gate.token()
        active = self.driver.active_window()
        try:
            focused = None if log.mode == "observe" else _read_desktop(self.driver.focused_control, CONTROL_NAME_SECONDS)
        except TimeoutError:
            focused = None
        target = _expected(active, focused or {}, None)
        frame = self.driver.capture(log.monitor_id)
        self.gate.check(token)
        with self._lock:
            log.frame, log.active, log.focused = frame, active, target
            log.frame_number += 1
        return frame

    def look(self) -> Look:
        """A new screenshot, with the windows that are open."""
        frame = self.capture()
        titles = ((str(item["id"]), str(item["title"])) for item in self.driver.windows())
        return Look(frame, str(self.log.active.get("id") or ""), frozenset(
            item for item in titles if not OWN_WINDOW.match(item[1])
        ))

    def same_screen(self, before: Look, after: Look) -> bool:
        """True when nothing changed except places that redraw by themselves.

        Windows are compared too: one that closes over DaveLLM leaves only DaveLLM's own pixels behind.
        """
        old, new = before.frame, after.frame
        size = new.scaled_height, new.scaled_width
        if (before.active, before.windows, old.monitor) != (after.active, after.windows, new.monitor):
            return False
        if size != (old.scaled_height, old.scaled_width):
            return False
        if old.rgb == new.rgb:
            return True
        first, second = (np.frombuffer(frame.rgb, dtype=np.uint8).reshape(*size, 3) for frame in (old, new))
        changed = (first != second).any(axis=2)

        def by_itself(across: int, down: int) -> bool:
            return self.driver.redraws_by_itself(*map_point(across + 0.5, down + 0.5, new, "scaled"))

        down, across = np.nonzero(changed)
        for tile in np.unique(down // CHANGE_TILE * size[1] + across // CHANGE_TILE):
            top, left = (int(part) * CHANGE_TILE for part in divmod(tile, size[1]))
            bottom, right = min(top + CHANGE_TILE, size[0]), min(left + CHANGE_TILE, size[1])
            if all(by_itself(x, y) for x in (left, right - 1) for y in (top, bottom - 1)):
                continue  # the whole tile lies in a window that redraws by itself
            # A window edge crosses this tile, so each changed pixel is looked up.
            rows, columns = np.nonzero(changed[top:bottom, left:right])
            if not all(by_itself(left + int(x), top + int(y)) for x, y in zip(columns, rows)):
                return False
        return True

    def zoomed(self) -> Frame:
        """The close-up that was asked for. It becomes the picture that points are read on."""
        log, token = self.log, self.gate.token()
        region, log.zoom = log.zoom, None
        frame = self.driver.capture((log.frame or self.capture()).monitor.id, region)
        self.gate.check(token)
        with self._lock:
            log.frame = frame
            log.frame_number += 1
        return frame

    def shown(self, number: int) -> None:
        """Note that the newest picture went to the model as `number`. A whole screenshot replaces all before it."""
        log = self.log
        if log.frame is not None:
            log.pictures = {**(log.pictures if log.frame.region else {}), number: log.frame}

    def frame_for(self, arguments: Mapping[str, Any]) -> Frame:
        """The picture a point was read on: the newest, unless the model names the whole one behind a close-up."""
        number = arguments.get("screenshot")
        if number is None:
            return self.log.frame or self.capture()
        if number not in self.log.pictures:
            raise ComputerUseError(
                f"Screenshot {number} is no longer what is on the screen. Read the point from the newest one. Nothing was sent."
            )
        return self.log.pictures[number]

    def _label_at(self, point: tuple[int, int], seconds: float) -> str:
        """The control's name, or nothing when the app does not answer in time."""
        try:
            label = _read_desktop(lambda: self.driver.control_at(*point).get("name"),
                                  max(0.05, min(seconds, CONTROL_NAME_SECONDS)))
        except TimeoutError:
            return ""
        return str(label or "")

    def _compare(self, wanted: Expectation, label: Callable[[], str]) -> tuple[list[str], list[str]]:
        """What holds and what does not, in words."""
        yes: list[str] = []
        no: list[str] = []
        if wanted.window:
            front = self.driver.active_window()
            title = str(front.get("title") or "")[:80] or "nothing"
            if _names_window(wanted.window, front):
                yes.append(f"“{title}” is in front")
            else:
                no.append(f"“{wanted.window[:80]}” did not come to the front, “{title}” is there")
        if wanted.gone:
            if any(_names_window(wanted.gone, item) for item in self.driver.windows()):
                no.append(f"“{wanted.gone[:80]}” is still open")
            else:
                yes.append(f"“{wanted.gone[:80]}” is closed")
        if wanted.label:
            name = label()
            if _bears_label(wanted.label, name):
                yes.append(f"the control there is “{name[:80]}”")
            else:
                no.append(f"the control there is “{name[:80] or 'unnamed'}”, not “{wanted.label[:80]}”")
        return yes, no

    def already(self, wanted: Expectation) -> Outcome | None:
        """A result that holds before the input is sent says nothing about the input."""
        yes, no = self._compare(wanted, lambda: self.log.label or "")
        return None if no else Outcome("already", " and ".join(yes))

    def await_result(
        self, wanted: Expectation, seconds: float, token: int, interrupted: Callable[[], bool] = lambda: False,
        new: bool = False,
    ) -> Outcome:
        """Wait until the named result is there, the time is up, or the run is paused. Stop raises at once.

        With `new`, a label that is there at once and looks as it did before the last input is not enough: it has to
        change first. An action needs no `new`, because `already` read the label before the input.
        """
        began, old = time.monotonic(), None
        while True:
            self.gate.check(token)
            left = seconds - (time.monotonic() - began)
            yes, no = self._compare(wanted, lambda: self._label_at(wanted.point or (0, 0), left))
            waited = round(time.monotonic() - began, 2)
            if new and old is None:
                old = [] if no or not wanted.label or self._changed_at(wanted.point or (0, 0)) else yes
            if not no and yes != old:
                return Outcome("met", " and ".join(yes), waited)
            if no:
                old = []  # it was gone for a moment, so what comes now is new
            if interrupted():
                return Outcome("interrupted", "the run was paused first", waited)
            if waited >= seconds and not no:
                return Outcome("already", " and ".join(yes) + ", with no sign that it changed since before the last input", waited)
            if waited >= seconds:
                return Outcome("timed_out", " and ".join(no), waited)
            self.gate.wait(min(EXPECT_POLL_SECONDS, seconds - waited), token)

    def _whole_screen(self) -> Frame | None:
        """A picture to compare with. The model never sees it, and a run does not fail for want of it."""
        try:
            return self.driver.capture(self.log.frame.monitor.id if self.log.frame else None)
        except Exception:
            return None

    def _changed_at(self, point: tuple[int, int]) -> bool:
        """Whether the screen around a point differs from before the last input. Without any input there is no before."""
        if not self.log.sent:
            return True
        old, new = self.log.before, self._whole_screen()
        if old is None or new is None:
            return False
        if old.monitor != new.monitor or len(old.rgb) != len(new.rgb) or not new.shows(*point):
            return True
        across, down = int((point[0] - new.left) * new.scale_x), int((point[1] - new.top) * new.scale_y)
        near = np.s_[max(0, down - LABEL_REACH[1]):down + LABEL_REACH[1], max(0, across - LABEL_REACH[0]):across + LABEL_REACH[0]]
        first, second = (np.frombuffer(frame.rgb, dtype=np.uint8).reshape(new.scaled_height, new.scaled_width, 3)[near] for frame in (old, new))
        return not np.array_equal(first, second)

    def point(self, arguments: Mapping[str, Any], x: str = "x", y: str = "y") -> tuple[int, int]:
        frame, space = self.frame_for(arguments), self.log.space
        across, down = float(arguments[x]), float(arguments[y])
        require_on_scale(across, down, frame, space)
        return map_point(across, down, frame, space)

    def _target(self, point: tuple[int, int] | None,
                window: Mapping[str, Any] | None = None) -> tuple[ExpectedWindow, dict[str, str]]:
        if window is None:
            window = self.driver.window_at(*point) if point else self.driver.active_window()
        try:
            control = (self.driver.control_at(*point) if point else self.driver.focused_control()) or {}
        except Exception:
            control = {}  # distinguish an unreadable control from a missing window
        target = _expected(window, control, point)
        return target, {"name": str(control.get("name") or ""), "role": str(control.get("role") or "")}

    def expect(self, name: str, arguments: Mapping[str, Any], seconds: float = CONTROL_NAME_SECONDS) -> dict[str, str]:
        """Freeze the same evidence used to judge this proposal. Only labels go to classification."""
        log = self.log
        system = name == "computer.key" and self.driver.keys.system(normalize_combo(str(arguments.get("keys") or "")))
        log.expected, log.drop, log.label, log.role = None, None, None, ""
        control = {"name": "", "role": ""}
        if name in KEYBOARD_TOOLS and not system:
            log.expected = log.focused
        if name not in POINT_TOOLS:
            return control
        log.expected = UNREAD_WINDOW
        try:
            points = [self.point(arguments)]
            if name == "computer.drag":
                points.append(self.point(arguments, "x2", "y2"))
        except (ComputerUseError, KeyError, TypeError, ValueError):
            return {}  # the tool reports the same problem when it runs
        # Both reads share one deadline. Keep a known window even if the control lookup times out.
        deadline = time.monotonic() + seconds
        windows = _read_desktop(lambda: [self.driver.window_at(*point) for point in points], seconds)
        if not windows or not all(windows):
            return control
        log.expected = _expected(windows[0], {}, points[0])
        targets = _read_desktop(lambda: [self._target(p, w) for p, w in zip(points, windows)],
                                max(0.0, deadline - time.monotonic()))
        if targets:
            log.expected, control = targets[0]
            log.label, log.role = control["name"], control["role"]
            if len(targets) == 2:
                log.drop, end = targets[1]
                control["drop"] = end["name"]
        return control

    def nearby(self, arguments: Mapping[str, Any]) -> tuple[int, int] | None:
        """Where the control a missed click names really is, on the scale of the whole screenshot.

        The next picture is the whole screen, so that holds for a click read on a close-up too.
        Read only. It looks around the point within `NEARBY_REACH`, in the same window, for at most `NEARBY_SECONDS`.
        """
        target, deadline = str(arguments.get("target") or ""), time.monotonic() + NEARBY_SECONDS
        try:
            frame, (x, y) = self.frame_for(arguments), self.point(arguments)
            window = self.driver.window_at(x, y).get("id")

            def there(across: int, down: int) -> bool:
                return time.monotonic() < deadline and bears_name(target, self.driver.control_at(across, down))

            found = next(((x + dx, y + dy) for dx, dy in _around() if there(x + dx, y + dy)), None)
            if found is None or self.driver.window_at(*found).get("id") != window:
                return None

            def edge(dx: int, dy: int) -> int:
                """How far the control goes on in one direction."""
                far = 0
                while far < NEARBY_REACH and there(found[0] + (far + NEARBY_STEP) * dx, found[1] + (far + NEARBY_STEP) * dy):
                    far += NEARBY_STEP
                return far

            middle = (found[0] + (edge(1, 0) - edge(-1, 0)) // 2, found[1] + (edge(0, 1) - edge(0, -1)) // 2)
        except (ComputerUseError, KeyError, TypeError, ValueError):
            return None
        if frame.region:
            frame = next((held for held in self.log.pictures.values() if not held.region), None)
            if frame is None:
                return None
        width, height = (GRID, GRID) if self.log.space == "grid" else (frame.scaled_width, frame.scaled_height)
        across = round((middle[0] - frame.left) * width / max(1, frame.physical_width))
        down = round((middle[1] - frame.top) * height / max(1, frame.physical_height))
        return (across, down) if 0 <= across <= width and 0 <= down <= height else None

    def return_to_expected(self, token: int, point: tuple[int, int] | None,
                           drop: tuple[int, int] | None) -> ActionGate | _ReviewedGate:
        """Restore focus after approval, then verify the original targets at each driver batch."""
        expected, end = self.log.expected, self.log.drop
        self.log.expected = self.log.drop = None
        if expected is None:
            if self.log.review_required:
                raise TargetChanged()
            return self.gate
        if expected is UNREAD_WINDOW:
            self.log.review_required = True
            raise ComputerUseError("The desktop did not say which window this would go to, so nothing was sent.")
        targets = (expected, end) if end else (expected,)
        if any(OWN_WINDOW.match(target.title) for target in targets):
            raise ComputerUseError(OWN_WINDOW_REFUSED)
        if (expected.point != point or (end.point if end else None) != drop
                or any(target.control is None for target in targets)):
            raise TargetChanged()

        def current() -> dict[str, Any]:
            read = (lambda: self.driver.window_at(*point)) if point else self.driver.active_window
            try:
                window = _read_desktop(read, CONTROL_NAME_SECONDS)
            except TimeoutError:
                window = None
            self.gate.check(token)
            if not window or not window.get("id"):
                raise TargetChanged()
            return window

        now = current()
        if str(now.get("id") or "") != expected.id and OWN_WINDOW.match(str(now.get("title") or "")):
            try:
                self.driver.focus(None, expected.id, self.gate, token)
            except StoppedError:
                raise
            except Exception:
                raise TargetChanged("The original window could not be restored.") from None
            self.driver.delivered = 0  # restoring focus sent none of the proposed action
            now = current()
        if str(now.get("id") or "") != expected.id:
            raise TargetChanged(
                f"“{expected.title or 'The window'}” is no longer where this would go. "
                f"“{now.get('title') or 'something else'}” is. Nothing was sent. Look at the new screenshot."
            )

        def verify() -> bool:
            return all(self._target(target.point)[0] == target for target in targets)

        return _ReviewedGate(self.gate, verify)

    def record(self, action: ActionRecord) -> ActionRecord:
        with self._lock:
            self.log.history.append(action)
        return action


NEARBY_REACH = 100  # screen pixels (points on a Mac) around a missed click in which its control is looked for
NEARBY_STEP = 8
NEARBY_SECONDS = 1.0
POINT_TOOLS = frozenset({"computer.move", "computer.click", "computer.drag", "computer.scroll"})
KEYBOARD_TOOLS = frozenset({"computer.type", "computer.key"})
RUNTIME = ComputerRuntime(UnavailableDriver("Computer Use is off"))


def configure_runtime(enabled: bool, driver_name: str | None = None) -> ComputerRuntime:
    global RUNTIME
    driver = select_driver(driver_name) if enabled else UnavailableDriver("Computer Use is off")
    RUNTIME = ComputerRuntime(driver)
    return RUNTIME


def _observe(runtime: ComputerRuntime, name: str, args: dict[str, Any], window: str, token: int) -> dict[str, Any]:
    if name == "computer.screenshot":
        if args.get("monitor") is not None:
            previous, runtime.log.monitor_id = runtime.log.monitor_id, int(args["monitor"])
            try:
                frame = runtime.capture()
            except ComputerUseError:
                runtime.log.monitor_id = previous
                raise
        else:
            frame = runtime.capture()
        runtime.record(ActionRecord(name, args, window=window, result="captured", preview="Captured the screen"))
        return {"ok": True, **frame.metadata(), "window": window}
    if name == "computer.windows":
        listing = runtime.driver.windows()
        runtime.record(ActionRecord(name, args, window=window, result=f"{len(listing)} windows", preview="Listed windows"))
        return {"ok": True, "windows": listing}
    if name == "computer.active_window":
        active = runtime.driver.active_window()
        runtime.record(ActionRecord(name, args, window=window, result="inspected", preview="Read the active window"))
        return {"ok": True, **active}
    if name == "computer.zoom":
        frame, space = runtime.frame_for(args), runtime.log.space
        corners = [float(args[key]) for key in ("x", "y", "x2", "y2")]
        for corner in (corners[:2], corners[2:]):
            require_on_scale(*corner, frame, space)
        runtime.log.zoom = zoom_region(*corners, frame, space)
        _left, _top, width, height = runtime.log.zoom
        runtime.record(ActionRecord(name, args, window=window, result=f"{width} by {height} pixels", preview="Looked closer"))
        return {"ok": True, "width": width, "height": height}
    point = runtime.point(args) if args.get("x") is not None and args.get("y") is not None else None
    wanted = expectation_from(args, point)
    seconds = float(args.get("seconds") or (EXPECT_WAIT_SECONDS if wanted else 0.5))
    if seconds < 0 or seconds > WAIT_MAX_SECONDS:
        raise ComputerUseError("Wait is outside the allowed range")
    if wanted is not None:
        outcome = runtime.await_result(wanted, seconds, token, new=True)
        runtime.record(ActionRecord(name, args, window=window, result=f"waited {outcome.seconds}s",
                                    preview="Waited for a result", expected=outcome))
        return {"ok": True, "waited": outcome.seconds, "expected": outcome.status, "observed": outcome.text}
    runtime.gate.wait(seconds, token)
    runtime.record(ActionRecord(name, args, window=window, result=f"waited {seconds}s", preview=f"Waited {seconds} seconds"))
    return {"ok": True, "waited": seconds}


def run_computer_tool(name: str, params: Mapping[str, Any]) -> dict[str, Any]:
    runtime = RUNTIME
    token = runtime.gate.token()
    args = dict(params)
    try:
        window = str(runtime.driver.active_window().get("title") or "")
    except Exception:
        window = ""
    if name in OBSERVE_TOOLS:
        return _observe(runtime, name, args, window, token)
    if name not in ACTION_TOOLS:
        raise ComputerUseError("Unknown Computer Use tool")

    classification, runtime.log.described = runtime.log.described or classify_action(name, args, keys=runtime.driver.keys), None
    # On the timeline before any input, so an action that is cut short still shows.
    action = runtime.record(ActionRecord(
        name, args, window=window, consequential=classification["consequential"],
        preview=classification["summary"], status="running", role=runtime.log.role if name in POINT_TOOLS else "",
    ))
    driver, typed = runtime.driver, 0
    driver.delivered = 0
    try:
        point = None
        if name in POINT_TOOLS:
            point = action.screen_x, action.screen_y = runtime.point(args)
        if name == "computer.drag":
            action.screen_x2, action.screen_y2 = runtime.point(args, "x2", "y2")
        text = str(args.get("text") or "")
        combo = normalize_combo(str(args.get("keys") or args.get("key") or ""))
        if name == "computer.type":
            if not text or len(text) > TYPE_MAX_CHARS:
                raise ComputerUseError("Typed text is empty or too long")
            typed = len(typing_units(text))
        if name == "computer.key":
            if not combo:
                raise ComputerUseError("Key combo is empty")
            validate_combo(combo)
        action.expectation = expectation_from(args, point)
        drop = (action.screen_x2, action.screen_y2) if name == "computer.drag" else None
        if runtime.log.mode and runtime.log.expected is None:
            if name != "computer.focus" and not (name == "computer.key" and driver.keys.system(combo)):
                raise TargetChanged()
        before = runtime._whole_screen()  # ahead of the last look at the target, so that no time passes after it
        gate = runtime.return_to_expected(token, point, drop)
        try:
            action.window = str(driver.active_window().get("title") or "")
        except Exception:
            raise TargetChanged() from None
        if action.expectation is not None:
            action.expected = runtime.already(action.expectation)
        driver.delivered = 0
        runtime.log.sent, runtime.log.before = True, before
        if name == "computer.move":
            driver.move(*point, gate, token)
            action.result = f"moved to {point[0]},{point[1]}"
        elif name == "computer.click":
            button, count = str(args.get("button") or "left"), int(args.get("count") or 1)
            driver.click(*point, button, count, gate, token)
            action.result = f"{button} click x{count} at {point[0]},{point[1]}"
        elif name == "computer.drag":
            driver.drag(*point, action.screen_x2, action.screen_y2, gate, token)
            action.result = f"dragged {point[0]},{point[1]} to {action.screen_x2},{action.screen_y2}"
        elif name == "computer.scroll":
            driver.scroll(*point, int(args.get("dx") or 0), int(args.get("dy") or 0), gate, token)
            action.result = f"scrolled dx={args.get('dx') or 0} dy={args.get('dy') or 0}"
        elif name == "computer.type":
            driver.type_text(text, gate, token)
            action.result = f"typed {typed} characters"
            if args.get("submit") is True:
                driver.key(("enter",), gate, token)
                action.result += " and pressed enter"
        elif name == "computer.key":
            driver.key(combo, gate, token)
            action.result = "pressed " + driver.keys.label(combo)
        else:
            focused = driver.focus(args.get("title"), args.get("id"), runtime.gate, token)
            action.window = str(focused.get("title") or window)
            action.result = f"focused {action.window}"
    except Exception as exc:
        if isinstance(exc, TargetChanged):
            runtime.log.review_required = True
            runtime.log.review_failure = str(exc)
        stopped = isinstance(exc, StoppedError)
        reason = "stopped" if stopped else str(exc) if isinstance(exc, ComputerUseError) else COMPUTER_TOOL_FAILURE
        if not driver.delivered:
            action.status = "stopped" if stopped else "failed"
            action.result = "stopped before anything was sent" if stopped else reason
        elif typed:
            action.status = "partial"
            action.result = f"typed {min(driver.delivered, typed)} of {typed} characters, then {reason}"
        else:
            action.status = "partial"
            action.result = f"partly done, then {reason}"
        raise
    action.status = "done"

    payload = {
        "ok": True,
        "action": name,
        "result": action.result,
        "window": action.window,
        "screen_x": action.screen_x,
        "screen_y": action.screen_y,
        "consequential": action.consequential,
        "preview": action.preview,
    }
    if action.screen_x2 is not None:
        payload["screen_x2"] = action.screen_x2
        payload["screen_y2"] = action.screen_y2
    if action.screen_x is not None and action.screen_y is not None:
        payload["frame_x"], payload["frame_y"] = frame_point(
            action.screen_x, action.screen_y, runtime.frame_for(args),
        )
    return payload


def thumbnail_png(frame: Frame, max_edge: int = 480) -> bytes:
    rgb, width, height = scale_rgb(frame.rgb or b"", frame.scaled_width, frame.scaled_height, max_edge) if frame.rgb else (b"", 0, 0)
    if not rgb:
        return frame.png
    return encode_png(rgb, width, height)


def png_data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")
