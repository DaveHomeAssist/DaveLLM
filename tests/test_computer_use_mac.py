"""macOS driver rules, checked against a made-up Mac.

FakeMac stands in for macOS only at the system-call boundary (`MacApi`), so these run on any host and
send no real input. The real calls need a Mac with permissions granted.
"""

import asyncio
import os
import sys
import threading
import time
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

import davellm_computer_loop as loop
import davellm_computer_mac as mac
import davellm_computer_use as cu
from davellm_computer_use import ActionGate, ComputerUseError, RunLog, StoppedError, classify_action, normalize_combo

US = "com.apple.keylayout.US"
MOUSE = {mac.MOVED: "move", mac.LEFT_DOWN: "left down", mac.LEFT_UP: "left up", mac.RIGHT_DOWN: "right down",
         mac.RIGHT_UP: "right up", mac.LEFT_DRAGGED: "drag"}


def row(pid, number, app, name, box=(0, 0, 1440, 900), layer=0, alpha=1.0):
    return {"pid": pid, "number": number, "app": app, "name": name, "box": box, "layer": layer, "alpha": alpha}


def element(role, title="", subrole="", description="", value=""):
    return {"role": role, "subrole": subrole, "title": title, "description": description, "value": value}


def test_a_picture_is_taken_without_the_pointer(monkeypatch):
    """A pointer in the picture makes a click that did nothing look like a change, and hides what it points at (DLQ-135)."""
    calls = []
    api = object.__new__(mac.MacApi)
    monkeypatch.setattr(mac.subprocess, "run", lambda args, **_: calls.append(args))
    monkeypatch.setattr(api, "_decode", lambda path, width, height: b"")
    api.screenshot((0, 0, 1440, 900), 1440, 900)
    api.screenshot((100, 200, 320, 160), 640, 320)
    assert [args[:-1] for args in calls] == [
        ["/usr/sbin/screencapture", "-x", "-t", "png", "-R0,0,1440,900"],
        ["/usr/sbin/screencapture", "-x", "-t", "png", "-R100,200,320,160"],
    ]


class FakeMac:
    def __init__(self):
        self.screen, self.trusted, self.is_locked, self.refuse_focus = True, True, False, False
        self.keyboard = US
        self.rows = [row(20, 7, "TextEdit", "Notes"), row(10, 3, "Electron", "Live · DaveLLM")]
        self.front = 20
        self.under = (0, [])
        self.focus = (20, [{**element("AXTextArea", "Body"), "id": "body", "bounds": (0, 0, 600, 400)}])
        self.events, self.held = [], set()
        self.gate, self.stop_after = None, None

    def _sent(self, event):
        self.events.append(event)
        if self.stop_after is not None and len(self.events) >= self.stop_after:
            self.gate.stop()

    def request_access(self):
        self.asked = True

    def permissions(self):
        return {"screen_recording": self.screen, "accessibility": self.trusted}

    def locked(self):
        return self.is_locked

    def layout(self):
        return self.keyboard

    def displays(self):
        return [{"box": (0, 0, 1440, 900), "pixels": 2880, "main": True},
                {"box": (-1920, -100, 0, 980), "pixels": 1920, "main": False}]

    def screenshot(self, box, width, height):
        return bytes([9, 8, 7]) * (width * height)

    def window_rows(self):
        return [dict(item) for item in self.rows]

    def front_pid(self):
        return self.front

    def elements_at(self, x, y):
        return self.under

    def focused_elements(self):
        return self.focus

    def bring_forward(self, pid, number, name):
        if self.refuse_focus:
            return
        self.front = pid
        self.rows.sort(key=lambda item: (item["pid"] != pid, item["number"] != number))

    def mouse(self, kind, x, y, button, clicks):
        name = MOUSE[kind]
        if name.endswith("down"):
            self.held.add(name[:-5])
        if name.endswith("up"):
            self.held.discard(name[:-3])
        self._sent((name, x, y, clicks))

    def scroll(self, lines_up, lines_left):
        self._sent(("scroll", lines_up, lines_left))

    def key(self, code, down, flags, units):
        (self.held.add if down else self.held.discard)(code)
        self._sent((code, "down" if down else "up", flags, tuple(units)))


@pytest.fixture
def desktop():
    api = FakeMac()
    driver, gate = mac.MacDriver(api), ActionGate()
    api.gate = gate
    return api, driver, gate


