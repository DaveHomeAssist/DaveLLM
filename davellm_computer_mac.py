"""macOS driver for Computer Use: capture, window list, control names and input.

`MacDriver` holds the rules and can be tested anywhere. `MacApi` holds the system calls: only what ships
with macOS, through ctypes. `screencapture` takes the picture, CoreGraphics sends events and lists
windows, and the Accessibility API names what is under a point. Coordinates are global display
points, the unit CoreGraphics events use; a Retina picture is scaled to them.

macOS gates this twice. Screen Recording covers capture and window titles, Accessibility covers input
and control names. A person grants both in System Settings. `request_access` has macOS ask, and grants nothing.
"""
from __future__ import annotations

import ctypes
import os
import plistlib
import subprocess
import sys
import tempfile
import threading
import time
import weakref
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from davellm_computer_use import (
    CLICKABLE_ROLES, OWN_WINDOW, VIRTUAL_KEYS, VISION_MAX_EDGE, WINDOW_LIST_LIMIT, ActionGate, ComputerDriver,
    ComputerUseError, Frame, KeyRules, MonitorInfo, closeup_size, typing_units,
)

LOCKED = "This Mac's screen is locked, so nothing can be seen or controlled."
NEEDS_SCREEN_RECORDING = "macOS has not given DaveLLM Screen Recording, so it cannot see the screen."
NEEDS_ACCESSIBILITY = "macOS has not given DaveLLM Accessibility, so it cannot click or type."
CAPTURE_TIMEOUT_SECONDS = 6
AX_TIMEOUT_SECONDS = 0.5  # one answer from an app. The whole lookup has two seconds before the run asks instead.
WINDOWS_KEPT_SECONDS = 0.2  # comparing two screenshots asks about thousands of points in the same moment
MENU_BAR_LAYERS = frozenset({24, 25})  # the bar itself, and the clock and icons on it
DOCK_LAYER = 20  # its window can cover the whole screen, mostly unseen
MENU_BAR_TALLEST = 60  # panels that open from an icon share its layer but are taller
UTF8 = 0x08000100
HID_TAP = 0
PRIVATE_SOURCE = -1
MOVED, LEFT_DOWN, LEFT_UP, RIGHT_DOWN, RIGHT_UP, LEFT_DRAGGED = 5, 1, 2, 3, 4, 6
CLICK_STATE = 1
MODIFIER_FLAGS = {"shift": 0x20000, "ctrl": 0x40000, "alt": 0x80000, "win": 0x100000}
ALL_MODIFIER_FLAGS = 0x1F0000
MODIFIER_KEYS = {"shift": 0x38, "ctrl": 0x3B, "alt": 0x3A, "win": 0x37}
NAMED_KEYS = {
    "enter": 0x24, "tab": 0x30, "space": 0x31, "backspace": 0x33, "escape": 0x35, "delete": 0x75,
    "home": 0x73, "end": 0x77, "pageup": 0x74, "pagedown": 0x79,
    "left": 0x7B, "right": 0x7C, "down": 0x7D, "up": 0x7E,
    "f1": 0x7A, "f2": 0x78, "f3": 0x63, "f4": 0x76, "f5": 0x60, "f6": 0x61, "f7": 0x62, "f8": 0x64,
    "f9": 0x65, "f10": 0x6D, "f11": 0x67, "f12": 0x6F,
}
# Positions on a US keyboard. macOS shortcuts go by key position, so other layouts are refused.
US_KEYS = {
    "a": 0x00, "s": 0x01, "d": 0x02, "f": 0x03, "h": 0x04, "g": 0x05, "z": 0x06, "x": 0x07, "c": 0x08,
    "v": 0x09, "b": 0x0B, "q": 0x0C, "w": 0x0D, "e": 0x0E, "r": 0x0F, "y": 0x10, "t": 0x11, "1": 0x12,
    "2": 0x13, "3": 0x14, "4": 0x15, "6": 0x16, "5": 0x17, "=": 0x18, "9": 0x19, "7": 0x1A, "-": 0x1B,
    "8": 0x1C, "0": 0x1D, "]": 0x1E, "o": 0x1F, "u": 0x20, "[": 0x21, "i": 0x22, "p": 0x23, "l": 0x25,
    "j": 0x26, "'": 0x27, "k": 0x28, ";": 0x29, "\\": 0x2A, ",": 0x2B, "/": 0x2C, "n": 0x2D, "m": 0x2E,
    ".": 0x2F, "`": 0x32,
}
US_LAYOUTS = {"com.apple.keylayout.US", "com.apple.keylayout.ABC", "com.apple.keylayout.USInternational-PC",
              "com.apple.keylayout.USExtended"}
