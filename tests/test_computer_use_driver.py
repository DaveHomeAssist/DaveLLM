"""Computer Use input rules, checked against the real Windows driver logic with a recorded user32.

The fake user32 stands in for Windows only at the SendInput boundary, so these run on any host.
tests/test_computer_use_windows.py runs the same driver against a real Windows desktop.
"""

import ctypes
import threading
import time
import zlib
from ctypes import wintypes

import numpy as np
import pytest

import davellm_computer_use as cu
from davellm_computer_use import (
    ActionGate, ComputerUseError, MockDriver, RunLog, StoppedError, WindowsDriver,
    classify_action, configure_runtime, normalize_combo, run_computer_tool, typing_units,
)

US_KEYS = {".": 0xBE, ",": 0xBC, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD, "'": 0xDE, "/": 0xBF, ";": 0xBA}
US_SHIFTED = {"?": "/", "+": "=", "_": "-", ":": ";"}
MOUSE_NAMES = {0x0002: "left down", 0x0004: "left up", 0x0008: "right down", 0x0010: "right up"}


class FakeUser32:
    """Records SendInput events. `accept` limits how many events of each call Windows takes."""

    def __init__(self, gate, stop_after_calls=None, accept=None):
        self.gate, self.stop_after_calls, self.accept = gate, stop_after_calls, accept
        self.calls, self.events = 0, []
        self.foreground, self.refuse_focus, self.iconic = 10, False, set()
        self.shown, self.titles = [], {10: "Live · DaveLLM", 20: "Untitled - Notepad"}
        self.classes = {30: "Shell_TrayWnd", 40: "Shell_SecondaryTrayWnd"}

    def GetSystemMetrics(self, index):
        return {76: 0, 77: 0, 78: 1920, 79: 1080}.get(index, 0)

    def VkKeyScanW(self, character):
        if character in US_KEYS:
            return US_KEYS[character]
        if character in US_SHIFTED:
            return 0x100 | US_KEYS[US_SHIFTED[character]]
        if character.isascii() and character.isalnum():
            return ord(character.upper())
        return -1

    def MapVirtualKeyW(self, vk, _kind):
        return vk & 0xFF

    def SendInput(self, count, array, _size):
        self.calls += 1
        taken = count if self.accept is None else min(count, self.accept)
        for index in range(taken):
            item = array[index]
            if item.type == 0:
                flags = item.union.mi.dwFlags
                name = next((label for bit, label in MOUSE_NAMES.items() if flags & bit), "move")
                self.events.append(name)
            elif item.union.ki.dwFlags & 0x0004:
                self.events.append(("unicode", item.union.ki.wScan, "up" if item.union.ki.dwFlags & 2 else "down"))
            else:
                self.events.append((item.union.ki.wVk, "up" if item.union.ki.dwFlags & 2 else "down"))
        self.accept = None
        if self.stop_after_calls is not None and self.calls >= self.stop_after_calls:
            self.gate.stop()
        return taken

    # Windows and focus
    def GetForegroundWindow(self):
        return self.foreground

    def SetForegroundWindow(self, hwnd):
        if self.refuse_focus:
            return 0
        self.foreground = hwnd
        return 1

    BringWindowToTop = SetForegroundWindow

    def IsWindow(self, hwnd):
        return hwnd in self.titles

    def IsIconic(self, hwnd):
        return hwnd in self.iconic

    def ShowWindow(self, hwnd, command):
        self.shown.append((hwnd, command))

    def GetAncestor(self, hwnd, _flags):
        return hwnd

    def WindowFromPoint(self, point):
        return point.x  # each column of this desktop belongs to the window with that number

    def GetClassNameW(self, hwnd, buffer, _length):
        buffer.value = self.classes.get(hwnd, "Notepad")
        return len(buffer.value)

    def GetWindowThreadProcessId(self, hwnd, _pointer):
        return hwnd

    def AttachThreadInput(self, *_args):
        return 1

    def GetWindowTextLengthW(self, hwnd):
        return len(self.titles.get(hwnd, ""))

    def GetWindowTextW(self, hwnd, buffer, _length):
        buffer.value = self.titles.get(hwnd, "")
        return len(buffer.value)


def windows_driver(**kwargs):
    driver = WindowsDriver.__new__(WindowsDriver)
    driver._ctypes, driver._wintypes = ctypes, wintypes
    driver._define_structs()
    gate = ActionGate()
    driver.user32 = FakeUser32(gate, **kwargs)
    return driver, gate, driver.user32


def held(events):
    """Keys and buttons that went down and never came up."""
    down = []
    for event in events:
        name, state = (event.rsplit(" ", 1) if isinstance(event, str) and " " in event
                       else (event[:-1], event[-1]) if isinstance(event, tuple) else (None, None))
        if state == "down":
            down.append(name)
        elif state == "up" and name in down:
            down.remove(name)
    return down


# Stop never leaves a key or a button down --------------------------------------------------

@pytest.mark.parametrize("stop_after", range(1, 12))
@pytest.mark.parametrize("action", ["hotkey", "click", "double", "drag"])
def test_stop_never_leaves_a_key_or_button_down(action, stop_after):
    driver, gate, user32 = windows_driver(stop_after_calls=stop_after)
    token = gate.token()
    try:
        if action == "hotkey":
            driver.key(("ctrl", "shift", "c"), gate, token)
        elif action == "drag":
            driver.drag(5, 5, 90, 90, gate, token)
        else:
            driver.click(5, 5, "left", 2 if action == "double" else 1, gate, token)
    except StoppedError:
        pass
    assert user32.events, "the action sent nothing, so this proves nothing"
    assert held(user32.events) == []


def test_a_partly_accepted_hotkey_is_released_and_reported():
    driver, gate, user32 = windows_driver(accept=1)
    with pytest.raises(ComputerUseError, match="did not accept"):
        driver.key(("ctrl", "c"), gate, gate.token())
    assert held(user32.events) == []