@pytest.fixture
def runtime():
    api = FakeMac()
    cu.configure_runtime(True, "mock")
    cu.RUNTIME.driver = mac.MacDriver(api)
    api.gate = cu.RUNTIME.gate
    cu.RUNTIME.begin(RunLog())
    cu.RUNTIME.capture()
    yield api, cu.RUNTIME
    cu.configure_runtime(False)


ACTIONS = {
    "click": lambda d, g, t: d.click(5, 6, "left", 2, g, t),
    "right click": lambda d, g, t: d.click(5, 6, "right", 1, g, t),
    "drag": lambda d, g, t: d.drag(5, 6, 300, 200, g, t),
    "hotkey": lambda d, g, t: d.key(("win", "shift", "z"), g, t),
    "typing": lambda d, g, t: d.type_text("a\n😀", g, t),
}


# Stop -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("stop_after", range(1, 8))
def test_stop_never_leaves_a_key_or_button_down(desktop, action, stop_after):
    api, driver, gate = desktop
    api.stop_after = stop_after
    try:
        ACTIONS[action](driver, gate, gate.token())
    except StoppedError:
        pass
    assert api.held == set()


@pytest.mark.parametrize("action", ACTIONS)
def test_nothing_is_sent_after_stop(desktop, action):
    api, driver, gate = desktop
    token = gate.token()
    gate.stop()
    with pytest.raises(StoppedError):
        ACTIONS[action](driver, gate, token)
    assert api.events == []


def test_stop_waits_for_the_click_already_being_sent(desktop):
    api, driver, gate = desktop
    pressed, original = threading.Event(), api.mouse

    def slow(kind, *rest):
        original(kind, *rest)
        if kind == mac.LEFT_DOWN:
            pressed.set()
            time.sleep(0.1)

    api.mouse = slow
    worker = threading.Thread(target=driver.click, args=(5, 6, "left", 1, gate, gate.token()))
    worker.start()
    assert pressed.wait(2)
    gate.stop()
    sent = list(api.events)
    worker.join(2)
    assert api.events == sent and api.held == set()


def test_a_stopped_drag_lets_go_where_it_began(desktop):
    api, driver, gate = desktop
    api.stop_after = 5
    with pytest.raises(StoppedError):
        driver.drag(5, 6, 300, 200, gate, gate.token())
    assert api.events[-1][:3] == ("left up", 5, 6)


# Input ------------------------------------------------------------------------------------------

def test_a_double_click_counts_its_presses(desktop):
    api, driver, gate = desktop
    driver.click(5, 6, "left", 2, gate, gate.token())
    assert [(name, clicks) for name, _, _, clicks in api.events] == [
        ("move", 0), ("left down", 1), ("left up", 1), ("left down", 2), ("left up", 2)]


def test_a_command_hotkey_holds_command_around_the_key(desktop):
    api, driver, gate = desktop
    driver.key(normalize_combo("cmd+c"), gate, gate.token())
    command, c = mac.MODIFIER_KEYS["win"], mac.US_KEYS["c"]
    flag = mac.MODIFIER_FLAGS["win"]
    assert [event[:3] for event in api.events] == [
        (command, "down", flag), (c, "down", flag), (c, "up", flag), (command, "up", 0)]


def test_a_shifted_symbol_presses_shift_too(desktop):
    api, driver, gate = desktop
    driver.key(normalize_combo("cmd++"), gate, gate.token())
    assert {event[0] for event in api.events} == {
        mac.MODIFIER_KEYS["win"], mac.MODIFIER_KEYS["shift"], mac.US_KEYS["="]}


@pytest.mark.parametrize("combo, layout", [("a+b", US), ("§", US), ("insert", US), ("cmd+a", "com.apple.keylayout.French")])
def test_a_key_this_mac_cannot_press_is_refused_before_anything_is_sent(desktop, combo, layout):
    api, driver, gate = desktop
    api.keyboard = layout
    with pytest.raises(ComputerUseError):
        driver.key(normalize_combo(combo), gate, gate.token())
    assert api.events == []


def test_typing_sends_characters_as_text_and_line_breaks_as_return(desktop):
    api, driver, gate = desktop
    api.keyboard = "com.apple.keylayout.French"  # typed text does not depend on the layout
    driver.type_text("é\n😀", gate, gate.token())
    downs = [event for event in api.events if event[1] == "down"]
    assert [event[3] for event in downs] == [(0xE9,), (), (0xD83D, 0xDE00)]
    assert downs[1][0] == mac.NAMED_KEYS["enter"]
    assert driver.delivered == 3