US_SHIFTED = dict(zip('!@#$%^&*()_+{}|:"<>?~', "1234567890-=[]\\;',./`"))
# Shortcuts that run unasked on a Mac. Not Cmd+S, which replaces the saved file without a dialog, nor Cmd+D, which is
# Don't Save, nor Cmd+O and Cmd+Down, which open whatever is selected.
MAC_KEYS = KeyRules(
    routine=frozenset(
        [(key,) for key in ("tab", "escape", "backspace", "up", "down", "left", "right", "home", "end",
                            "pageup", "pagedown")]
        + [("shift", key) for key in ("tab", "up", "down", "left", "right", "home", "end", "pageup", "pagedown")]
        + [("win", key) for key in ("a", "c", "x", "v", "z", "f", "g", "l", "t", "n", "b", "i", "u", "0", "+",
                                    "-", "=", "`", "tab", "space", "up", "left", "right")]
        + [("win", "shift", key) for key in ("z", "tab", "up", "down", "left", "right")]
        + [("alt", key) for key in ("up", "down", "left", "right")]
        + [("alt", "shift", key) for key in ("up", "down", "left", "right")]
        + [("ctrl", "tab"), ("ctrl", "shift", "tab")]
    ),
    system=lambda combo: tuple(combo) in {("win", "tab"), ("win", "shift", "tab"), ("win", "space")},
    names={"win": "cmd", "alt": "option"},
)
# Accessibility roles, in the words the approval rules use. A role that is not here cannot confirm a click.
ROLES = {
    "AXButton": "button", "AXPopUpButton": "button", "AXMenuButton": "button", "AXLink": "link",
    "AXMenuItem": "menu item", "AXMenuBarItem": "menu item", "AXCheckBox": "check box",
    "AXRadioButton": "radio button", "AXRow": "list item", "AXCell": "list item",
    "AXTextField": "text field", "AXTextArea": "text field", "AXComboBox": "text field",
    "AXStaticText": "text", "AXImage": "graphic",
}
SUBROLES = {"AXSecureTextField": "password field", "AXTabButton": "tab", "AXOutlineRow": "tree item"}
# The window buttons have no title of their own.
SUBROLE_NAMES = {"AXCloseButton": "Close", "AXMinimizeButton": "Minimize", "AXZoomButton": "Zoom",
                 "AXFullScreenButton": "Full screen"}
PASS_THROUGH_ROLES = frozenset({"AXStaticText", "AXGroup", "AXImage", "AXUnknown", ""})


class CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class CGRect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double),
                ("width", ctypes.c_double), ("height", ctypes.c_double)]


def key_codes(combo: Sequence[str], layout: str) -> tuple[list[str], int]:
    """Split a combination into its modifiers and one key code, or refuse it."""
    modifiers = [part for part in combo if part in MODIFIER_KEYS]
    others = [part for part in combo if part not in MODIFIER_KEYS]
    if len(others) != 1:
        if others or not modifiers:
            raise ComputerUseError("Press one key at a time, with cmd, shift, option or ctrl if needed.")
        return modifiers[:-1], MODIFIER_KEYS[modifiers[-1]]
    key = others[0]
    if key in NAMED_KEYS:
        return modifiers, NAMED_KEYS[key]
    if key in US_SHIFTED:
        key = US_SHIFTED[key]
        modifiers = list(dict.fromkeys([*modifiers, "shift"]))
    if key not in US_KEYS:
        raise ComputerUseError(f"Key is not supported: {key[:20]}")
    if layout and layout not in US_LAYOUTS:
        raise ComputerUseError("Letter and symbol shortcuts need a US keyboard layout on this Mac.")
    return modifiers, US_KEYS[key]