def test_a_stopped_drag_goes_back_to_where_it_started():
    driver, gate, user32 = windows_driver(stop_after_calls=3)
    sent = []
    original = driver._mouse
    driver._mouse = lambda x, y, flags, data=0: (sent.append((x, y, flags)), original(x, y, flags, data))[1]
    with pytest.raises(StoppedError):
        driver.drag(5, 6, 90, 90, gate, gate.token())
    assert sent[-1][:2] == (5, 6)


def test_nothing_is_sent_after_stop():
    driver, gate, user32 = windows_driver()
    token = gate.token()
    gate.stop()
    for call in (lambda: driver.click(1, 1, "left", 1, gate, token), lambda: driver.key(("a",), gate, token),
                 lambda: driver.type_text("hi", gate, token), lambda: driver.drag(1, 1, 2, 2, gate, token)):
        with pytest.raises(StoppedError):
            call()
    assert user32.events == []


def test_stop_waits_for_the_batch_already_handed_to_windows():
    driver, gate, user32 = windows_driver()
    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    original = user32.SendInput

    def blocked(count, array, size):
        started.set()
        assert release.wait(2)
        return original(count, array, size)

    user32.SendInput = blocked
    token = gate.token()
    errors = []

    def worker():
        try:
            driver.type_text("ab", gate, token)
        except StoppedError as exc:
            errors.append(str(exc))

    thread = threading.Thread(target=worker)
    thread.start()
    assert started.wait(2)

    def stopper():
        gate.stop()
        finished.set()

    threading.Thread(target=stopper).start()
    time.sleep(0.05)
    assert not finished.is_set(), "Stop returned while a batch was still in SendInput"
    release.set()
    thread.join(2)
    assert thread.is_alive() is False
    assert finished.wait(2)
    assert errors == ["Computer Use stopped"]
    typed = [event[1] for event in user32.events if isinstance(event, tuple) and event[0] == "unicode" and event[2] == "down"]
    assert typed == [ord("a")]


# Keys ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, combo", [
    (".", (".",)), ("-", ("-",)), ("+", ("+",)), ("ctrl+-", ("ctrl", "-")), ("ctrl++", ("ctrl", "+")),
    ("ctrl-c", ("ctrl", "c")), ("Ctrl+Shift+Esc", ("ctrl", "shift", "escape")), ("page-down", ("pagedown",)),
    ("Page_Down", ("pagedown",)), ("ctrl+Page Up", ("ctrl", "pageup")), ("Return", ("enter",)),
])
def test_combos_parse_to_the_keys_that_were_named(text, combo):
    assert normalize_combo(text) == combo


@pytest.mark.parametrize("name, vk", [(".", 0xBE), ("[", 0xDB), ("'", 0xDE), ("-", 0xBD), ("delete", 0x2E), ("a", 0x41)])
def test_each_key_presses_itself(name, vk):
    driver, gate, user32 = windows_driver()
    driver.key((name,), gate, gate.token())
    assert user32.events == [(vk, "down"), (vk, "up")]


def test_a_shifted_symbol_presses_shift_too():
    driver, gate, user32 = windows_driver()
    driver.key(("?",), gate, gate.token())
    assert user32.events == [(0x10, "down"), (0xBF, "down"), (0xBF, "up"), (0x10, "up")]


def test_an_unknown_key_is_refused_before_anything_is_pressed():
    driver, gate, user32 = windows_driver()
    with pytest.raises(ComputerUseError, match="not supported"):
        driver.key(("ctrl", "banana"), gate, gate.token())
    assert user32.events == []


# Typing --------------------------------------------------------------------------------------

def test_characters_outside_the_basic_plane_are_sent_as_two_units():
    driver, gate, user32 = windows_driver()
    driver.type_text("a😀", gate, gate.token())
    downs = [event[1] for event in user32.events if event[0] == "unicode" and event[2] == "down"]
    assert downs == [ord("a"), 0xD83D, 0xDE00]


def test_line_breaks_and_tabs_are_typed_as_their_keys():
    assert typing_units("a\r\nb\tc") == [("text", (97,)), ("key", (0x0D,)), ("text", (98,)), ("key", (0x09,)), ("text", (99,))]


# Focus and capture ----------------------------------------------------------------------------

def test_focus_fails_when_windows_keeps_another_window_in_front():
    driver, gate, user32 = windows_driver()
    user32.refuse_focus = True
    with pytest.raises(ComputerUseError, match="did not let"):
        driver.focus(None, "20", gate, gate.token())


def test_focus_restores_only_a_minimized_window():
    driver, gate, user32 = windows_driver()
    assert driver.focus(None, "20", gate, gate.token())["title"] == "Untitled - Notepad"
    assert user32.shown == []
    user32.foreground, user32.iconic = 10, {20}
    driver.focus(None, "20", gate, gate.token())
    assert user32.shown == [(20, 9)]


@pytest.mark.parametrize("window, by_itself", [(10, True), (30, True), (40, True), (20, False), (0, False)])
def test_only_davellm_and_the_taskbar_redraw_by_themselves(window, by_itself):
    """The Live view and the taskbar clock change all the time, whatever the last action did."""
    driver, _, _ = windows_driver()
    assert driver.redraws_by_itself(window, 5) is by_itself


class FakeGdi:
    def __init__(self, copied):
        self.copied, self.freed = copied, []

    def CreateCompatibleDC(self, _dc):
        return 2

    def CreateCompatibleBitmap(self, *_args):
        return 3

    def SelectObject(self, *_args):
        return 4

    def BitBlt(self, *_args):
        return self.copied

    def GetDIBits(self, _dc, _bitmap, _start, lines, *_args):
        return lines

    def DeleteObject(self, handle):
        self.freed.append(handle)

    def DeleteDC(self, handle):
        self.freed.append(handle)