def test_scroll_right_is_negative_on_a_mac(desktop):
    api, driver, gate = desktop
    driver.scroll(5, 6, 2, -1, gate, gate.token())
    assert api.events[-1] == ("scroll", -3, -6)


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("problem, words", [("trusted", "Accessibility"), ("is_locked", "locked")])
def test_no_input_without_permission_or_on_a_locked_screen(desktop, action, problem, words):
    api, driver, gate = desktop
    setattr(api, problem, problem == "is_locked")
    with pytest.raises(ComputerUseError, match=words):
        ACTIONS[action](driver, gate, gate.token())
    assert api.events == []


# Screen and windows -----------------------------------------------------------------------------

def test_a_retina_picture_uses_the_points_that_clicks_use(desktop):
    _, driver, _ = desktop
    frame = driver.capture(None)
    assert (frame.physical_width, frame.physical_height) == (1440, 900)
    assert (frame.scaled_width, frame.scaled_height) == (1280, 800)
    assert frame.monitor.scale == 2.0
    left = driver.capture(1)
    assert cu.map_point(0, 0, left) == (-1920, -100)


@pytest.mark.parametrize("problem, words", [("screen", "Screen Recording"), ("is_locked", "locked")])
def test_a_screen_that_cannot_be_read_is_an_error(desktop, problem, words):
    api, driver, _ = desktop
    setattr(api, problem, problem == "is_locked")
    with pytest.raises(ComputerUseError, match=words):
        driver.capture(None)


def test_missing_permissions_are_named_with_the_program_to_allow(desktop):
    api, driver, _ = desktop
    assert driver.capability()["available"] is True
    api.trusted = False
    state = driver.capability()
    assert state["available"] is False
    assert "Accessibility" in state["reason"] and "Screen Recording" not in state["reason"]
    assert os.path.realpath(sys.executable) in state["reason"]


def test_window_titles_are_plain_so_davellms_own_window_is_recognized(desktop):
    api, driver, _ = desktop
    api.rows.append(row(30, 9, "Finder", ""))
    api.rows.append(row(31, 10, "Dock", "Dock", layer=20))
    titles = [item["title"] for item in driver.windows()]
    assert titles == ["Notes", "Live · DaveLLM", "Finder"]
    assert cu.OWN_WINDOW.match(titles[1])
    assert driver.active_window() == {"id": "20:7", "title": "Notes", "active": True, "app": "TextEdit"}


def test_the_window_under_a_point_is_the_one_that_gets_the_click(desktop):
    api, driver, _ = desktop
    api.rows.insert(0, row(50, 1, "Overlay", "clear", alpha=0.0))
    api.rows.insert(1, row(51, 2, "Ring", "passes clicks through", layer=25))
    api.under = (20, [element("AXTextArea")])
    assert driver.window_at(100, 100)["id"] == "20:7"
    api.under = (0, [])  # the app did not answer, so go by what is drawn on top
    assert driver.window_at(100, 100)["id"] == "51:2"
    assert driver.window_at(5000, 100)["id"] == ""


@pytest.mark.parametrize("rows", [
    [row(10, 93, "Electron", "", (300, 0, 500, 300), layer=101)],  # a menu that is open
    [row(2, 91, "Window Server", "Menubar", (0, 0, 1440, 25), layer=24)],  # its name in the menu bar
])
def test_davellms_own_menu_counts_as_davellm(desktop, rows):
    api, driver, _ = desktop
    below_the_bar = [{**item, "box": (0, 25, 1440, 900)} for item in api.rows]
    api.rows, api.under = rows + below_the_bar, (10, [element("AXMenuItem", "Close Window")])
    assert driver.window_at(400, 10)["title"] == "Live · DaveLLM"
    api.under = (20, [element("AXMenuItem", "Close Window")])
    assert not cu.OWN_WINDOW.match(driver.window_at(400, 10)["title"])


def test_focus_finds_a_window_by_app_name_and_checks_it_came_forward(desktop):
    api, driver, gate = desktop
    api.front = 10
    assert driver.focus("textedit", None, gate, gate.token())["id"] == "20:7"
    api.front, api.refuse_focus = 10, True
    with pytest.raises(ComputerUseError, match="did not let"):
        driver.focus(None, "20:7", gate, gate.token())
    with pytest.raises(ComputerUseError, match="not found"):
        driver.focus(None, "99:1", gate, gate.token())


# Controls ---------------------------------------------------------------------------------------