class MacDriver(ComputerDriver):
    name = "mac"
    keys = MAC_KEYS
    prompt_note = (
        " This computer is a Mac. Its shortcuts use cmd, not ctrl: cmd+c copies, cmd+v pastes and cmd+s saves. "
        "The menu bar is at the top of the screen."
    )

    def __init__(self, api: Any = None) -> None:
        self.api = api or MacApi()
        self._capture_lock = threading.Lock()
        self._kept: tuple[float, list[dict[str, Any]]] = (float("-inf"), [])

    def request_access(self) -> None:
        """Have macOS ask for what is missing. That also puts the program in the two lists a person turns on."""
        if not all(self.api.permissions().values()):
            self.api.request_access()

    def capability(self) -> dict[str, Any]:
        granted = self.api.permissions()
        missing = [label for key, label in (("screen_recording", "Screen Recording"),
                                            ("accessibility", "Accessibility")) if not granted[key]]
        reason = ""
        if missing:
            reason = (
                f"macOS has not given DaveLLM {' and '.join(missing)}. In System Settings, open Privacy & Security "
                f"and turn it on for the program that runs the router ({os.path.realpath(sys.executable)}, or the app "
                "that started it), then restart DaveLLM."
            )
        monitors = [monitor.__dict__ for monitor in self.monitors()]
        if not missing and not monitors:
            reason = "No monitors were reported"
        return {
            "available": not reason,
            "driver": self.name,
            "platform": sys.platform,
            "reason": reason,
            "dpi_aware": True,
            "monitors": monitors,
        }

    # Capture --------------------------------------------------------------------------------

    def monitors(self) -> list[MonitorInfo]:
        monitors = []
        for index, display in enumerate(self.api.displays()):
            left, top, right, bottom = display["box"]
            scale = display["pixels"] / (right - left) if display["pixels"] and right > left else 1.0
            monitors.append(MonitorInfo(index, f"Display {index + 1}", left, top, right - left, bottom - top,
                                        round(72 * scale), scale, display["main"]))
        return monitors

    def capture(self, monitor_id: int | None = None, region: tuple[int, int, int, int] | None = None) -> Frame:
        if not self.api.permissions()["screen_recording"]:
            raise ComputerUseError(NEEDS_SCREEN_RECORDING)
        if self.api.locked():
            raise ComputerUseError(LOCKED)
        monitor = next((item for item in self.monitors()
                        if item.id == monitor_id or (monitor_id is None and item.primary)), None)
        if monitor is None:
            raise ComputerUseError("Monitor is not available")
        left, top, across, down = region or (0, 0, monitor.width, monitor.height)
        if region is None:
            ratio = min(1.0, VISION_MAX_EDGE / max(across, down))
            width, height = max(1, round(across * ratio)), max(1, round(down * ratio))
        else:
            width, height = closeup_size(across, down, monitor.scale)  # a Retina display has more pixels than points
        with self._capture_lock:
            rgb = self.api.screenshot((monitor.origin_x + left, monitor.origin_y + top, across, down), width, height)
        return Frame(monitor, across, down, width, height, b"", time.time(), rgb, region)

    # Windows and controls -------------------------------------------------------------------

    @staticmethod
    def _window(row: dict[str, Any], active: bool) -> dict[str, Any]:
        return {"id": f"{row['pid']}:{row['number']}", "title": (row["name"] or row["app"])[:200],
                "active": active, "app": row["app"][:80]}

    def _front(self, rows: list[dict[str, Any]]) -> dict[str, Any] | None:
        """The window that gets the keys: the front one of the app macOS says is in front."""
        ordinary = [row for row in rows if row["layer"] == 0]
        pid = self.api.front_pid()
        if not pid:
            return ordinary[0] if ordinary else None
        return next((row for row in ordinary if row["pid"] == pid), {"pid": pid, "number": 0, "app": "", "name": ""})

    def windows(self) -> list[dict[str, Any]]:
        rows = self.api.window_rows()
        front = self._front(rows)
        return [self._window(row, row is front) for row in rows
                if row["layer"] == 0 and (row["name"] or row["app"])][:WINDOW_LIST_LIMIT]

    def active_window(self) -> dict[str, Any]:
        front = self._front(self.api.window_rows())
        return self._window(front, True) if front else {"id": "", "title": "", "active": False, "app": ""}

    def window_at(self, x: int, y: int) -> dict[str, Any]:
        rows = self.api.window_rows()
        under = self._under(rows, x, y)
        if not under:
            return {"id": "", "title": "", "active": False, "app": ""}
        # Some windows on top let clicks through. The app that answers for the point is the one that gets them.
        pid = self.api.elements_at(x, y)[0]
        found = next((row for row in under if row["pid"] == pid), under[0])
        if found["layer"]:
            # A menu acts on its app's front window, so a menu of DaveLLM's own window counts as that window.
            owner = next((row for row in rows if row["pid"] == pid and row["layer"] == 0), None)
            if owner and OWN_WINDOW.match(owner["name"]):
                found = owner
        return self._window(found, found is self._front(rows))

    @staticmethod
    def _under(rows: list[dict[str, Any]], x: int, y: int) -> list[dict[str, Any]]:
        return [row for row in rows if row["alpha"] > 0
                and row["box"][0] <= x < row["box"][2] and row["box"][1] <= y < row["box"][3]]

    def redraws_by_itself(self, x: int, y: int) -> bool:
        """DaveLLM's own window and the menu bar, whose clock ticks.

        This goes by the window list alone, kept for a moment. Asking an app about each point is too slow here.
        """
        read_at, rows = self._kept
        if time.monotonic() - read_at > WINDOWS_KEPT_SECONDS:
            rows = [row for row in self.api.window_rows() if row["layer"] != DOCK_LAYER]
            self._kept = (time.monotonic(), rows)
        top = next(iter(self._under(rows, x, y)), None)
        if top is None:
            return False
        if top["layer"] in MENU_BAR_LAYERS:
            return top["box"][3] - top["box"][1] <= MENU_BAR_TALLEST
        return bool(OWN_WINDOW.match(top["name"]))

    def control_at(self, x: int, y: int) -> dict[str, Any]:
        return self._control(*self.api.elements_at(x, y))

    def focused_control(self) -> dict[str, Any]:
        pid, elements = self.api.focused_elements()
        return self._control(pid, elements[:1])

    @staticmethod
    def _control(pid: int, elements: list[dict[str, Any]]) -> dict[str, Any]:
        """Bind the role and name to the same element, including a button around a label."""
        text: dict[str, Any] = {"name": "", "role": ""}
        fallback = text
        for item in elements:
            role = SUBROLES.get(item["subrole"]) or ROLES.get(item["role"], "")
            name = (item["title"] or item["description"] or SUBROLE_NAMES.get(item["subrole"], "")
                    or (item["value"] if item["role"] == "AXStaticText" else "")).strip()
            evidence = {
                "id": (pid, item["id"], item.get("identifier")) if pid and item.get("id") else None,
                "window_pid": pid,
                "native_role": (item["role"], item["subrole"], name) if item["role"] not in {"", "AXUnknown"} else None,
                "bounds": item.get("bounds"), "document_generation": item.get("document_generation"),
            }
            if item.get("window_id"):
                evidence["window_id"] = item["window_id"]
            if item is elements[0]:
                fallback = {**evidence, "name": "", "role": ""}
            if item["role"] not in PASS_THROUGH_ROLES:
                if role in CLICKABLE_ROLES:
                    return {**evidence, "name": name or text["name"], "role": role}
                if text["name"]:
                    return text
                return {**evidence, "name": name, "role": role} if role else fallback
            if name and not text["name"]:
                text = {**evidence, "name": name, "role": role or "text"}
        return text if text["name"] else fallback

    def focus(self, title: str | None, window_id: str | None, gate: ActionGate, token: int) -> dict[str, Any]:
        self._require_input()
        rows = [row for row in self.api.window_rows() if row["layer"] == 0 or window_id]
        if window_id:
            match = next((row for row in rows if f"{row['pid']}:{row['number']}" == window_id), None)
        else:
            wanted = (title or "").lower()
            match = next((row for row in rows if wanted and wanted in f"{row['app']}: {row['name']}".lower()), None)
        if match is None:
            raise ComputerUseError("Window was not found")
        gate.run(token, lambda: self.api.bring_forward(match["pid"], match["number"], match["name"]))
        deadline = time.monotonic() + 1.0
        while True:
            now = self.active_window()
            if now["id"] == f"{match['pid']}:{match['number']}":
                self.delivered += 1
                return now
            if time.monotonic() >= deadline:
                shown = self._window(match, False)["title"][:80]
                raise ComputerUseError(f"macOS did not let “{shown}” come to the front")
            gate.wait(0.05, token)

    # Input ----------------------------------------------------------------------------------

    def _require_input(self) -> None:
        if not self.api.permissions()["accessibility"]:
            raise ComputerUseError(NEEDS_ACCESSIBILITY)
        if self.api.locked():
            raise ComputerUseError(LOCKED)

    def _send(self, deliver: Callable[[], None], gate: ActionGate, token: int) -> None:
        """One batch. Each lets go of what it presses, and Stop waits for a batch already started."""
        gate.run(token, deliver)
        self.delivered += 1

    def move(self, x: int, y: int, gate: ActionGate, token: int) -> None:
        self._require_input()
        self._send(lambda: self.api.mouse(MOVED, x, y, 0, 0), gate, token)

    def click(self, x: int, y: int, button: str, count: int, gate: ActionGate, token: int) -> None:
        self.move(x, y, gate, token)
        down, up, number = (RIGHT_DOWN, RIGHT_UP, 1) if button == "right" else (LEFT_DOWN, LEFT_UP, 0)

        def click(press: int) -> None:
            try:
                self.api.mouse(down, x, y, number, press)
                time.sleep(0.03)  # some apps ignore a press with no length
            finally:
                self.api.mouse(up, x, y, number, press)

        gate.wait(0.05, token)
        for press in range(1, max(1, count) + 1):
            self._send(lambda: click(press), gate, token)

    def drag(self, x: int, y: int, x2: int, y2: int, gate: ActionGate, token: int) -> None:
        self.move(x, y, gate, token)
        gate.wait(0.05, token)
        pressed = False

        def press() -> None:
            nonlocal pressed
            pressed = True
            self.api.mouse(LEFT_DOWN, x, y, 0, 1)

        try:
            self._send(press, gate, token)
            steps = 12
            for index in range(1, steps + 1):
                gate.wait(0.02, token)  # apps start a drag only after they have seen the pointer move
                at = round(x + (x2 - x) * index / steps), round(y + (y2 - y) * index / steps)
                self._send(lambda: self.api.mouse(LEFT_DRAGGED, *at, 0, 1), gate, token)
            gate.wait(0.05, token)
            self._send(lambda: self.api.mouse(LEFT_UP, x2, y2, 0, 1), gate, token)
        except BaseException:
            # Let go where the drag began, so what was being dragged is not dropped somewhere new.
            if pressed:
                try:
                    self.api.mouse(LEFT_DRAGGED, x, y, 0, 1)
                finally:
                    self.api.mouse(LEFT_UP, x, y, 0, 1)
            raise

    def scroll(self, x: int, y: int, dx: int, dy: int, gate: ActionGate, token: int) -> None:
        self.move(x, y, gate, token)
        gate.wait(0.05, token)
        # One notch is three lines, as with a wheel. A Mac counts scrolling right as negative.
        self._send(lambda: self.api.scroll(int(dy) * 3, -int(dx) * 3), gate, token)

    def _press(self, modifiers: Sequence[str], code: int, units: Sequence[int] = ()) -> None:
        flags, held = 0, []
        try:
            for name in modifiers:
                held.append((MODIFIER_KEYS[name], flags, ()))
                flags |= MODIFIER_FLAGS[name]
                self.api.key(MODIFIER_KEYS[name], True, flags, ())
            held.append((code, flags, units))
            self.api.key(code, True, flags, units)
        finally:
            for pressed, after, text in reversed(held):
                self.api.key(pressed, False, after, text)

    def type_text(self, text: str, gate: ActionGate, token: int) -> None:
        self._require_input()
        for kind, values in typing_units(text):
            if kind == "key":
                name = "enter" if values[0] == VIRTUAL_KEYS["enter"] else "tab"
                self._send(lambda: self._press((), NAMED_KEYS[name]), gate, token)
            else:
                self._send(lambda: self._press((), 0, values), gate, token)
            gate.wait(0.004, token)

    def key(self, combo: tuple[str, ...], gate: ActionGate, token: int) -> None:
        self._require_input()
        modifiers, code = key_codes(combo, self.api.layout())
        self._send(lambda: self._press(modifiers, code), gate, token)