@pytest.mark.parametrize("copied, desktop", [(0, 7), (1, 0)])
def test_a_refused_screen_copy_is_an_error_not_a_black_picture(copied, desktop):
    driver, _gate, user32 = windows_driver()
    driver.gdi32 = FakeGdi(copied)
    driver._monitor = lambda _id: cu.MonitorInfo(0, "Primary", 0, 0, 8, 4, 96, 1.0, True)
    user32.GetDC = lambda _hwnd: 1
    user32.ReleaseDC = lambda *_args: 1
    user32.OpenInputDesktop = lambda *_args: desktop
    user32.CloseDesktop = lambda _handle: 1
    with pytest.raises(ComputerUseError, match="locked or showing a protected prompt"):
        driver.capture()


# Which actions ask first ----------------------------------------------------------------------

@pytest.mark.parametrize("name, arguments", [
    ("computer.click", {"x": 1, "y": 1}),
    ("computer.click", {"x": 1, "y": 1, "intent": "routine"}),
    ("computer.click", {"x": 1, "y": 1, "target": "Notes"}),
    ("computer.click", {"x": 1, "y": 1, "target": "Send", "intent": "routine"}),
    ("computer.click", {"x": 1, "y": 1, "target": "Delete account", "intent": "routine"}),
    ("computer.click", {"x": 1, "y": 1, "target": "Pay now", "intent": "navigate"}),
    ("computer.click", {"x": 1, "y": 1, "target": "Notes", "intent": "purchase"}),
    ("computer.click", {"x": 1, "y": 1, "target": "Notes", "intent": "send message"}),
    ("computer.drag", {"x": 1, "y": 1, "x2": 5, "y2": 5, "target": "Recycle Bin", "intent": "routine"}),
    ("computer.key", {"keys": "ctrl+shift+esc"}),
    ("computer.key", {"keys": "shift+enter"}),
    ("computer.key", {"keys": "ctrl+enter"}),
    ("computer.key", {"keys": "space"}),
    ("computer.key", {"keys": "alt+s"}),
    ("computer.key", {"keys": "#"}),
    ("computer.key", {"keys": "delete"}),
    ("computer.key", {"keys": "alt+f4"}),
    ("computer.key", {"keys": "ctrl+c", "intent": "send"}),
    ("computer.type", {"text": "hello"}),
    ("computer.type", {"text": "hello\n", "intent": "routine"}),
    ("computer.type", {"text": "hello\r", "intent": "routine"}),
    ("computer.type", {"text": "a\tb", "intent": "routine"}),
    ("computer.type", {"text": " ", "intent": "routine"}),
    ("computer.type", {"text": "hello", "intent": "routine", "submit": True}),
])
def test_anything_not_known_to_be_routine_asks_first(name, arguments):
    result = classify_action(name, arguments)
    assert result["consequential"] is True
    assert result["reasons"], "the approval card has to say why it is asking"


@pytest.mark.parametrize("name, arguments", [
    ("computer.click", {"x": 1, "y": 1, "target": "Notes", "intent": "routine"}),
    ("computer.click", {"x": 1, "y": 1, "target": "Sent folder", "intent": "navigate"}),
    ("computer.type", {"text": "hello, world", "intent": "routine", "target": "Post title"}),
    ("computer.key", {"keys": "ctrl+c"}),
    ("computer.key", {"keys": "tab"}),
    ("computer.key", {"keys": "shift+right", "intent": "routine"}),
    ("computer.move", {"x": 1, "y": 1}),
    ("computer.scroll", {"x": 1, "y": 1, "dy": -3}),
    ("computer.focus", {"title": "Notes"}),
])
def test_routine_steps_do_not_ask(name, arguments):
    assert classify_action(name, arguments)["consequential"] is False


def test_the_real_control_under_the_pointer_overrides_the_models_label():
    click = {"x": 1, "y": 1, "target": "Notes", "intent": "routine"}
    assert classify_action("computer.click", click, control={"name": "Send now", "role": "button"})["consequential"] is True
    assert classify_action("computer.click", click, control={"name": "Archive", "role": "button"})["consequential"] is True
    assert classify_action("computer.click", click, control={"name": "Notes", "role": "button"})["consequential"] is False
    assert classify_action("computer.click", click, control={"name": "Untitled", "role": "window"})["consequential"] is True
    named = classify_action("computer.click", {"x": 1, "y": 1, "intent": "routine"}, control={"name": "Notes", "role": "button"})
    assert named["consequential"] is False


# What gets recorded, and where input may go ----------------------------------------------------

@pytest.fixture
def runtime():
    active = configure_runtime(True, "mock")
    active.begin(RunLog())
    active.capture()
    yield active
    configure_runtime(False)


def test_grid_coordinates_reach_the_matching_pixel(runtime):
    run_computer_tool("computer.click", {"x": 500, "y": 250})
    assert (runtime.driver.actions[-1]["x"], runtime.driver.actions[-1]["y"]) == (960, 270)
    runtime.log.space = "scaled"
    run_computer_tool("computer.click", {"x": 640, "y": 360})
    assert (runtime.driver.actions[-1]["x"], runtime.driver.actions[-1]["y"]) == (960, 540)


def test_a_point_off_the_scale_is_refused_not_moved_to_the_edge(runtime):
    with pytest.raises(ComputerUseError, match="outside"):
        run_computer_tool("computer.click", {"x": 1175, "y": 125})
    assert runtime.driver.actions == []
    assert runtime.log.history[-1].status == "failed"


