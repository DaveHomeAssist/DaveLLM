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
# Combos that send, close, delete, or open a system runner. Compared after normalize_combo.
CONSEQUENTIAL_COMBOS = frozenset({
    ("enter",),
    ("return",),
    ("ctrl", "enter"),
    ("ctrl", "return"),
    ("alt", "f4"),
    ("win", "r"),
    ("meta", "r"),
    ("shift", "delete"),
    ("shift", "del"),
    ("delete",),
    ("del",),
    ("ctrl", "w"),
    ("ctrl", "shift", "esc"),
    ("ctrl", "alt", "delete"),
    ("ctrl", "alt", "del"),
    ("win", "x"),
    ("meta", "x"),
    ("alt", "space"),
})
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
}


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
        parts = [part for part in keys.replace("-", "+").split("+") if part.strip()]
    else:
        parts = [str(part) for part in keys]
    normalized = []
    for part in parts:
        token = KEY_ALIASES.get(part.strip().lower(), part.strip().lower())
        if token:
            normalized.append(token)
    return tuple(normalized)


def classify_action(name: str, arguments: Mapping[str, Any] | None) -> dict[str, Any]:
    """Return whether an action is consequential and a plain preview sentence."""
    args = dict(arguments or {})
    intent = str(args.get("intent") or "routine").strip().lower()
    target = str(args.get("target") or "").strip()
    consequential = intent in HIGH_RISK_INTENTS
    reasons: list[str] = []
    if consequential:
        reasons.append(f"intent {intent}")
    if name == "computer.key":
        combo = normalize_combo(args.get("keys") or args.get("key") or "")
        if combo in CONSEQUENTIAL_COMBOS:
            consequential = True
            reasons.append("hotkey " + "+".join(combo))
    if name == "computer.type" and args.get("submit") is True:
        consequential = True
        reasons.append("submit after typing")
    preview_bits = [name]
    if target:
        preview_bits.append(f"on {target}")
    if name in {"computer.click", "computer.move", "computer.scroll"} and "x" in args and "y" in args:
        preview_bits.append(f"at ({args.get('x')}, {args.get('y')})")
    if name == "computer.drag":
        preview_bits.append(
            f"from ({args.get('x')}, {args.get('y')}) to ({args.get('x2')}, {args.get('y2')})"
        )
    if name == "computer.type":
        text = str(args.get("text") or "")
        shown = text if len(text) <= 80 else text[:77] + "..."
        preview_bits.append(f"text {shown!r}")
    if name == "computer.key":
        preview_bits.append("keys " + "+".join(normalize_combo(args.get("keys") or args.get("key") or "")))
    if name == "computer.focus":
        preview_bits.append(f"window {args.get('title') or args.get('id') or ''}".strip())
    preview = " ".join(bit for bit in preview_bits if bit)
    if consequential:
        preview = "Approval required: " + preview + (f" ({', '.join(reasons)})" if reasons else "")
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

    def capture(self, monitor_id: int | None = None) -> Frame:
        monitor = self._monitor(monitor_id)
        local = (self.cursor[0] - monitor.origin_x, self.cursor[1] - monitor.origin_y)
        mark = local if 0 <= local[0] < monitor.width and 0 <= local[1] < monitor.height else None
        rgb = _solid_rgb(monitor.width, monitor.height, (12, 18, 28), mark)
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
        for character in text:
            self._commit(gate, token, {"action": "type", "text": character})
            self.typed += character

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
        self.user32 = ctypes.windll.user32
        self.gdi32 = ctypes.windll.gdi32
        self._define_structs()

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
            self._send([self._mouse(x, y, down_up[0])], gate, token)
            gate.check(token)
            self._send([self._mouse(x, y, down_up[1])], gate, token)

    def drag(self, x: int, y: int, x2: int, y2: int, gate: ActionGate, token: int) -> None:
        self._send([self._mouse(x, y, 0), self._mouse(x, y, 0x0002)], gate, token)
        steps = 8
        for index in range(1, steps + 1):
            gate.check(token)
            ix = int(round(x + (x2 - x) * index / steps))
            iy = int(round(y + (y2 - y) * index / steps))
            self._send([self._mouse(ix, iy, 0)], gate, token)
        self._send([self._mouse(x2, y2, 0x0004)], gate, token)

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
        if len(name) == 1:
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
        item.union.ki.dwFlags = 0x0002 if up else 0
        return item

    def type_text(self, text: str, gate: ActionGate, token: int) -> None:
        for character in text:
            gate.check(token)
            item_down = self.INPUT()
            item_down.type = 1
            item_down.union.ki.wScan = ord(character)
            item_down.union.ki.dwFlags = 0x0004  # UNICODE
            item_up = self.INPUT()
            item_up.type = 1
            item_up.union.ki.wScan = ord(character)
            item_up.union.ki.dwFlags = 0x0004 | 0x0002
            self._send([item_down, item_up], gate, token)

    def key(self, combo: tuple[str, ...], gate: ActionGate, token: int) -> None:
        vks = [self._vk(name) for name in combo]
        for vk in vks:
            gate.check(token)
            self._send([self._key_event(vk, False)], gate, token)
        for vk in reversed(vks):
            gate.check(token)
            self._send([self._key_event(vk, True)], gate, token)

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
        self.user32.ShowWindow(target, 9)
        self.user32.SetForegroundWindow(target)
        gate.check(token)
        return self.active_window()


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
    if sys.platform == "darwin":
        return UnavailableDriver("Computer Use desktop control is available on Windows. This Mac can open Live and read capability, but it cannot move the mouse or type.")
    return UnavailableDriver("Computer Use desktop control is available on Windows. This host reports capability and does not crash.")