def test_mac_rechecks_the_parent_button_after_moving_the_pointer(runtime):
    api, active = runtime
    button = {**element("AXButton"), "id": "first", "bounds": (0, 0, 500, 500)}
    api.under = (20, [element("AXStaticText", value="Notes"), button])
    args = {"x": 100, "y": 200}
    assert active.expect("computer.click", args)["name"] == "Notes"
    mouse = api.mouse

    def move(*event):
        mouse(*event)
        button["id"] = "second"

    api.mouse = move
    with pytest.raises(ComputerUseError, match="review"):
        cu.run_computer_tool("computer.click", args)
    assert [event[0] for event in api.events] == ["move"]
    active.expect("computer.click", args)
    cu.run_computer_tool("computer.click", args)
    assert [event[0] for event in api.events[-3:]] == ["move", "left down", "left up"]


def test_mac_requires_the_same_focused_element_even_without_a_name(runtime):
    api, active = runtime
    args = {"text": "hi"}
    field = api.focus[1][0]
    field["title"] = ""
    active.capture()
    active.expect("computer.type", args)
    field["id"] = "replacement"
    with pytest.raises(ComputerUseError, match="review"):
        cu.run_computer_tool("computer.type", args)
    assert not api.events
    active.capture()
    active.expect("computer.type", args)
    cu.run_computer_tool("computer.type", args)
    assert len(api.events) == 4 and not api.held


def test_mac_focus_must_belong_to_the_window_that_will_receive_input(runtime):
    api, active = runtime
    api.focus = (80, api.focus[1])
    active.capture()
    args = {"keys": "cmd+v"}
    active.expect("computer.key", args)
    with pytest.raises(ComputerUseError, match="review"):
        cu.run_computer_tool("computer.key", args)
    assert not api.events


def test_mac_document_and_native_role_cannot_change_behind_the_same_button(runtime):
    api, active = runtime
    button = {**element("AXButton", "Notes"), "id": "a", "bounds": (0, 0, 400, 400), "document_generation": 1}
    api.under = (20, [button])
    args = {"x": 100, "y": 100}
    for update in ({"document_generation": 2}, {"role": "AXPopUpButton"}, {"window_id": "20:99"}):
        active.expect("computer.click", args)
        button.update(update)
        with pytest.raises(ComputerUseError, match="review"):
            cu.run_computer_tool("computer.click", args)
        assert not api.events


def test_a_mac_drag_releases_at_its_origin_if_the_drop_changes(runtime):
    api, active = runtime
    source = {**element("AXButton", "Source"), "id": "a", "bounds": (0, 0, 400, 400)}
    drop = {**element("AXButton", "Drop"), "id": "b", "bounds": (600, 0, 1200, 400)}
    api.elements_at = lambda x, y: (20, [source if x < 400 else drop])
    args = {"x": 100, "y": 100, "x2": 500, "y2": 100}
    active.expect("computer.drag", args)
    mouse = api.mouse

    def change(*event):
        mouse(*event)
        if event[0] == mac.LEFT_DRAGGED:
            drop["id"] = "replaced"

    api.mouse = change
    with pytest.raises(ComputerUseError, match="review"):
        cu.run_computer_tool("computer.drag", args)
    assert api.events[-1][:3] == ("left up", 144, 90)
    assert not api.held and active.log.history[-1].status == "partial"


@pytest.mark.parametrize("chain, control", [
    ([element("AXButton", "Send")], ("Send", "button")),
    ([element("AXButton", description="Archive")], ("Archive", "button")),
    ([element("AXStaticText", value="Send"), element("AXGroup"), element("AXButton")], ("Send", "button")),
    ([element("AXStaticText", value="Delete all"), element("AXGroup"), element("AXWindow", "Mail")], ("Delete all", "text")),
    ([element("AXButton", subrole="AXCloseButton")], ("Close", "button")),
    ([element("AXTextArea", "Body")], ("Body", "text field")),
    ([element("AXTextField", "Password", "AXSecureTextField")], ("Password", "password field")),
    ([element("AXRadioButton", "General", "AXTabButton")], ("General", "tab")),
    ([element("AXWindow", "Mail")], ("", "")),
    ([], ("", "")),
])
def test_the_control_under_a_point_is_named_with_the_shared_roles(desktop, chain, control):
    api, driver, _ = desktop
    api.under = (20, chain)
    found = driver.control_at(1, 1)
    assert (found["name"], found["role"]) == control