def test_typing_cut_short_by_stop_is_recorded_with_what_was_delivered(runtime):
    driver, commit = runtime.driver, runtime.driver._commit

    def stop_after_three(gate, token, record):
        commit(gate, token, record)
        if len(driver.actions) == 3:
            runtime.stop()

    driver._commit = stop_after_three
    with pytest.raises(StoppedError):
        run_computer_tool("computer.type", {"text": "abcdef"})
    entry = runtime.log.history[-1]
    assert driver.typed == "abc"
    assert (entry.status, entry.result) == ("partial", "typed 3 of 6 characters, then stopped")


def test_an_action_is_on_the_timeline_before_its_input_is_sent(runtime):
    seen = []
    commit = runtime.driver._commit
    runtime.driver._commit = lambda *args: (seen.append(runtime.log.history[-1].status), commit(*args))
    run_computer_tool("computer.click", {"x": 10, "y": 10})
    assert seen == ["running"]
    assert runtime.log.history[-1].status == "done"


def test_each_run_keeps_its_own_history_and_frame(runtime):
    first = runtime.log
    run_computer_tool("computer.click", {"x": 10, "y": 10})
    second = RunLog(monitor_id=1)
    runtime.begin(second)
    runtime.capture()
    assert [item.name for item in first.history] == ["computer.click"] and second.history == []
    assert (first.frame.monitor.id, second.frame.monitor.id) == (0, 1)


def test_asking_for_another_monitor_moves_the_run_there(runtime):
    run_computer_tool("computer.screenshot", {"monitor": 1})
    assert runtime.capture().monitor.id == 1


def propose(runtime, name, arguments):
    """The model looks at the screen, then asks for one action."""
    runtime.capture()
    return runtime.expect(name, arguments)


CONTROL = {"id": "editor", "name": "Note", "role": "text field", "bounds": (0, 0, 1200, 700),
           "document_generation": "page one"}


@pytest.mark.parametrize("change", [
    {"id": "other"}, {"name": "Send"}, {"role": "button"}, {"bounds": (1, 0, 1200, 700)},
    {"document_generation": "page two"}, {"document_generation": None}, {"id": ""}, {"bounds": None},
])
@pytest.mark.parametrize("name, args", [
    ("computer.click", {"x": 500, "y": 250}), ("computer.type", {"text": "abc"}),
    ("computer.key", {"keys": "enter"}), ("computer.scroll", {"x": 500, "y": 250, "dy": 2}),
])
def test_delivery_compares_the_reviewed_control_in_the_same_window(runtime, change, name, args):
    current = dict(CONTROL)
    runtime.driver.control_at = lambda x, y: current
    runtime.driver.focused_control = lambda: current
    propose(runtime, name, args)
    current.update(change)
    with pytest.raises(ComputerUseError, match="review"):
        run_computer_tool(name, args)
    assert not runtime.driver.actions
    assert runtime.log.history[-1].status == "failed"


@pytest.mark.parametrize("incomplete", [
    {}, {"id": None}, {"id": " "}, {"bounds": (3, 3, 3, 3)}, {"bounds": (0, 0, 4, 4)}, {"role": ""},
])
def test_matching_incomplete_controls_are_not_proof(runtime, incomplete):
    args = {"x": 500, "y": 250}
    runtime.driver.control_at = lambda x, y: {**CONTROL, **incomplete} if incomplete else {}
    propose(runtime, "computer.click", args)
    with pytest.raises(ComputerUseError, match="review"):
        run_computer_tool("computer.click", args)
    assert not runtime.driver.actions


def test_typing_is_bound_to_focus_when_the_model_looked(runtime):
    current = dict(CONTROL)
    runtime.driver.focused_control = lambda: current
    runtime.capture()
    current["id"] = "another field"
    runtime.expect("computer.type", {"text": "hi"})
    with pytest.raises(ComputerUseError, match="review"):
        run_computer_tool("computer.type", {"text": "hi"})
    assert not runtime.driver.actions


@pytest.mark.parametrize("after", [1, 3])
def test_no_more_typing_or_submit_after_focus_moves(runtime, after):
    driver = runtime.driver
    driver.focused_control = lambda: CONTROL if len(driver.typed) < after else {**CONTROL, "id": "elsewhere"}
    args = {"text": "abc", "submit": True}
    propose(runtime, "computer.type", args)
    with pytest.raises(ComputerUseError, match="review"):
        run_computer_tool("computer.type", args)
    assert driver.typed == "abc"[:after]
    assert all(item["action"] == "type" for item in driver.actions)
    assert runtime.log.history[-1].status == "partial"
    assert f"typed {after} of 3" in runtime.log.history[-1].result


def test_drag_checks_the_drop_control_and_its_window(runtime):
    args = {"x": 100, "y": 100, "x2": 800, "y2": 100}
    drop = {**CONTROL, "id": "drop", "bounds": (1200, 0, 1800, 600)}
    runtime.driver.control_at = lambda x, y: CONTROL if x < 1200 else drop
    propose(runtime, "computer.drag", args)
    drop["id"] = "replacement"
    with pytest.raises(ComputerUseError, match="review"):
        run_computer_tool("computer.drag", args)
    propose(runtime, "computer.drag", args)
    runtime.driver.window_at = lambda x, y: runtime.driver.active_window() if x < 1200 else {"id": "8"}
    with pytest.raises(ComputerUseError, match="review"):
        run_computer_tool("computer.drag", args)
    assert not runtime.driver.actions


def test_window_generation_is_part_of_review_even_when_the_title_matches(runtime):
    args = {"keys": "ctrl+v"}
    runtime.driver._windows[0]["document_generation"] = 1
    propose(runtime, "computer.key", args)
    runtime.driver._windows[0]["document_generation"] = 2
    with pytest.raises(ComputerUseError, match="review"):
        run_computer_tool("computer.key", args)
    assert not runtime.driver.actions