class _AXReference:
    """Two queries can return different CF pointers to the same accessible element."""

    def __init__(self, cf: Any, element: int) -> None:
        self.cf, self.element = cf, cf.CFRetain(element)
        weakref.finalize(self, cf.CFRelease, self.element)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _AXReference) and bool(self.cf.CFEqual(self.element, other.element))


class MacApi:
    """The macOS calls, and nothing that decides. Only this class needs a Mac."""

    def __init__(self) -> None:
        self._declare()
        self._system = self.ax.AXUIElementCreateSystemWide()
        self.ax.AXUIElementSetMessagingTimeout(self._system, AX_TIMEOUT_SECONDS)
        self._source = self.cg.CGEventSourceCreate(PRIVATE_SOURCE)

    def _declare(self) -> None:
        def framework(name: str) -> Any:
            return ctypes.CDLL(f"/System/Library/Frameworks/{name}.framework/{name}")
        ref, c = ctypes.c_void_p, ctypes
        self.cf = framework("CoreFoundation")
        self.cg = framework("CoreGraphics")
        self.ax = framework("ApplicationServices")
        self.io = framework("ImageIO")
        for library, name, result, arguments in (
            (self.cf, "CFRelease", None, [ref]),
            (self.cf, "CFRetain", ref, [ref]),
            (self.cf, "CFEqual", c.c_bool, [ref, ref]),
            (self.cf, "CFStringCreateWithCString", ref, [ref, c.c_char_p, c.c_uint32]),
            (self.cf, "CFStringGetCString", c.c_bool, [ref, c.c_char_p, c.c_long, c.c_uint32]),
            (self.cf, "CFStringGetLength", c.c_long, [ref]),
            (self.cf, "CFStringGetTypeID", c.c_ulong, []),
            (self.cf, "CFArrayGetTypeID", c.c_ulong, []),
            (self.cf, "CFGetTypeID", c.c_ulong, [ref]),
            (self.cf, "CFArrayGetCount", c.c_long, [ref]),
            (self.cf, "CFArrayGetValueAtIndex", ref, [ref, c.c_long]),
            (self.cf, "CFDictionaryGetValue", ref, [ref, ref]),
            (self.cf, "CFBooleanGetValue", c.c_bool, [ref]),
            (self.cf, "CFNumberGetValue", c.c_bool, [ref, c.c_long, ref]),
            (self.cf, "CFDictionaryCreate", ref, [ref, ref, ref, c.c_long, ref, ref]),
            (self.cf, "CFURLCreateFromFileSystemRepresentation", ref, [ref, c.c_char_p, c.c_long, c.c_bool]),
            (self.cg, "CGGetActiveDisplayList", c.c_int32, [c.c_uint32, ref, ref]),
            (self.cg, "CGDisplayBounds", CGRect, [c.c_uint32]),
            (self.cg, "CGMainDisplayID", c.c_uint32, []),
            (self.cg, "CGDisplayCopyDisplayMode", ref, [c.c_uint32]),
            (self.cg, "CGDisplayModeGetPixelWidth", c.c_size_t, [ref]),
            (self.cg, "CGPreflightScreenCaptureAccess", c.c_bool, []),
            (self.cg, "CGRequestScreenCaptureAccess", c.c_bool, []),
            (self.cg, "CGEventSourceCreate", ref, [c.c_int32]),
            (self.cg, "CGEventCreateMouseEvent", ref, [ref, c.c_uint32, CGPoint, c.c_uint32]),
            (self.cg, "CGEventCreateKeyboardEvent", ref, [ref, c.c_uint16, c.c_bool]),
            (self.cg, "CGEventCreateScrollWheelEvent2", ref, [ref, c.c_uint32, c.c_uint32, c.c_int32, c.c_int32, c.c_int32]),
            (self.cg, "CGEventKeyboardSetUnicodeString", None, [ref, c.c_ulong, ref]),
            (self.cg, "CGEventSetIntegerValueField", None, [ref, c.c_uint32, c.c_int64]),
            (self.cg, "CGEventSetFlags", None, [ref, c.c_uint64]),
            (self.cg, "CGEventGetFlags", c.c_uint64, [ref]),
            (self.cg, "CGEventPost", None, [c.c_uint32, ref]),
            (self.cg, "CGWindowListCopyWindowInfo", ref, [c.c_uint32, c.c_uint32]),
            (self.cg, "CGSessionCopyCurrentDictionary", ref, []),
            (self.cg, "CGRectMakeWithDictionaryRepresentation", c.c_bool, [ref, ref]),
            (self.cg, "CGColorSpaceCreateDeviceRGB", ref, []),
            (self.cg, "CGBitmapContextCreate", ref, [ref, c.c_size_t, c.c_size_t, c.c_size_t, c.c_size_t, ref, c.c_uint32]),
            (self.cg, "CGContextSetInterpolationQuality", None, [ref, c.c_int32]),
            (self.cg, "CGContextDrawImage", None, [ref, CGRect, ref]),
            (self.io, "CGImageSourceCreateWithURL", ref, [ref, ref]),
            (self.io, "CGImageSourceCreateImageAtIndex", ref, [ref, c.c_size_t, ref]),
            (self.ax, "AXIsProcessTrusted", c.c_bool, []),
            (self.ax, "AXIsProcessTrustedWithOptions", c.c_bool, [ref]),
            (self.ax, "AXUIElementCreateSystemWide", ref, []),
            (self.ax, "AXUIElementCreateApplication", ref, [c.c_int32]),
            (self.ax, "AXUIElementSetMessagingTimeout", c.c_int32, [ref, c.c_float]),
            (self.ax, "AXUIElementCopyElementAtPosition", c.c_int32, [ref, c.c_float, c.c_float, ref]),
            (self.ax, "AXUIElementCopyAttributeValue", c.c_int32, [ref, ref, ref]),
            (self.ax, "AXUIElementSetAttributeValue", c.c_int32, [ref, ref, ref]),
            (self.ax, "AXUIElementPerformAction", c.c_int32, [ref, ref]),
            (self.ax, "AXUIElementGetPid", c.c_int32, [ref, ref]),
            (self.ax, "AXValueGetTypeID", c.c_ulong, []),
            (self.ax, "AXValueGetValue", c.c_bool, [ref, c.c_int32, ref]),
        ):
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments
        self._true = ref.in_dll(self.cf, "kCFBooleanTrue")
        self._names: dict[str, int] = {}
        try:  # Undocumented but long stable; titles are the fallback when it is missing.
            self._window_of = self.ax._AXUIElementGetWindow
            self._window_of.restype, self._window_of.argtypes = c.c_int32, [ref, ref]
        except AttributeError:
            self._window_of = None

    def _name(self, text: str) -> int:
        """A CFString kept for the life of the process; only fixed attribute names come here."""
        if text not in self._names:
            self._names[text] = self.cf.CFStringCreateWithCString(None, text.encode(), UTF8)
        return self._names[text]

    def _text(self, value: int | None) -> str:
        if not value or self.cf.CFGetTypeID(value) != self.cf.CFStringGetTypeID():
            return ""
        size = self.cf.CFStringGetLength(value) * 4 + 1
        if size > 65536:
            return ""
        buffer = ctypes.create_string_buffer(size)
        return buffer.value.decode("utf-8", "replace") if self.cf.CFStringGetCString(value, buffer, size, UTF8) else ""

    def _number(self, value: int | None) -> int:
        out = ctypes.c_int64()
        return int(out.value) if value and self.cf.CFNumberGetValue(value, 4, ctypes.byref(out)) else 0

    def permissions(self) -> dict[str, bool]:
        return {"screen_recording": bool(self.cg.CGPreflightScreenCaptureAccess()),
                "accessibility": bool(self.ax.AXIsProcessTrusted())}

    def request_access(self) -> None:
        self.cg.CGRequestScreenCaptureAccess()
        keys = (ctypes.c_void_p * 1)(self._name("AXTrustedCheckOptionPrompt"))
        values = (ctypes.c_void_p * 1)(self._true)
        options = self.cf.CFDictionaryCreate(
            None, keys, values, 1,
            ctypes.addressof(ctypes.c_char.in_dll(self.cf, "kCFTypeDictionaryKeyCallBacks")),
            ctypes.addressof(ctypes.c_char.in_dll(self.cf, "kCFTypeDictionaryValueCallBacks")),
        )
        self.ax.AXIsProcessTrustedWithOptions(options)
        self.cf.CFRelease(options)

    def locked(self) -> bool:
        session = self.cg.CGSessionCopyCurrentDictionary()
        if not session:
            return True  # no desktop session at all, such as over ssh before anyone has signed in
        try:
            value = self.cf.CFDictionaryGetValue(session, self._name("CGSSessionScreenIsLocked"))
            return bool(value and self.cf.CFBooleanGetValue(value))
        finally:
            self.cf.CFRelease(session)

    def layout(self) -> str:
        """The keyboard layout macOS last recorded for this user, or an empty string."""
        try:
            path = Path.home() / "Library/Preferences/com.apple.HIToolbox.plist"
            return str(plistlib.loads(path.read_bytes()).get("AppleCurrentKeyboardLayoutInputSourceID") or "")
        except Exception:
            return ""

    # Screen ---------------------------------------------------------------------------------

    def displays(self) -> list[dict[str, Any]]:
        ids, count = (ctypes.c_uint32 * 16)(), ctypes.c_uint32()
        if self.cg.CGGetActiveDisplayList(16, ids, ctypes.byref(count)):
            return []
        found, main = [], self.cg.CGMainDisplayID()
        for display in ids[:count.value]:
            bounds = self.cg.CGDisplayBounds(display)
            mode = self.cg.CGDisplayCopyDisplayMode(display)
            pixels = self.cg.CGDisplayModeGetPixelWidth(mode) if mode else 0
            if mode:
                self.cf.CFRelease(mode)
            found.append({"box": self._box(bounds), "pixels": pixels, "main": display == main})
        return found

    @staticmethod
    def _box(rect: CGRect) -> tuple[int, int, int, int]:
        return int(rect.x), int(rect.y), int(rect.x + rect.width), int(rect.y + rect.height)

    def screenshot(self, box: tuple[int, int, int, int], width: int, height: int) -> bytes:
        """One display area as packed RGB at the given size. The picture file is private and removed at once."""
        with tempfile.TemporaryDirectory(prefix="davellm-live-") as folder:
            path = os.path.join(folder, "screen.png")
            # Never with -C: with the pointer in it, every click at a new place would look like a change (DLQ-135).
            try:
                subprocess.run(["/usr/sbin/screencapture", "-x", "-t", "png", "-R" + ",".join(map(str, box)), path],
                               timeout=CAPTURE_TIMEOUT_SECONDS, check=True, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self._decode(path, width, height)
            except (OSError, subprocess.SubprocessError) as exc:
                raise ComputerUseError("Screenshot capture failed") from exc

    def _decode(self, path: str, width: int, height: int) -> bytes:
        """Read a picture file as packed RGB at the given size, smoothed so small text survives."""
        raw = os.fsencode(path)
        held: list[int] = []

        def keep(value: int | None) -> int:
            if not value:
                raise ComputerUseError("Screenshot capture failed")
            held.append(value)
            return value
        try:
            url = keep(self.cf.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), False))
            source = keep(self.io.CGImageSourceCreateWithURL(url, None))
            image = keep(self.io.CGImageSourceCreateImageAtIndex(source, 0, None))
            space = keep(self.cg.CGColorSpaceCreateDeviceRGB())
            pixels = ctypes.create_string_buffer(width * height * 4)
            context = keep(self.cg.CGBitmapContextCreate(pixels, width, height, 8, width * 4, space, 5))  # RGBX
            self.cg.CGContextSetInterpolationQuality(context, 3)
            self.cg.CGContextDrawImage(context, CGRect(0, 0, width, height), image)
        finally:
            for value in reversed(held):
                self.cf.CFRelease(value)
        return np.frombuffer(pixels, dtype=np.uint8)[:width * height * 4].reshape(height, width, 4)[:, :, :3].tobytes()

    # Windows --------------------------------------------------------------------------------

    def window_rows(self) -> list[dict[str, Any]]:
        """Every window on screen, front to back."""
        listing = self.cg.CGWindowListCopyWindowInfo(1 | 16, 0)  # on screen, without desktop elements
        if not listing:
            return []
        rows = []
        try:
            for index in range(self.cf.CFArrayGetCount(listing)):
                info = self.cf.CFArrayGetValueAtIndex(listing, index)

                def value(key: str) -> int | None:
                    return self.cf.CFDictionaryGetValue(info, self._name(key))

                rect, alpha = CGRect(), ctypes.c_double(1.0)
                bounds, opacity = value("kCGWindowBounds"), value("kCGWindowAlpha")
                if bounds:
                    self.cg.CGRectMakeWithDictionaryRepresentation(bounds, ctypes.byref(rect))
                if opacity:
                    self.cf.CFNumberGetValue(opacity, 13, ctypes.byref(alpha))  # as a double
                rows.append({
                    "pid": self._number(value("kCGWindowOwnerPID")), "number": self._number(value("kCGWindowNumber")),
                    "app": self._text(value("kCGWindowOwnerName")), "name": self._text(value("kCGWindowName")).strip(),
                    "layer": self._number(value("kCGWindowLayer")), "box": self._box(rect), "alpha": alpha.value,
                })
        finally:
            self.cf.CFRelease(listing)
        return rows

    def front_pid(self) -> int:
        app = self._attribute(self._system, "AXFocusedApplication")
        if app is None:
            return 0
        try:
            pid = ctypes.c_int32()
            return 0 if self.ax.AXUIElementGetPid(app, ctypes.byref(pid)) else pid.value
        finally:
            self.cf.CFRelease(app)

    def bring_forward(self, pid: int, number: int, name: str) -> None:
        app = self.ax.AXUIElementCreateApplication(pid)
        try:
            self.ax.AXUIElementSetMessagingTimeout(app, AX_TIMEOUT_SECONDS)
            self.ax.AXUIElementSetAttributeValue(app, self._name("AXFrontmost"), self._true)
            self._raise_window(app, {"number": number, "name": name})
        finally:
            self.cf.CFRelease(app)

    def _raise_window(self, app: int, match: dict[str, Any]) -> None:
        windows = self._attribute(app, "AXWindows")
        if windows is None:
            return
        try:
            if self.cf.CFGetTypeID(windows) != self.cf.CFArrayGetTypeID():
                return
            for index in range(self.cf.CFArrayGetCount(windows)):
                window = self.cf.CFArrayGetValueAtIndex(windows, index)
                number = ctypes.c_uint32()
                if self._window_of is not None and not self._window_of(window, ctypes.byref(number)):
                    same = number.value == match["number"]
                else:
                    same = self._attribute_text(window, "AXTitle") == match["name"]
                if same:
                    self.ax.AXUIElementSetAttributeValue(window, self._name("AXMain"), self._true)
                    self.ax.AXUIElementPerformAction(window, self._name("AXRaise"))
                    return
        finally:
            self.cf.CFRelease(windows)

    # Controls -------------------------------------------------------------------------------

    def _attribute(self, element: int, name: str) -> int | None:
        """A retained attribute value, or None. The caller releases it."""
        out = ctypes.c_void_p()
        error = self.ax.AXUIElementCopyAttributeValue(element, self._name(name), ctypes.byref(out))
        return out.value if not error and out.value else None

    def _attribute_text(self, element: int, name: str) -> str:
        value = self._attribute(element, name)
        if value is None:
            return ""
        try:
            return self._text(value)
        finally:
            self.cf.CFRelease(value)

    def _bounds(self, element: int) -> tuple[float, ...] | None:
        position, size = CGPoint(), CGPoint()
        for attribute, kind, pair in (("AXPosition", 1, position), ("AXSize", 2, size)):
            value = self._attribute(element, attribute)
            if not value:
                return None
            try:
                if (self.cf.CFGetTypeID(value) != self.ax.AXValueGetTypeID()
                        or not self.ax.AXValueGetValue(value, kind, ctypes.byref(pair))):
                    return None
            finally:
                self.cf.CFRelease(value)
        return position.x, position.y, position.x + size.x, position.y + size.y

    def focused_elements(self) -> tuple[int, list[dict[str, Any]]]:
        element = self._attribute(self._system, "AXFocusedUIElement")
        return self._elements(element) if element else (0, [])

    def elements_at(self, x: int, y: int) -> tuple[int, list[dict[str, Any]]]:
        """The app that answers for a point, and the elements there from the innermost out."""
        out = ctypes.c_void_p()
        if self.ax.AXUIElementCopyElementAtPosition(self._system, x, y, ctypes.byref(out)) or not out.value:
            return 0, []
        return self._elements(out.value)

    def _elements(self, current: int) -> tuple[int, list[dict[str, Any]]]:
        pid, found = ctypes.c_int32(), []
        window = None
        try:
            self.ax.AXUIElementGetPid(current, ctypes.byref(pid))
            window = self._attribute(current, "AXWindow")
            number = ctypes.c_uint32()
            window_id = None
            if window and self._window_of and not self._window_of(window, ctypes.byref(number)) and number.value:
                window_id = f"{pid.value}:{number.value}"
            document = self._attribute_text(window, "AXDocument") if window else ""
            for _ in range(5):
                role = self._attribute_text(current, "AXRole")
                found.append({
                    "id": _AXReference(self.cf, current), "identifier": self._attribute_text(current, "AXIdentifier"),
                    "window_id": window_id, "bounds": self._bounds(current),
                    "document_generation": (document, self._attribute_text(current, "AXDocument")),
                    "role": role, "subrole": self._attribute_text(current, "AXSubrole"),
                    "title": self._attribute_text(current, "AXTitle"),
                    "description": self._attribute_text(current, "AXDescription"),
                    "value": self._attribute_text(current, "AXValue") if role == "AXStaticText" else "",
                })
                parent = self._attribute(current, "AXParent") if role in PASS_THROUGH_ROLES else None
                if parent is None:
                    break
                self.cf.CFRelease(current)
                current = parent
        finally:
            if window:
                self.cf.CFRelease(window)
            self.cf.CFRelease(current)
        return pid.value, found

    # Input ----------------------------------------------------------------------------------

    def _post(self, event: int | None) -> None:
        if not event:
            raise ComputerUseError("macOS did not accept the input")
        self.cg.CGEventPost(HID_TAP, event)
        self.cf.CFRelease(event)

    def mouse(self, kind: int, x: int, y: int, button: int, clicks: int) -> None:
        event = self.cg.CGEventCreateMouseEvent(self._source, kind, CGPoint(x, y), button)
        if event:
            self.cg.CGEventSetFlags(event, 0)
            if clicks:
                self.cg.CGEventSetIntegerValueField(event, CLICK_STATE, clicks)
        self._post(event)

    def scroll(self, lines_up: int, lines_left: int) -> None:
        self._post(self.cg.CGEventCreateScrollWheelEvent2(self._source, 1, 2, lines_up, lines_left, 0))

    def key(self, code: int, down: bool, flags: int, units: Sequence[int]) -> None:
        event = self.cg.CGEventCreateKeyboardEvent(self._source, code, down)
        if event:
            base = self.cg.CGEventGetFlags(event) & ~ALL_MODIFIER_FLAGS
            self.cg.CGEventSetFlags(event, base | flags)
            if units:
                self.cg.CGEventKeyboardSetUnicodeString(event, len(units), (ctypes.c_uint16 * len(units))(*units))
        self._post(event)