@pytest.mark.parametrize("chain, asks", [
    ([element("AXButton", "Bold")], False),
    ([element("AXTextArea")], False),
    ([element("AXButton", "Send")], True),
    ([element("AXButton", subrole="AXCloseButton")], True),
    ([element("AXTextField", "Password", "AXSecureTextField")], True),
    ([], True),
])
def test_live_auto_judges_a_click_by_the_real_mac_control(runtime, chain, asks):
    api, active = runtime
    api.under = (20, chain)
    arguments = {"x": 500, "y": 500, "target": "Bold", "intent": "routine"}
    view = classify_action("computer.click", arguments, active.expect("computer.click", arguments))
    assert view["consequential"] is asks


# Mac shortcuts ----------------------------------------------------------------------------------

@pytest.mark.parametrize("combo, asks", [
    ("cmd+c", False), ("cmd+s", True), ("cmd+z", False), ("cmd+tab", False), ("option+left", False), ("tab", False),
    ("cmd+d", True), ("cmd+q", True), ("cmd+w", True), ("cmd+backspace", True), ("cmd+down", True), ("cmd+o", True),
    ("cmd+e", True), ("ctrl+o", True), ("enter", True), ("space", True),
])
def test_mac_shortcuts_have_their_own_routine_list(combo, asks):
    assert classify_action("computer.key", {"keys": combo}, keys=mac.MAC_KEYS)["consequential"] is asks


def test_a_curly_apostrophe_does_not_hide_dont_save():
    for name in ("Don't Save", "Don’t Save"):
        assert cu.RISKY_WORDS.search(name)


def test_an_approval_names_the_key_as_it_is_printed_on_a_mac():
    assert "cmd+option+escape" in classify_action("computer.key", {"keys": "cmd+alt+esc"}, keys=mac.MAC_KEYS)["preview"]
    assert "win+r" in classify_action("computer.key", {"keys": "win+r"})["preview"]


def test_a_live_run_judges_shortcuts_by_the_mac_rules(runtime):
    api, active = runtime
    session = SimpleNamespace(click_check=None, log=active.log)
    view = asyncio.run(loop._describe(session, "computer.key", {"keys": "cmd+d"}))
    assert view["consequential"] is True and "cmd+d" in view["preview"]
    active.log.described = None
    assert cu.run_computer_tool("computer.key", {"keys": "cmd+d"})["consequential"] is True


def test_a_command_shortcut_is_held_to_the_window_the_model_saw(runtime):
    api, active = runtime
    active.expect("computer.key", {"keys": "cmd+v"})
    api.rows.insert(0, row(60, 1, "Mail", "New Message"))
    api.front = 60
    with pytest.raises(ComputerUseError, match="no longer where this would go"):
        cu.run_computer_tool("computer.key", {"keys": "cmd+v"})
    assert api.events == []


def test_app_switching_works_while_davellm_is_in_front(runtime):
    api, active = runtime
    api.front = 10
    active.capture()
    active.expect("computer.key", {"keys": "cmd+tab"})
    assert cu.run_computer_tool("computer.key", {"keys": "cmd+tab"})["result"] == "pressed cmd+tab"


def test_the_model_is_told_it_is_on_a_mac(runtime):
    assert "cmd+c" in loop.system_prompt()
    cu.RUNTIME.driver = cu.MockDriver()
    assert loop.system_prompt() == loop.SYSTEM_PROMPT


# Choosing the driver ----------------------------------------------------------------------------