def test_a_failed_review_cannot_be_retried_without_new_evidence(runtime):
    args = {"x": 500, "y": 250}
    propose(runtime, "computer.click", args)
    runtime.driver.control_at = lambda x, y: CONTROL
    for _ in range(2):
        with pytest.raises(ComputerUseError, match="review"):
            run_computer_tool("computer.click", args)
    assert not runtime.driver.actions


def test_a_late_control_read_cannot_authorize_a_later_action(runtime):
    args = {"x": 500, "y": 250}
    release, done = threading.Event(), threading.Event()

    def late(x, y):
        release.wait(3)
        done.set()
        return CONTROL

    runtime.driver.control_at = late
    with pytest.raises(TimeoutError):
        runtime.expect("computer.click", args, seconds=0.03)
    runtime.driver.control_at = lambda x, y: {**CONTROL, "id": "fresh"}
    runtime.expect("computer.click", args)
    release.set()
    assert done.wait(1)
    run_computer_tool("computer.click", args)
    assert len(runtime.driver.actions) == 1


def test_stop_during_delivery_lookup_still_wins(runtime):
    args = {"x": 500, "y": 250}
    runtime.driver.control_at = lambda x, y: CONTROL
    propose(runtime, "computer.click", args)
    runtime.driver.control_at = lambda x, y: runtime.stop() or CONTROL
    with pytest.raises(StoppedError):
        run_computer_tool("computer.click", args)
    assert not runtime.driver.actions and runtime.log.history[-1].status == "stopped"


def test_delivery_timeout_requires_review_and_a_late_answer_sends_nothing(runtime, monkeypatch):
    args = {"keys": "ctrl+v"}
    propose(runtime, "computer.key", args)
    release, done = threading.Event(), threading.Event()
    original = runtime.driver.focused_control

    def late():
        release.wait(3)
        done.set()
        return original()

    monkeypatch.setattr(cu, "CONTROL_NAME_SECONDS", 0.03)
    runtime.driver.focused_control = late
    try:
        with pytest.raises(ComputerUseError, match="review"):
            run_computer_tool("computer.key", args)
    finally:
        release.set()
    assert done.wait(1) and not runtime.driver.actions


def test_unreadable_window_at_delivery_requires_review(runtime):
    args = {"x": 500, "y": 250}
    propose(runtime, "computer.click", args)

    def broken(x, y):
        raise RuntimeError("unreadable")

    runtime.driver.window_at = broken
    with pytest.raises(ComputerUseError, match="review"):
        run_computer_tool("computer.click", args)
    assert not runtime.driver.actions


def test_driver_lookup_failure_at_delivery_is_private_and_sends_nothing(runtime):
    args = {"x": 100, "y": 100}
    propose(runtime, "computer.click", args)

    def unreadable(x, y):
        raise RuntimeError("private diagnostic")

    runtime.driver.control_at = unreadable
    with pytest.raises(ComputerUseError, match="review"):
        run_computer_tool("computer.click", args)
    assert "diagnostic" not in runtime.log.history[-1].result
    assert not runtime.driver.actions


def test_windows_binds_each_batch_to_the_reviewed_focused_element(runtime):
    driver, gate, user32 = windows_driver()
    user32.foreground = 20
    picture = runtime.log.frame
    driver.capture = lambda monitor: picture

    class Accessibility:
        def focused_control(self):
            return {**CONTROL, "id": "other" if user32.calls else "original"}

    driver._accessibility = Accessibility()
    runtime.driver, runtime.gate = driver, gate
    args = {"text": "ab"}
    propose(runtime, "computer.type", args)
    with pytest.raises(ComputerUseError, match="review"):
        run_computer_tool("computer.type", args)
    assert user32.events == [("unicode", ord("a"), "down"), ("unicode", ord("a"), "up")]


def test_windows_verifies_the_control_at_the_point_and_the_document(runtime):
    driver, gate, user32 = windows_driver()
    picture = runtime.log.frame
    driver.capture = lambda monitor: picture
    current = {**CONTROL, "role": "button", "window_id": "20"}

    class Accessibility:
        def control_at(self, x, y):
            assert (x, y) == (20, 270)
            return current

    driver._accessibility = Accessibility()
    runtime.driver, runtime.gate = driver, gate
    args = {"x": 10.5, "y": 250}
    propose(runtime, "computer.click", args)
    current["document_generation"] = "new page"
    with pytest.raises(ComputerUseError, match="review"):
        run_computer_tool("computer.click", args)
    assert not user32.events
    propose(runtime, "computer.click", args)
    run_computer_tool("computer.click", args)
    assert user32.events == ["move", "left down", "left up"]


def test_windows_reads_element_and_document_ids_without_using_a_field_value():
    reader = cu._Accessibility.__new__(cu._Accessibility)
    reader.ctypes, reader.RECT = ctypes, wintypes.RECT
    # A virtual field in a document hosted by a native window.
    roles = {11: 50004, 12: 50030, 13: 50032}
    released = []

    def read(element, slot, result, *args):
        if slot == 16:  # RawViewWalker
            return ctypes.c_void_p(99)
        if slot == 3:  # GetParentElement
            return ctypes.c_void_p(args[0].value + 1)
        if slot == 43:  # CurrentBoundingRectangle
            return wintypes.RECT(10, 20, 170, 80)
        return result({20: 123, 21: roles[element.value], 36: 20 if element.value == 13 else 0}[slot])

    reader._get = read
    reader._release = lambda obj: released.append(obj.value)
    reader._runtime_id = lambda obj: (42, obj.value)
    reader._name = lambda obj: "Note"
    result = reader._describe(ctypes.c_void_p(1), ctypes.c_void_p(11))
    assert result["id"] == (123, (42, 11)) and result["document_generation"] == (42, 12)
    assert result["hwnd"] == 20 and result["bounds"] == (10, 20, 170, 80)
    assert (result["role"], result["name"]) == ("text field", "Note")
    assert sorted(released) == [12, 13, 99]