class ComputerRuntime:
    """Process-wide driver, last frame, and stop gate used by tool handlers."""

    def __init__(self, driver: ComputerDriver | None = None) -> None:
        self.driver = driver or select_driver()
        self.gate = ActionGate()
        self.frame: Frame | None = None
        self.monitor_id: int | None = None
        self.last_action: ActionRecord | None = None
        self.history: list[ActionRecord] = []
        self._lock = threading.Lock()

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


RUNTIME = ComputerRuntime(UnavailableDriver("Computer Use is off"))


def configure_runtime(enabled: bool, driver_name: str | None = None) -> ComputerRuntime:
    global RUNTIME
    driver = select_driver(driver_name) if enabled else UnavailableDriver("Computer Use is off")
    RUNTIME = ComputerRuntime(driver)
    return RUNTIME


def _space(params: Mapping[str, Any]) -> str:
    value = params.get("space")
    return str(value) if value else "scaled"


def _intent_fields(params: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "intent": params.get("intent") or "routine",
        "target": params.get("target") or "",
    }


def run_computer_tool(name: str, params: Mapping[str, Any]) -> dict[str, Any]:
    runtime = RUNTIME
    token = runtime.gate.token()
    args = dict(params)
    classification = classify_action(name, args)
    window = ""
    try:
        window = str(runtime.driver.active_window().get("title") or "")
    except ComputerUseError:
        window = ""

    if name == "computer.screenshot":
        frame = runtime.capture(args.get("monitor"))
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

    frame = runtime.require_frame()
    screen_x = screen_y = screen_x2 = screen_y2 = None
    if "x" in args and "y" in args and args.get("x") is not None and args.get("y") is not None:
        screen_x, screen_y = map_point(float(args["x"]), float(args["y"]), frame, _space(args))
    if name == "computer.drag":
        screen_x2, screen_y2 = map_point(float(args["x2"]), float(args["y2"]), frame, _space(args))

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
        result = "pressed " + "+".join(combo)
    elif name == "computer.focus":
        focused = runtime.driver.focus(args.get("title"), args.get("id"), runtime.gate, token)
        window = str(focused.get("title") or window)
        result = f"focused {window}"
    else:
        raise ComputerUseError("Unknown Computer Use tool")

    runtime.gate.check(token)
    record = ActionRecord(
        name, args, screen_x, screen_y, screen_x2, screen_y2, window, result,
        classification["consequential"], classification["preview"],
    )
    runtime.record(record)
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