def test_a_mac_gets_the_mac_driver(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(mac, "MacApi", FakeMac)
    assert isinstance(cu.select_driver("auto"), mac.MacDriver)
    assert isinstance(cu.select_driver("mac"), mac.MacDriver)


@pytest.mark.parametrize("trusted, asked", [(False, True), (True, False)])
def test_macos_is_asked_only_for_what_is_missing(monkeypatch, trusted, asked):
    api = FakeMac()
    api.trusted, api.asked = trusted, False
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(mac, "MacApi", lambda: api)
    cu.select_driver("auto")
    assert api.asked is asked


def test_a_mac_driver_that_cannot_start_says_so(monkeypatch):
    def broken():
        raise OSError("private detail")

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(mac, "MacApi", broken)
    assert cu.select_driver("auto").capability()["reason"] == "Mac desktop control could not start"


def test_asking_for_the_mac_driver_elsewhere_is_refused_in_plain_words(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert cu.select_driver("mac").capability()["reason"] == "Mac desktop control is only available on a Mac"


# When nothing changes -----------------------------------------------------------------------------

MENU_BAR = [row(1, 90, "Control Center", "Clock", (1300, 0, 1440, 25), layer=25),
            row(2, 91, "Window Server", "Menubar", (0, 0, 1440, 25), layer=24)]


@pytest.mark.parametrize("x, y, front, by_itself", [
    (1400, 10, None, True),  # the menu bar's clock
    (400, 10, None, True),
    (700, 400, None, False),  # an ordinary window
    (700, 400, row(10, 3, "Electron", "Live · DaveLLM"), True),
    (1400, 10, row(1, 92, "Control Center", "", (1100, 0, 1440, 600), layer=25), False),  # a panel over the menu bar
    (400, 10, row(20, 93, "TextEdit", "", (300, 0, 500, 300), layer=101), False),  # an open menu
    (5000, 5000, None, False),
])
def test_only_the_menu_bar_and_davellm_redraw_by_themselves(desktop, x, y, front, by_itself):
    api, driver, _ = desktop
    api.rows = [item for item in (front, *MENU_BAR) if item] + api.rows
    assert driver.redraws_by_itself(x, y) is by_itself


def test_the_dock_window_that_covers_the_screen_hides_nothing(desktop):
    """It is mostly unseen, so DaveLLM's own window under it still redraws by itself."""
    api, driver, _ = desktop
    api.rows = [row(3, 94, "Dock", "Dock", layer=mac.DOCK_LAYER), row(10, 3, "Electron", "Live · DaveLLM")]
    assert driver.redraws_by_itself(700, 400) is True


def with_change(runtime, look, left, top, right, bottom):
    """The same look, with a rectangle of the screenshot painted over."""
    frame = look.frame
    picture = np.frombuffer(frame.rgb, dtype=np.uint8).reshape(frame.scaled_height, frame.scaled_width, 3).copy()
    picture[top:bottom, left:right] = 200
    return replace(look, frame=replace(frame, rgb=picture.tobytes()))


def test_a_ticking_menu_bar_clock_is_not_a_change(runtime):
    api, live = runtime
    api.rows = MENU_BAR + api.rows
    before = live.look()
    assert live.same_screen(before, with_change(live, before, 1180, 4, 1270, 18))
    assert not live.same_screen(before, with_change(live, before, 600, 400, 620, 420))


def test_a_redrawn_live_view_is_compared_without_asking_every_point(runtime):
    """Each answer from macOS takes milliseconds, and a redrawn Live view has tens of thousands of points."""
    api, live = runtime
    api.rows.reverse()
    before, asked = live.look(), {"windows": 0, "controls": 0}
    rows, under = api.window_rows, api.elements_at
    api.window_rows = lambda: asked.update(windows=asked["windows"] + 1) or rows()
    api.elements_at = lambda x, y: asked.update(controls=asked["controls"] + 1) or under(x, y)
    started = time.monotonic()
    assert live.same_screen(before, with_change(live, before, 100, 100, 1100, 700))
    assert asked["controls"] == 0
    assert asked["windows"] <= 2 + (time.monotonic() - started) / mac.WINDOWS_KEPT_SECONDS


def test_a_window_that_moved_is_looked_up_again(desktop):
    api, driver, _ = desktop
    assert driver.redraws_by_itself(700, 400) is False
    api.rows.reverse()
    time.sleep(mac.WINDOWS_KEPT_SECONDS + 0.05)
    assert driver.redraws_by_itself(700, 400) is True


def test_a_close_up_on_a_retina_display_uses_its_real_pixels(desktop):
    api, driver, _ = desktop
    asked, take = [], api.screenshot
    api.screenshot = lambda box, width, height: asked.append((box, width, height)) or take(box, width, height)
    frame = driver.capture(None, (100, 200, 320, 160))
    assert asked == [((100, 200, 320, 160), 1280, 640)]  # 640 real pixels across, each shown twice
    assert (frame.physical_width, frame.physical_height) == (320, 160)
    assert cu.map_point(500, 500, frame) == (260, 280)
    second = driver.capture(1, (10, 20, 1920, 1000))
    assert asked[1][0] == (-1910, -80, 1920, 1000)
    assert (second.scaled_width, second.scaled_height) == (1280, 667)


def test_an_expected_window_may_be_named_by_its_app(runtime):
    api, _live = runtime
    assert cu.run_computer_tool("computer.wait", {"seconds": 0.3, "expect_window": "textedit"})["expected"] == "met"