def test_typing_goes_back_to_the_window_the_model_saw_after_an_approval(runtime):
    runtime.driver.focused = "Notes"
    propose(runtime, "computer.type", {"text": "hi"})
    runtime.driver.focused = "Live · DaveLLM"  # what clicking Approve does on the same PC
    run_computer_tool("computer.type", {"text": "hi"})
    assert runtime.driver.focused == "Notes"
    assert runtime.driver.typed == "hi"


def test_typing_is_refused_when_another_window_took_over(runtime):
    runtime.driver.focused = "Notes"
    propose(runtime, "computer.type", {"text": "hi"})
    runtime.driver.focused = "DaveLLM Mock Window"
    with pytest.raises(ComputerUseError, match="Nothing was sent"):
        run_computer_tool("computer.type", {"text": "hi"})
    assert runtime.driver.typed == ""


def test_typing_is_refused_when_the_target_window_will_not_come_back(runtime):
    runtime.driver.focused = "Notes"
    propose(runtime, "computer.type", {"text": "hi"})
    runtime.driver.focused = "Live · DaveLLM"
    runtime.driver.refuse_focus = True
    with pytest.raises(ComputerUseError):
        run_computer_tool("computer.type", {"text": "hi"})
    assert runtime.driver.typed == ""


def test_input_never_goes_to_davellms_own_window(runtime):
    runtime.driver.focused = "Live · DaveLLM"
    propose(runtime, "computer.type", {"text": "hi"})
    with pytest.raises(ComputerUseError, match="DaveLLM"):
        run_computer_tool("computer.type", {"text": "hi"})
    propose(runtime, "computer.click", {"x": 10, "y": 10})
    with pytest.raises(ComputerUseError, match="DaveLLM"):
        run_computer_tool("computer.click", {"x": 10, "y": 10})
    assert runtime.driver.actions == []


def test_typing_survives_you_looking_at_davellm_while_the_model_thinks(runtime):
    runtime.driver.focused = "Notes"
    runtime.capture()
    runtime.driver.focused = "Live · DaveLLM"
    runtime.expect("computer.type", {"text": "hi"})
    run_computer_tool("computer.type", {"text": "hi"})
    assert (runtime.driver.focused, runtime.driver.typed) == ("Notes", "hi")


def test_a_click_brings_back_the_window_that_was_under_the_point(runtime):
    runtime.driver.focused = "Notes"
    propose(runtime, "computer.click", {"x": 10, "y": 10})
    runtime.driver.focused = "Live · DaveLLM"
    run_computer_tool("computer.click", {"x": 10, "y": 10})
    assert [item["action"] for item in runtime.driver.actions] == ["focus", "click"]


def test_mock_driver_refuses_an_unknown_key_like_windows_does():
    driver, gate = MockDriver(), ActionGate()
    with pytest.raises(ComputerUseError, match="not supported"):
        driver.key(("banana",), gate, gate.token())


@pytest.mark.parametrize("keys", ["win", "win+e", "alt+tab", "ctrl+esc"])
def test_keys_that_windows_itself_answers_work_while_davellm_is_in_front(runtime, keys):
    runtime.driver.focused = "Live · DaveLLM"
    propose(runtime, "computer.key", {"keys": keys})
    run_computer_tool("computer.key", {"keys": keys})
    assert runtime.driver.actions[-1]["action"] == "key"


# Waiting for a named result ------------------------------------------------------------------------

def test_wait_ends_as_soon_as_the_named_window_is_in_front(runtime):
    threading.Timer(0.3, lambda: setattr(runtime.driver, "focused", "Notes")).start()
    began = time.monotonic()
    answer = run_computer_tool("computer.wait", {"seconds": 8, "expect_window": "NOTES"})
    assert answer["expected"] == "met" and time.monotonic() - began < 2


def test_wait_says_when_the_named_result_did_not_come(runtime):
    answer = run_computer_tool("computer.wait", {"seconds": 0.3, "expect_window": "Report"})
    assert answer["ok"] is True and answer["expected"] == "timed_out"
    assert "DaveLLM Mock Window" in answer["observed"]


def test_wait_can_watch_for_a_window_to_close(runtime):
    threading.Timer(0.3, lambda: runtime.driver._windows.pop(1)).start()
    assert run_computer_tool("computer.wait", {"seconds": 5, "expect_gone": "Notes"})["expected"] == "met"


def test_wait_can_watch_the_name_of_a_control(runtime):
    runtime.driver.controls = [{"box": (900, 200, 1000, 300), "name": "Play", "role": "button"}]
    threading.Timer(0.3, lambda: runtime.driver.controls[0].update(name="Pause")).start()
    answer = run_computer_tool("computer.wait", {"seconds": 5, "expect_label": "pause", "x": 500, "y": 250})
    assert answer["expected"] == "met"


@pytest.mark.parametrize("name, wanted, met", [
    ("Saved", "Saved", True), ("Saved N2", "saved", True), ("All changes saved.", "Saved", True), ("Pause (Space)", "Pause", True),
    ("Not saved", "Saved", False), ("NOT YET SAVED", "Saved", False), ("Unsaved", "Saved", False), ("Couldn\u2019t be saved", "Saved", False),
    ("Can't save", "Save", False), ("Save failed", "Save", False), ("Saved: error 5", "Saved", False), ("No longer saved", "Saved", False),
    ("Saving", "Save", False), ("Resend", "Send", False), ("", "Saved", False),
    ("Not saved", "Not saved", True), ("Save failed: disk full", "failed", True), ("C++ (Debug)", "C++", True), ("\u5df2\u4fdd\u5b58 2", "\u4fdd\u5b58", True),
])
def test_a_label_that_denies_the_wanted_one_does_not_count(runtime, name, wanted, met):
    runtime.driver.controls = [{"box": (900, 200, 1000, 300), "name": name, "role": "text"}]
    answer = run_computer_tool("computer.wait", {"seconds": 0.05, "expect_label": wanted, "x": 500, "y": 250})
    assert answer["expected"] == ("met" if met else "timed_out")
    assert f"\u201c{name or 'unnamed'}\u201d" in answer["observed"]


