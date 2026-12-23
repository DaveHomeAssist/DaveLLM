"""macOS driver for Computer Use: capture, window list, control names and input.

Uses only what ships with macOS, through ctypes: `screencapture` for the picture, CoreGraphics for
events and window lists, and the Accessibility API for "what is under this point". Coordinates are
global display points, the unit CoreGraphics events use; a Retina picture is scaled to them.

macOS gates this twice. Screen Recording covers capture and window titles, Accessibility covers
input and lookups. A person grants both in System Settings, to the app that started the router.
`request_access` asks macOS to show its prompts, which also puts that app in the two lists.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import plistlib
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from davellm_computer_use import (
    OWN_WINDOW, VIRTUAL_KEYS, VISION_MAX_EDGE, WINDOW_LIST_LIMIT, ActionGate, ComputerDriver, ComputerUseError,
    Frame, MonitorInfo, encode_png, typing_units,
)

CAPTURE_TIMEOUT_SECONDS = 6
AX_TIMEOUT_SECONDS = 1.0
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
# Symbols that need Shift on a US keyboard, by the key that carries them.
SHIFTED_KEYS = dict(zip('~!@#$%^&*()_+{}|:"<>?', "`1234567890-=[]\\;',./"))
US_LAYOUTS = {"com.apple.keylayout.US", "com.apple.keylayout.ABC", "com.apple.keylayout.USInternational-PC",
              "com.apple.keylayout.USExtended"}
LINE_KEYS = {VIRTUAL_KEYS["enter"]: "enter", VIRTUAL_KEYS["tab"]: "tab"}  # typing_units names them by Windows code

# Cmd is "win" here, as normalize_combo writes it. Every combination that is not listed asks first. Cmd+S is not:
# it replaces the saved file without a dialog. Neither are Cmd+Down and Cmd+O, which open what Finder has selected,
# nor Cmd+D, which is Don't Save in a save dialog.
ROUTINE_COMBOS = frozenset(
    [(key,) for key in ("tab", "escape", "backspace", "up", "down", "left", "right", "home", "end", "pageup", "pagedown")]
    + [("shift", key) for key in ("tab", "up", "down", "left", "right", "home", "end", "pageup", "pagedown")]
    + [("win", key) for key in ("a", "c", "x", "v", "z", "f", "l", "t", "n", "b", "i", "u", "0", "+", "-", "=", "[", "]",
                                "`", "space", "tab", "up", "left", "right")]
    + [("win", "shift", key) for key in ("z", "tab", "up", "down", "left", "right")]
    + [("alt", key) for key in ("left", "right", "up", "down")]
    + [("alt", "shift", key) for key in ("left", "right", "up", "down")]
)
# macOS answers these itself, whichever app is in front.
SYSTEM_COMBOS = frozenset({("win", "space"), ("win", "tab"), ("win", "shift", "tab"), ("alt", "win", "escape"),
                           ("ctrl", "up"), ("ctrl", "down"), ("ctrl", "left"), ("ctrl", "right")})

# Accessibility roles in the words classify_action knows. A role that is not here names no control.
ROLES = {
    "AXButton": "button", "AXPopUpButton": "button", "AXMenuButton": "button", "AXDisclosureTriangle": "button",
    "AXDockItem": "button", "AXLink": "link", "AXMenuItem": "menu item", "AXMenuBarItem": "menu item",
    "AXCheckBox": "check box", "AXRadioButton": "radio button", "AXRow": "list item", "AXCell": "list item",
    "AXTextField": "text field", "AXTextArea": "text field", "AXComboBox": "text field",
}
SUBROLES = {"AXSecureTextField": "password field", "AXTabButton": "tab", "AXOutlineRow": "tree item"}
INNER_ROLES = {"AXStaticText": "text", "AXImage": "graphic"}  # often sit inside the control that takes the click
PASS_THROUGH_ROLES = {*INNER_ROLES, "AXGroup", "AXUnknown", ""}
WINDOW_BUTTONS = {"AXCloseButton": "Close", "AXMinimizeButton": "Minimize", "AXZoomButton": "Zoom",
                  "AXFullScreenButton": "Full screen"}
MENU_BAR_LAYERS = (24, 25)  # the bar itself, and the status items with the clock
DOCK_LAYER = 20  # its window can cover the whole screen, mostly unseen
SCREEN_LOCKED = "The Mac is locked, so nothing can be seen or controlled. Unlock it yourself first."
INPUT_REFUSED = "macOS did not accept the input."
NO_SCREEN = "macOS has not given DaveLLM Screen Recording, so it cannot see the screen"
NO_INPUT = "macOS has not given DaveLLM Accessibility, so it cannot click or type"


class CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class CGRect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double),
                ("width", ctypes.c_double), ("height", ctypes.c_double)]


def key_codes(combo: tuple[str, ...], layout: str = "") -> tuple[list[str], int]:
    """Split a combination into its modifiers and one key code, or refuse it."""
    modifiers = [part for part in combo if part in MODIFIER_KEYS]
    keys = [part for part in combo if part not in MODIFIER_KEYS]
    if len(keys) > 1 or not combo:
        raise ComputerUseError("Key is not supported")
    if not keys:
        last = modifiers[-1]
        return modifiers[:-1], MODIFIER_KEYS[last]
    if keys[0] in NAMED_KEYS:
        return modifiers, NAMED_KEYS[keys[0]]
    key = keys[0]
    if key in SHIFTED_KEYS:
        key, modifiers = SHIFTED_KEYS[key], list(dict.fromkeys([*modifiers, "shift"]))
    if key in US_KEYS:
        if layout and layout not in US_LAYOUTS:
            raise ComputerUseError("Letter and punctuation hotkeys need a US keyboard layout on this Mac")
        return modifiers, US_KEYS[key]
    raise ComputerUseError("Key is not supported")


def active_layout() -> str:
    """The keyboard layout macOS last recorded for this user, or an empty string."""
    try:
        path = Path.home() / "Library/Preferences/com.apple.HIToolbox.plist"
        return str(plistlib.loads(path.read_bytes()).get("AppleCurrentKeyboardLayoutInputSourceID") or "")
    except Exception:
        return ""


class MacDriver(ComputerDriver):
    name = "mac"
    routine_combos = ROUTINE_COMBOS
    key_labels = {"win": "cmd"}
    model_note = (
        "This PC is a Mac. Its shortcuts use cmd where Windows uses ctrl, such as cmd+c to copy. "
        "The menus of the app in front are in the bar at the top of the screen."
    )

    def __init__(self) -> None:
        if sys.platform != "darwin":
            raise ComputerUseError("macOS desktop control is only available on a Mac")
        self._declare()
        self._system = self.ax.AXUIElementCreateSystemWide()
        self.ax.AXUIElementSetMessagingTimeout(self._system, AX_TIMEOUT_SECONDS)
        self._source = self.cg.CGEventSourceCreate(PRIVATE_SOURCE)
        self._capture_lock = threading.Lock()
        self._rows_seen: tuple[float, list[dict[str, Any]]] = (0.0, [])

    # Foreign functions ---------------------------------------------------------------------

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
            (self.cf, "CFURLCreateFromFileSystemRepresentation", ref, [ref, c.c_char_p, c.c_long, c.c_bool]),
            (self.cf, "CFDictionaryCreate", ref, [ref, ref, ref, c.c_long, ref, ref]),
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
            (self.cg, "CGSessionCopyCurrentDictionary", ref, []),
            (self.cg, "CGRectMakeWithDictionaryRepresentation", c.c_bool, [ref, ref]),
            (self.cg, "CGEventPost", None, [c.c_uint32, ref]),
            (self.cg, "CGWindowListCopyWindowInfo", ref, [c.c_uint32, c.c_uint32]),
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

    # Permissions ---------------------------------------------------------------------------

    def permissions(self) -> dict[str, bool]:
        return {
            "screen_recording": bool(self.cg.CGPreflightScreenCaptureAccess()),
            "accessibility": bool(self.ax.AXIsProcessTrusted()),
        }

    def capability(self) -> dict[str, Any]:
        granted = self.permissions()
        missing = [label for key, label in (("screen_recording", "Screen Recording"),
                                            ("accessibility", "Accessibility")) if not granted[key]]
        reason = ""
        if missing:
            reason = (f"macOS has not given DaveLLM {' and '.join(missing)}. Open System Settings, Privacy & Security, "
                      "turn it on for the app that started DaveLLM (Terminal, if you started it there), "
                      "then restart DaveLLM.")
        return {
            "available": not missing,
            "driver": self.name,
            "platform": sys.platform,
            "reason": reason,
            "dpi_aware": True,
            "permissions": granted,
            "monitors": [monitor.__dict__ for monitor in self.monitors()],
        }

    def request_access(self) -> None:
        """Have macOS ask for what is missing. It shows each prompt once and never grants anything by itself."""
        if all(self.permissions().values()):
            return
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

    def _locked(self) -> bool:
        session = self.cg.CGSessionCopyCurrentDictionary()
        if not session:
            return False
        try:
            value = self.cf.CFDictionaryGetValue(session, self._name("CGSSessionScreenIsLocked"))
            return bool(value and self.cf.CFBooleanGetValue(value))
        finally:
            self.cf.CFRelease(session)

    def _need_input(self) -> None:
        if not self.ax.AXIsProcessTrusted():
            raise ComputerUseError(NO_INPUT)
        if self._locked():
            raise ComputerUseError(SCREEN_LOCKED)

    # Capture -------------------------------------------------------------------------------

    def monitors(self) -> list[MonitorInfo]:
        ids = (ctypes.c_uint32 * 16)()
        count = ctypes.c_uint32()
        if self.cg.CGGetActiveDisplayList(16, ids, ctypes.byref(count)):
            return []
        main = self.cg.CGMainDisplayID()
        monitors = []
        for index in range(count.value):
            bounds = self.cg.CGDisplayBounds(ids[index])
            mode = self.cg.CGDisplayCopyDisplayMode(ids[index])
            pixels = self.cg.CGDisplayModeGetPixelWidth(mode) if mode else 0
            if mode:
                self.cf.CFRelease(mode)
            scale = pixels / bounds.width if pixels and bounds.width else 1.0
            monitors.append(MonitorInfo(
                index, f"Display {index + 1}", int(bounds.x), int(bounds.y), int(bounds.width), int(bounds.height),
                int(round(72 * scale)), scale, ids[index] == main,
            ))
        return monitors

    def _monitor(self, monitor_id: int | None) -> MonitorInfo:
        for monitor in self.monitors():
            if monitor.id == monitor_id or (monitor_id is None and monitor.primary):
                return monitor
        raise ComputerUseError("Monitor is not available")

    def capture(self, monitor_id: int | None = None) -> Frame:
        if not self.cg.CGPreflightScreenCaptureAccess():
            raise ComputerUseError(NO_SCREEN)
        if self._locked():
            raise ComputerUseError(SCREEN_LOCKED)
        monitor = self._monitor(monitor_id)
        ratio = min(1.0, VISION_MAX_EDGE / max(monitor.width, monitor.height))
        width, height = max(1, round(monitor.width * ratio)), max(1, round(monitor.height * ratio))
        with self._capture_lock, tempfile.TemporaryDirectory(prefix="davellm-live-") as folder:
            path = os.path.join(folder, "screen.png")
            area = f"-R{monitor.origin_x},{monitor.origin_y},{monitor.width},{monitor.height}"
            try:
                subprocess.run(["/usr/sbin/screencapture", "-x", "-t", "png", area, path],
                               timeout=CAPTURE_TIMEOUT_SECONDS, check=True, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                rgb = self._decode(path, width, height)
            except (OSError, subprocess.SubprocessError) as exc:
                raise ComputerUseError("Screenshot capture failed") from exc
        return Frame(monitor, monitor.width, monitor.height, width, height,
                     encode_png(rgb, width, height), time.time(), rgb)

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

    # Accessibility lookups -----------------------------------------------------------------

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

    def _label(self, element: int, role: str, subrole: str) -> str:
        if subrole in WINDOW_BUTTONS:
            return WINDOW_BUTTONS[subrole]
        names = ("AXTitle", "AXDescription", "AXValue") if role == "AXStaticText" else ("AXTitle", "AXDescription", "AXHelp")
        for name in names:
            text = " ".join(self._attribute_text(element, name).split())
            if text:
                return text[:200]
        return ""

    def _describe(self, element: int) -> dict[str, str]:
        """Name the control at `element`, looking through plain text and pictures to the control that holds them."""
        inner = {"name": "", "role": ""}
        current = self.cf.CFRetain(element)
        try:
            for _ in range(6):
                role = self._attribute_text(current, "AXRole")
                subrole = self._attribute_text(current, "AXSubrole")
                kind = SUBROLES.get(subrole) or ROLES.get(role)
                if kind:
                    return {"name": self._label(current, role, subrole) or inner["name"], "role": kind}
                if role not in PASS_THROUGH_ROLES:
                    break
                if role in INNER_ROLES and not inner["name"]:
                    inner = {"name": self._label(current, role, subrole), "role": INNER_ROLES[role]}
                parent = self._attribute(current, "AXParent")
                if parent is None:
                    break
                self.cf.CFRelease(current)
                current = parent
        finally:
            self.cf.CFRelease(current)
        return inner

    def _element_at(self, x: int, y: int) -> int | None:
        """The retained element under a point, or None. The caller releases it."""
        out = ctypes.c_void_p()
        error = self.ax.AXUIElementCopyElementAtPosition(self._system, x, y, ctypes.byref(out))
        return out.value if not error and out.value else None

    def control_at(self, x: int, y: int) -> dict[str, str]:
        element = self._element_at(x, y)
        if element is None:
            return {"name": "", "role": ""}
        try:
            return self._describe(element)
        finally:
            self.cf.CFRelease(element)

    # Windows -------------------------------------------------------------------------------

    def _all_rows(self) -> list[dict[str, Any]]:
        """Everything on screen, front to back, including the menu bar and the Dock."""
        listing = self.cg.CGWindowListCopyWindowInfo(1 | 16, 0)  # on screen, without desktop elements
        if not listing:
            return []
        rows = []
        try:
            for index in range(self.cf.CFArrayGetCount(listing)):
                info = self.cf.CFArrayGetValueAtIndex(listing, index)

                def value(key: str) -> int | None:
                    return self.cf.CFDictionaryGetValue(info, self._name(key))
                bounds = CGRect()
                if value("kCGWindowBounds"):
                    self.cg.CGRectMakeWithDictionaryRepresentation(value("kCGWindowBounds"), ctypes.byref(bounds))
                app = self._text(value("kCGWindowOwnerName"))
                title = self._text(value("kCGWindowName"))
                pid, number = self._number(value("kCGWindowOwnerPID")), self._number(value("kCGWindowNumber"))
                rows.append({
                    "pid": pid, "number": number, "id": f"{pid}:{number}", "name": title,
                    # The window's own title comes first, because OWN_WINDOW matches from the start.
                    "title": (f"{title} - {app}" if title and app else title or app)[:200],
                    "layer": self._number(value("kCGWindowLayer")),
                    "box": (bounds.x, bounds.y, bounds.x + bounds.width, bounds.y + bounds.height),
                })
        finally:
            self.cf.CFRelease(listing)
        return rows

    def _window_rows(self) -> list[dict[str, Any]]:
        """Normal windows, front to back."""
        return [row for row in self._all_rows() if row["layer"] == 0]

    def _front_pid(self) -> int:
        app = self._attribute(self._system, "AXFocusedApplication")
        if app is None:
            return 0
        try:
            pid = ctypes.c_int32()
            return 0 if self.ax.AXUIElementGetPid(app, ctypes.byref(pid)) else pid.value
        finally:
            self.cf.CFRelease(app)

    def _front(self, rows: list[dict[str, Any]]) -> dict[str, Any] | None:
        pid = self._front_pid()
        if not pid:
            return rows[0] if rows else None
        return next((row for row in rows if row["pid"] == pid), {"id": f"{pid}:0", "title": ""})

    def windows(self) -> list[dict[str, Any]]:
        rows = self._window_rows()
        front = self._front(rows)
        return [{"id": row["id"], "title": row["title"], "active": row is front}
                for row in rows if row["title"]][:WINDOW_LIST_LIMIT]

    def active_window(self) -> dict[str, Any]:
        front = self._front(self._window_rows())
        if front is None:
            return {"id": "", "title": "", "active": False}
        return {"id": front["id"], "title": front["title"], "active": True}

    def _window_number(self, element: int) -> int:
        """The window an element belongs to, or 0 for the menu bar, an open menu and the Dock."""
        if self._window_of is None:
            return 0
        window = self._attribute(element, "AXWindow")
        if window is None:
            window = self.cf.CFRetain(element) if self._attribute_text(element, "AXRole") == "AXWindow" else None
        if window is None:
            return 0
        try:
            number = ctypes.c_uint32()
            return 0 if self._window_of(window, ctypes.byref(number)) else number.value
        finally:
            self.cf.CFRelease(window)

    def window_at(self, x: int, y: int) -> dict[str, Any]:
        rows = self._window_rows()
        front = self._front(rows)
        found = next((row for row in rows if _holds(row, x, y)), None)
        element = self._element_at(x, y)
        if element is not None:
            try:
                number, pid = self._window_number(element), ctypes.c_int32()
                known = not self.ax.AXUIElementGetPid(element, ctypes.byref(pid)) and pid.value
            finally:
                self.cf.CFRelease(element)
            if number:
                found = next((row for row in rows if row["number"] == number), found)
            elif known and self._window_of is not None:
                # A menu or the Dock: it belongs to an app, not to the window behind it. The app's front window
                # gives it a title, so DaveLLM's own menu bar counts as DaveLLM.
                title = next((row["title"] for row in rows if row["pid"] == pid.value), "")
                return {"id": f"{pid.value}:0", "title": title, "active": bool(front and front["id"].startswith(f"{pid.value}:"))}
        if found is None:
            return {"id": "", "title": "", "active": False}
        return {"id": found["id"], "title": found["title"], "active": found is front}

    def redraws_by_itself(self, x: int, y: int) -> bool:
        # Asked for many points of one comparison, so it reads one window list and asks no app.
        read_at, rows = self._rows_seen
        if time.monotonic() - read_at > 0.5:
            rows = [row for row in self._all_rows() if row["layer"] != DOCK_LAYER]
            self._rows_seen = time.monotonic(), rows
        top = next((row for row in rows if _holds(row, x, y)), None)
        if top is None:
            return False
        bar = top["layer"] in MENU_BAR_LAYERS and top["box"][3] - top["box"][1] <= 60  # its clock ticks
        return bar or bool(OWN_WINDOW.match(top["title"]))

    def focus(self, title: str | None, window_id: str | None, gate: ActionGate, token: int) -> dict[str, Any]:
        self._need_input()
        gate.check(token)
        rows = self._window_rows()
        if window_id:
            match = next((row for row in rows if row["id"] == window_id), None)
            if match is None and window_id.endswith(":0") and window_id[:-2].isdigit():
                match = {"pid": int(window_id[:-2]), "number": 0, "name": "", "title": ""}
        else:
            match = next((row for row in rows if title and title.lower() in row["title"].lower()), None)
        if match is None:
            raise ComputerUseError("Window was not found")

        def deliver() -> None:
            app = self.ax.AXUIElementCreateApplication(match["pid"])
            try:
                self.ax.AXUIElementSetMessagingTimeout(app, AX_TIMEOUT_SECONDS)
                self.ax.AXUIElementSetAttributeValue(app, self._name("AXFrontmost"), self._true)
                if match["number"]:
                    self._raise_window(app, match)
            finally:
                self.cf.CFRelease(app)
            self.delivered += 1

        gate.run(token, deliver)
        for _ in range(10):  # judged by what is in front, not by what the app answered
            gate.wait(0.05, token)
            now = self.active_window()
            if now["id"] == f"{match['pid']}:{match['number']}" or not match["number"] and self._front_pid() == match["pid"]:
                return now
        if self._front_pid() != match["pid"]:
            raise ComputerUseError(f"macOS did not let “{match['title'][:80] or 'the app'}” come to the front")
        return self.active_window()  # the app is in front with another of its windows, such as a dialog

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

    # Input ---------------------------------------------------------------------------------

    def _post(self, events: Sequence[int | None], gap: float = 0.0) -> None:
        for index, event in enumerate(events):
            if index and gap:
                time.sleep(gap)
            self.cg.CGEventPost(HID_TAP, event)

    def _send(self, events: Sequence[int | None], gate: ActionGate, token: int, gap: float = 0.0) -> None:
        """Send one batch whole. Stop waits for a batch already started, so a press always gets its release."""
        try:
            if not all(events):
                raise ComputerUseError(INPUT_REFUSED)

            def deliver() -> None:
                self._post(events, gap)
                self.delivered += 1

            gate.run(token, deliver)
        finally:
            self._free(events)

    def _free(self, events: Sequence[int | None]) -> None:
        for event in events:
            if event:
                self.cf.CFRelease(event)

    def _mouse(self, kind: int, x: int, y: int, button: int = 0, clicks: int = 0) -> int | None:
        event = self.cg.CGEventCreateMouseEvent(self._source, kind, CGPoint(x, y), button)
        if event:
            self.cg.CGEventSetFlags(event, 0)
            if clicks:
                self.cg.CGEventSetIntegerValueField(event, CLICK_STATE, clicks)
        return event

    def move(self, x: int, y: int, gate: ActionGate, token: int) -> None:
        self._need_input()
        self._send([self._mouse(MOVED, x, y)], gate, token)

    def _aim(self, x: int, y: int, gate: ActionGate, token: int) -> None:
        """Bring the pointer over the point first. An action that stops here has sent nothing that counts."""
        self.move(x, y, gate, token)
        self.delivered -= 1
        gate.wait(0.05, token)

    def click(self, x: int, y: int, button: str, count: int, gate: ActionGate, token: int) -> None:
        self._aim(x, y, gate, token)
        down, up, number = (RIGHT_DOWN, RIGHT_UP, 1) if button == "right" else (LEFT_DOWN, LEFT_UP, 0)
        self._send([self._mouse(kind, x, y, number, click) for click in range(1, max(1, count) + 1) for kind in (down, up)],
                   gate, token, gap=0.03)

    def drag(self, x: int, y: int, x2: int, y2: int, gate: ActionGate, token: int) -> None:
        self._aim(x, y, gate, token)
        self._send([self._mouse(LEFT_DOWN, x, y, 0, 1)], gate, token)
        try:
            steps = 12
            for index in range(1, steps + 1):
                gate.wait(0.02, token)  # apps start a drag only after they have seen the pointer move
                self._send([self._mouse(LEFT_DRAGGED, round(x + (x2 - x) * index / steps),
                                        round(y + (y2 - y) * index / steps))], gate, token)
            gate.wait(0.05, token)
            self._send([self._mouse(LEFT_UP, x2, y2, 0, 1)], gate, token)
        except BaseException:
            # Let go where the drag began, so what was being dragged is not dropped somewhere new.
            release = [event for event in (self._mouse(LEFT_DRAGGED, x, y), self._mouse(LEFT_UP, x, y, 0, 1)) if event]
            self._post(release, 0.02)
            self._free(release)
            raise

    def scroll(self, x: int, y: int, dx: int, dy: int, gate: ActionGate, token: int) -> None:
        self._aim(x, y, gate, token)
        # One notch is three lines, as with a wheel. Positive dx means right, which macOS counts as negative.
        self._send([self.cg.CGEventCreateScrollWheelEvent2(self._source, 1, 2, int(dy) * 3, -int(dx) * 3, 0)], gate, token)

    def _key(self, code: int, down: bool, flags: int, units: Sequence[int] = ()) -> int | None:
        event = self.cg.CGEventCreateKeyboardEvent(self._source, code, down)
        if event:
            base = self.cg.CGEventGetFlags(event) & ~ALL_MODIFIER_FLAGS
            self.cg.CGEventSetFlags(event, base | flags)
            if units:
                self.cg.CGEventKeyboardSetUnicodeString(event, len(units), (ctypes.c_uint16 * len(units))(*units))
        return event

    def type_text(self, text: str, gate: ActionGate, token: int) -> None:
        self._need_input()
        for kind, units in typing_units(text):
            code, typed = (NAMED_KEYS[LINE_KEYS[units[0]]], ()) if kind == "key" else (0, units)
            self._send([self._key(code, down, 0, typed) for down in (True, False)], gate, token)
            gate.wait(0.004, token)

    def key(self, combo: tuple[str, ...], gate: ActionGate, token: int) -> None:
        self._need_input()
        modifiers, code = key_codes(combo, active_layout())
        flags, presses, releases = 0, [], []
        for name in modifiers:
            releases.insert(0, (MODIFIER_KEYS[name], flags))
            flags |= MODIFIER_FLAGS[name]
            presses.append((MODIFIER_KEYS[name], flags))
        events = [self._key(held, True, now) for held, now in [*presses, (code, flags)]]
        events += [self._key(held, False, now) for held, now in [(code, flags), *releases]]
        self._send(events, gate, token, gap=0.01)

    def answered_by_system(self, combo: Sequence[str]) -> bool:
        return tuple(combo) in SYSTEM_COMBOS


def _holds(row: dict[str, Any], x: int, y: int) -> bool:
    left, top, right, bottom = row["box"]
    return left <= x < right and top <= y < bottom