WAIT_SAVED = {"seconds": 0.5, "expect_label": "Saved", "x": 500, "y": 250}


@pytest.fixture
def status_line(runtime, monkeypatch):
    """A status line that is also in the picture. `press` is what the app does with a click."""
    driver = runtime.driver
    line = {"box": (900, 250, 1020, 290), "name": "Ready", "role": "text"}
    driver.controls = [line]
    plain, click = driver.capture, driver.click

    def capture(monitor_id=None, region=None):
        frame = plain(monitor_id, region)
        picture = np.frombuffer(frame.rgb, dtype=np.uint8).reshape(frame.scaled_height, frame.scaled_width, 3).copy()
        left, top, right, bottom = (round(edge * frame.scale_x) for edge in line["box"])
        picture[top:bottom, left:right] = zlib.crc32(line["name"].encode()) % 251
        frame.rgb = picture.tobytes()
        return frame

    def press(change):
        def act(*args):
            click(*args)
            change()
        monkeypatch.setattr(driver, "click", act)
        run_computer_tool("computer.click", {"x": 100, "y": 900})

    monkeypatch.setattr(driver, "capture", capture)
    line["press"] = press
    return line


def test_a_label_that_came_with_the_last_input_counts(status_line):
    status_line["press"](lambda: status_line.update(name="Saved"))
    assert run_computer_tool("computer.wait", WAIT_SAVED)["expected"] == "met"


def test_a_label_left_from_before_the_last_input_does_not_count(status_line):
    status_line["name"] = "Saved"
    status_line["press"](lambda: None)
    answer = run_computer_tool("computer.wait", WAIT_SAVED)
    assert answer["expected"] == "already" and answer["waited"] >= 0.5, "it had the whole time to change"
    assert "\u201cSaved\u201d" in answer["observed"] and "before the last input" in answer["observed"]


@pytest.mark.parametrize("steps", [["Saved N2"], ["Saving", "Saved"]])
def test_an_old_label_that_changes_during_the_wait_counts(status_line, steps):
    status_line["name"] = "Saved"
    status_line["press"](lambda: None)
    for number, name in enumerate(steps, 1):
        threading.Timer(0.5 * number, lambda name=name: status_line.update(name=name)).start()
    answer = run_computer_tool("computer.wait", {**WAIT_SAVED, "seconds": 5})
    assert answer["expected"] == "met" and 0.5 * len(steps) <= answer["waited"] < 3
    assert steps[-1] in answer["observed"]


def test_an_old_label_that_turns_into_a_no_does_not_count(status_line):
    status_line["name"] = "Saved"
    status_line["press"](lambda: None)
    threading.Timer(0.2, lambda: status_line.update(name="Not saved")).start()
    answer = run_computer_tool("computer.wait", {**WAIT_SAVED, "seconds": 1})
    assert answer["expected"] == "timed_out" and "Not saved" in answer["observed"]


def test_a_label_counts_at_once_when_nothing_was_sent_before(status_line):
    status_line["name"] = "Saved"
    assert run_computer_tool("computer.wait", WAIT_SAVED) | {"waited": 0} == {
        "ok": True, "waited": 0, "expected": "met", "observed": "the control there is \u201cSaved\u201d"}


def test_an_input_that_was_refused_does_not_move_the_comparison(status_line):
    status_line["press"](lambda: status_line.update(name="Saved"))
    with pytest.raises(ComputerUseError):
        run_computer_tool("computer.type", {"text": ""})
    assert run_computer_tool("computer.wait", WAIT_SAVED)["expected"] == "met"


def test_a_picture_that_cannot_be_taken_stops_no_input(status_line, runtime, monkeypatch):
    status_line["name"] = "Saved"
    monkeypatch.setattr(runtime.driver, "capture", lambda *_: (_ for _ in ()).throw(ComputerUseError("no picture")))
    status_line["press"](lambda: None)
    assert runtime.driver.actions and run_computer_tool("computer.wait", WAIT_SAVED)["expected"] == "already"


def test_a_label_without_a_point_is_refused(runtime):
    with pytest.raises(ComputerUseError, match="x and y"):
        run_computer_tool("computer.wait", {"expect_label": "Pause"})


def test_davellms_own_window_never_counts_as_the_expected_one(runtime):
    runtime.driver.focused = "Live · DaveLLM"
    assert run_computer_tool("computer.wait", {"seconds": 0.2, "expect_window": "DaveLLM"})["expected"] == "timed_out"


def test_an_app_that_does_not_answer_cannot_hold_a_wait_past_its_time(runtime, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(runtime.driver, "control_at", lambda x, y: release.wait(20) and {} or {"name": "", "role": ""})
    began = time.monotonic()
    answer = run_computer_tool("computer.wait", {"seconds": 0.5, "expect_label": "Pause", "x": 1, "y": 1})
    release.set()
    assert answer["expected"] == "timed_out" and time.monotonic() - began < 2


def test_stop_ends_a_wait_for_a_result(runtime):
    threading.Timer(0.2, runtime.stop).start()
    began = time.monotonic()
    with pytest.raises(StoppedError):
        run_computer_tool("computer.wait", {"seconds": 9, "expect_window": "Report"})
    assert time.monotonic() - began < 2


# Close-ups ------------------------------------------------------------------------------------------

def test_a_close_up_keeps_the_pixels_the_whole_screenshot_loses(runtime):
    """The mock pointer is a 9 pixel square. The screenshot of a 1920 screen shrinks it; a close-up enlarges it."""
    runtime.driver.cursor = (600, 600)
    region = (480, 540, 480, 270)
    frame = runtime.driver.capture(0, region)
    assert (frame.scaled_width, frame.scaled_height) == (960, 540), "two picture pixels for each screen pixel"
    pixels = np.frombuffer(frame.rgb, dtype=np.uint8).reshape(540, 960, 3)
    down, across = np.nonzero(pixels[:, :, 0] == 240)
    assert (across.min() // 2 + 480, across.max() // 2 + 480) == (596, 604)
    assert (down.min() // 2 + 540, down.max() // 2 + 540) == (596, 604)


@pytest.mark.parametrize("space", ["grid", "scaled"])
@pytest.mark.parametrize("monitor", [
    cu.MonitorInfo(0, "Primary", 0, 0, 1920, 1080, 144, 1.5, True), cu.MonitorInfo(1, "Left", -2560, -200, 2560, 1440, 192, 2.0, False),
])
def test_every_point_of_a_close_up_maps_back_to_the_same_screen_pixel(space, monitor):
    region = (333, 217, 401, 299)
    width, height = cu.closeup_size(401, 299, 1.0)
    frame = cu.Frame(monitor, 401, 299, width, height, b"", 0.0, region=region)
    across, down = (cu.GRID, cu.GRID) if space == "grid" else (width, height)
    for x, y in ((0, 0), (200, 150), (400, 298)):
        point = ((x + 0.5) * across / 401, (y + 0.5) * down / 299)
        wanted = (monitor.origin_x + 333 + x, monitor.origin_y + 217 + y)
        got = cu.map_point(*point, frame, space)
        assert abs(got[0] - wanted[0]) <= 1 and abs(got[1] - wanted[1]) <= 1
        assert abs(cu.frame_point(*wanted, frame)[0] - x * width / 401) <= 1
    left, top = cu.map_point(0, 0, frame, space)
    right, bottom = cu.map_point(across, down, frame, space)
    assert (left, top) == (monitor.origin_x + 333, monitor.origin_y + 217)
    assert (right, bottom) == (monitor.origin_x + 333 + 400, monitor.origin_y + 217 + 298), "never past the close-up"


@pytest.mark.parametrize("box, region", [
    ({"x": 250, "y": 500, "x2": 500, "y2": 750}, (480, 540, 480, 270)),
    ({"x": 500, "y": 750, "x2": 250, "y2": 500}, (480, 540, 480, 270)),  # corners the other way round
    ({"x": 500, "y": 500, "x2": 500, "y2": 500}, (896, 476, 128, 128)),  # a point becomes a small area around it
    ({"x": 1000, "y": 1000, "x2": 1000, "y2": 1000}, (1792, 952, 128, 128)),
    ({"x": 0, "y": 0, "x2": 1000, "y2": 1000}, (0, 0, 1920, 1080)),
])
def test_the_area_to_zoom_is_read_forgivingly_and_stays_on_the_monitor(runtime, box, region):
    run_computer_tool("computer.zoom", box)
    assert runtime.log.zoom == region


def test_a_close_up_of_a_close_up_goes_further_in(runtime):
    run_computer_tool("computer.zoom", {"x": 0, "y": 0, "x2": 500, "y2": 500})
    runtime.zoomed()
    run_computer_tool("computer.zoom", {"x": 500, "y": 500, "x2": 1000, "y2": 1000})
    assert runtime.log.zoom == (480, 270, 480, 270)


def test_an_area_off_the_scale_is_refused(runtime):
    with pytest.raises(ComputerUseError, match="outside"):
        run_computer_tool("computer.zoom", {"x": 0, "y": 0, "x2": 1920, "y2": 500})
    assert runtime.log.zoom is None


def test_windows_copies_only_the_area_asked_for():
    driver, _gate, user32 = windows_driver()
    gdi, copies = FakeGdi(1), []
    gdi.BitBlt = lambda *args: copies.append(args) or 1
    driver.gdi32 = gdi
    driver._monitor = lambda _id: cu.MonitorInfo(1, "Left", -1920, 40, 1920, 1080, 96, 1.0, False)
    user32.GetDC = lambda _hwnd: 1
    user32.ReleaseDC = lambda *_args: 1
    user32.OpenInputDesktop = lambda *_args: 7
    user32.CloseDesktop = lambda _handle: 1
    frame = driver.capture(1, (100, 50, 200, 80))
    _to, _x, _y, width, height, _from, left, top, _how = copies[0]
    assert (width, height, left, top) == (200, 80, -1820, 90)
    assert (frame.physical_width, frame.physical_height, frame.region) == (200, 80, (100, 50, 200, 80))
    assert (frame.scaled_width, frame.scaled_height) == (1200, 480)


@pytest.mark.parametrize("width, height, scale", [(128, 128, 1.0), (300, 200, 1.0), (128, 128, 2.0), (90, 400, 1.0)])
def test_enlarging_never_makes_a_close_up_cost_the_model_more_than_a_screenshot(width, height, scale):
    across, down = cu.closeup_size(width, height, scale)
    assert across * down <= 1280 * 800 and max(across, down) <= 1280
    assert across % (width * scale) == 0 and across >= width * scale


def test_only_a_picture_that_is_used_is_encoded(runtime, monkeypatch):
    """A wait takes several screenshots to compare; encoding each one costs more than comparing it."""
    encoded, encode = [], cu.encode_png
    monkeypatch.setattr(cu, "encode_png", lambda *args: encoded.append(1) or encode(*args))
    frames = [runtime.look().frame for _ in range(3)]
    assert encoded == []
    assert frames[-1].png.startswith(b"\x89PNG") and frames[-1].png is frames[-1].png
    assert len(encoded) == 1
