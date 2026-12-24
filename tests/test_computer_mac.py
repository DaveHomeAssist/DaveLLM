"""The macOS driver's rules, with recorded events in place of CoreGraphics, so these run on any host.

tests/test_computer_use_mac.py runs the same driver against a real Mac desktop.
"""

import sys

import pytest

import davellm_computer_mac as mac
from davellm_computer_loop import SYSTEM_PROMPT, ComputerSession, transcript
from davellm_computer_mac import MODIFIER_KEYS, NAMED_KEYS, US_KEYS, MacDriver, key_codes
from davellm_computer_use import (
    OWN_WINDOW, ActionGate, ComputerUseError, MockDriver, RunLog, StoppedError, classify_action, configure_runtime,
    normalize_combo, run_computer_tool, select_driver,
)
import davellm_computer_use as cu

DOWN, UP = {mac.LEFT_DOWN: "left", mac.RIGHT_DOWN: "right"}, {mac.LEFT_UP: "left", mac.RIGHT_UP: "right"}


class FakeMac:
    """CoreGraphics, CoreFoundation and Accessibility in one, recording what is posted."""

    def __init__(self, gate, stop_after=None, refuse=False):
        self.gate, self.stop_after, self.refuse = gate, stop_after, refuse
        self.made, self.posted, self.released = {}, [], []

    def _make(self, *event):
        if self.refuse:
            return None
        self.made[len(self.made) + 1] = list(event)
        return len(self.made)

    def CGEventCreateMouseEvent(self, _source, kind, point, _button):
        return self._make("mouse", kind, point.x, point.y)

    def CGEventCreateKeyboardEvent(self, _source, code, down):
        return self._make("key", code, down, 0, "")

    def CGEventCreateScrollWheelEvent2(self, _source, _unit, _wheels, dy, dx, _dz):
        return self._make("scroll", dy, dx)

    def CGEventGetFlags(self, _event):
        return 0x100000 | 0x20000000  # a held Cmd, and a flag that says nothing about modifiers

    def CGEventSetFlags(self, event, flags):
        if self.made[event][0] == "key":
            self.made[event][3] = flags & mac.ALL_MODIFIER_FLAGS

    def CGEventKeyboardSetUnicodeString(self, event, count, units):
        self.made[event][4] = bytes(units).decode("utf-16-le", "surrogatepass")
        assert count == len(units)

    def CGEventSetIntegerValueField(self, event, _field, value):
        self.made[event].append(value)

    def CGEventPost(self, _tap, event):
        self.posted.append(tuple(self.made[event]))
        if len(self.posted) == self.stop_after:
            self.gate.stop()

    def CFRelease(self, event):
        self.released.append(event)

    def AXIsProcessTrusted(self):
        return True


@pytest.fixture
def make(monkeypatch):
    monkeypatch.setattr(mac, "active_layout", lambda: "com.apple.keylayout.US")
    monkeypatch.setattr(MacDriver, "_locked", lambda self: False)

    def build(**kwargs):
        driver, gate = MacDriver.__new__(MacDriver), ActionGate()
        driver.cg = driver.cf = driver.ax = FakeMac(gate, **kwargs)
        driver._source, driver._rows_seen = None, (0.0, [])
        return driver, gate, driver.cg
    return build


def held(posted):
    down = []
    for event in posted:
        if event[0] == "key":
            down.append(event[1]) if event[2] else down.remove(event[1])
        elif event[0] == "mouse" and event[1] in DOWN:
            down.append(DOWN[event[1]])
        elif event[0] == "mouse" and event[1] in UP:
            down.remove(UP[event[1]])
    return down


# Input -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("stop_after", range(1, 16))
@pytest.mark.parametrize("action", ["hotkey", "click", "double", "drag"])
def test_stop_never_leaves_a_key_or_button_down(make, action, stop_after):
    driver, gate, fake = make(stop_after=stop_after)
    token = gate.token()
    try:
        if action == "hotkey":
            driver.key(("win", "shift", "z"), gate, token)
        elif action == "drag":
            driver.drag(5, 5, 90, 90, gate, token)
        else:
            driver.click(5, 5, "left", 2 if action == "double" else 1, gate, token)
    except StoppedError:
        pass
    assert fake.posted and held(fake.posted) == []
    assert sorted(fake.released) == sorted(fake.made), "an event was leaked or released twice"


def test_a_stopped_drag_goes_back_to_where_it_started(make):
    driver, gate, fake = make(stop_after=5)
    with pytest.raises(StoppedError):
        driver.drag(5, 6, 90, 90, gate, gate.token())
    assert fake.posted[-1][:4] == ("mouse", mac.LEFT_UP, 5, 6)


def test_nothing_is_sent_after_stop(make):
    driver, gate, fake = make()
    token = gate.token()
    gate.stop()
    for call in (lambda: driver.click(1, 1, "left", 1, gate, token), lambda: driver.key(("a",), gate, token),
                 lambda: driver.type_text("hi", gate, token), lambda: driver.drag(1, 1, 2, 2, gate, token),
                 lambda: driver.scroll(1, 1, 0, 1, gate, token)):
        with pytest.raises(StoppedError):
            call()
    assert fake.posted == []


def test_an_event_macos_would_not_make_is_an_error_and_sends_nothing(make):
    driver, gate, fake = make(refuse=True)
    with pytest.raises(ComputerUseError, match="did not accept"):
        driver.key(("win", "c"), gate, gate.token())
    assert fake.posted == [] and driver.delivered == 0


def test_a_hotkey_presses_the_modifiers_around_the_key(make):
    driver, gate, fake = make()
    driver.key(("win", "shift", "z"), gate, gate.token())
    cmd, shift = 0x100000, 0x20000
    assert [event[1:4] for event in fake.posted] == [
        (MODIFIER_KEYS["win"], True, cmd), (MODIFIER_KEYS["shift"], True, cmd | shift), (US_KEYS["z"], True, cmd | shift),
        (US_KEYS["z"], False, cmd | shift), (MODIFIER_KEYS["shift"], False, cmd), (MODIFIER_KEYS["win"], False, 0),
    ]


def test_typing_sends_characters_and_real_line_keys_and_counts_them(make):
    driver, gate, fake = make()
    driver.type_text("é😀\n\tb", gate, gate.token())
    downs = [(event[1], event[4]) for event in fake.posted if event[2]]
    assert downs == [(0, "é"), (0, "😀"), (NAMED_KEYS["enter"], ""), (NAMED_KEYS["tab"], ""), (0, "b")]
    assert driver.delivered == 5
    assert {event[3] for event in fake.posted} == {0}, "a modifier the person holds must not reach typed text"


def test_a_click_stopped_while_it_was_aiming_counts_as_nothing_sent(make):
    driver, gate, fake = make(stop_after=1)
    with pytest.raises(StoppedError):
        driver.click(5, 5, "left", 1, gate, gate.token())
    assert driver.delivered == 0 and [event[1] for event in fake.posted] == [mac.MOVED]


def test_a_double_click_is_numbered_as_one_gesture(make):
    driver, gate, fake = make()
    driver.click(5, 5, "left", 2, gate, gate.token())
    assert [event[-1] for event in fake.posted[1:]] == [1, 1, 2, 2]


def test_a_locked_mac_gets_no_input(make, monkeypatch):
    driver, gate, fake = make()
    monkeypatch.setattr(MacDriver, "_locked", lambda self: True)
    with pytest.raises(ComputerUseError, match="locked"):
        driver.key(("a",), gate, gate.token())
    assert fake.posted == []


# Keys ------------------------------------------------------------------------------------------

def test_key_codes_split_modifiers_from_the_key():
    assert key_codes(normalize_combo("cmd+shift+f")) == (["win", "shift"], US_KEYS["f"])
    assert key_codes(normalize_combo("Enter")) == ([], NAMED_KEYS["enter"])
    assert key_codes(normalize_combo("cmd")) == ([], MODIFIER_KEYS["win"])
    assert key_codes(normalize_combo("cmd++")) == (["win", "shift"], US_KEYS["="])
    assert key_codes(("shift", "?")) == (["shift"], US_KEYS["/"])
    for combo in ("a+b", "\u00a7", ""):
        with pytest.raises(ComputerUseError):
            key_codes(normalize_combo(combo))


def test_letter_hotkeys_need_a_us_layout_because_codes_are_positions():
    assert key_codes(("win", "a"), "com.apple.keylayout.US")[1] == US_KEYS["a"]
    with pytest.raises(ComputerUseError, match="US keyboard"):
        key_codes(("win", "a"), "com.apple.keylayout.French")
    assert key_codes(("tab",), "com.apple.keylayout.French")[1] == NAMED_KEYS["tab"]


# What asks first -------------------------------------------------------------------------------

def asks(keys, desktop=None):
    return classify_action("computer.key", {"keys": keys}, desktop=desktop)["consequential"]


@pytest.mark.parametrize("keys", ["cmd+c", "cmd+v", "cmd+a", "cmd+z", "cmd+shift+z", "cmd+space", "cmd+tab", "cmd+f", "cmd+[",
                                  "option+left", "tab", "shift+tab", "pagedown"])
def test_everyday_mac_keys_run_by_themselves(make, keys):
    assert asks(keys, make()[0]) is False


@pytest.mark.parametrize("keys", ["cmd+s", "cmd+q", "cmd+w", "cmd+d", "cmd+e", "cmd+o", "cmd+down", "cmd+backspace",
                                  "cmd+shift+backspace", "cmd+enter", "cmd+r", "enter", "space", "delete", "ctrl+c", "ctrl+s",
                                  "alt+tab", "win", "f5"])
def test_mac_keys_that_save_close_open_or_delete_ask_first(make, keys):
    assert asks(keys, make()[0]) is True


def test_every_routine_mac_key_can_be_pressed():
    for combo in mac.ROUTINE_COMBOS | mac.SYSTEM_COMBOS:
        assert normalize_combo("+".join(combo)) == combo
        key_codes(combo, "com.apple.keylayout.US")


def test_windows_keeps_its_own_list():
    assert asks("ctrl+s") is False and asks("win+d") is False and asks("win+c") is True
    assert asks("ctrl+s", MockDriver()) is False


def test_the_approval_names_the_key_as_a_mac_does(make):
    view = classify_action("computer.key", {"keys": "cmd+s"}, desktop=make()[0])
    assert view["summary"] == "Press cmd+s" and "win" not in view["preview"]


def test_a_curly_apostrophe_does_not_hide_dont_save():
    view = classify_action("computer.click", {"target": "Don’t Save", "intent": "routine"})
    assert "the control is “Don’t Save”" in view["reasons"]


class MacMock(MockDriver):
    """The mock desktop with the Mac's rules."""

    routine_combos, key_labels, model_note = MacDriver.routine_combos, MacDriver.key_labels, MacDriver.model_note
    answered_by_system = MacDriver.answered_by_system


@pytest.fixture
def mac_mock(monkeypatch):
    runtime = configure_runtime(True, "mock")
    runtime.driver = MacMock()
    runtime.begin(RunLog())
    runtime.driver.focused = "Notes"
    runtime.capture()
    yield runtime
    configure_runtime(False)


def test_an_approved_save_goes_back_to_the_app_and_never_to_davellm(mac_mock):
    mac_mock.expect("computer.key", {"keys": "cmd+s"})
    assert mac_mock.log.expected.title == "Notes"
    mac_mock.driver.focused = "Live · DaveLLM"  # the approval click
    result = run_computer_tool("computer.key", {"keys": "cmd+s"})
    assert result["window"] == "Notes" and result["result"] == "pressed cmd+s"


def test_spotlight_and_the_app_switcher_belong_to_no_window(mac_mock):
    for keys in ("cmd+space", "cmd+tab"):
        mac_mock.expect("computer.key", {"keys": keys})
        assert mac_mock.log.expected is None


def test_a_model_is_told_that_it_drives_a_mac(mac_mock):
    session = ComputerSession(run_id="r", user_id="u", mode="live", prompt="Open Notes", node_id="n", model="m",
                              started_at=0.0, log=RunLog())
    assert "This PC is a Mac" in transcript(session)[0]["content"]
    mac_mock.driver = MockDriver()
    assert transcript(session)[0]["content"] == SYSTEM_PROMPT


# Controls and windows --------------------------------------------------------------------------

@pytest.fixture
def tree(make, monkeypatch):
    """Elements as dictionaries, so a test can draw the accessibility tree it needs."""
    driver, _gate, fake = make()
    fake.CFRetain = lambda element: element
    fake.CFRelease = lambda element: None
    monkeypatch.setattr(driver, "_attribute", lambda element, name: element.get(name), raising=False)
    monkeypatch.setattr(driver, "_attribute_text", lambda element, name: element.get(name, ""), raising=False)
    return driver


@pytest.mark.parametrize("element, control", [
    ({"AXRole": "AXButton", "AXTitle": "Send"}, ("Send", "button")),
    ({"AXRole": "AXButton", "AXDescription": "Delete"}, ("Delete", "button")),
    ({"AXRole": "AXButton", "AXSubrole": "AXCloseButton"}, ("Close", "button")),
    ({"AXRole": "AXStaticText", "AXValue": "Buy now", "AXParent": {"AXRole": "AXButton"}}, ("Buy now", "button")),
    ({"AXRole": "AXStaticText", "AXValue": "Go", "AXParent": {"AXRole": "AXButton", "AXTitle": "Delete all"}}, ("Delete all", "button")),
    ({"AXRole": "AXImage", "AXParent": {"AXRole": "AXGroup", "AXParent": {"AXRole": "AXLink", "AXTitle": "Home"}}}, ("Home", "link")),
    ({"AXRole": "AXStaticText", "AXValue": "Hello", "AXParent": {"AXRole": "AXWindow", "AXTitle": "Letter"}}, ("Hello", "text")),
    ({"AXRole": "AXTextField", "AXSubrole": "AXSecureTextField"}, ("", "password field")),
    ({"AXRole": "AXRadioButton", "AXSubrole": "AXTabButton", "AXTitle": "General"}, ("General", "tab")),
    ({"AXRole": "AXWindow", "AXTitle": "Letter"}, ("", "")),
    ({"AXRole": "AXWebArea", "AXTitle": "Page"}, ("", "")),
])
def test_a_control_is_named_by_what_takes_the_click(tree, element, control):
    assert tuple(tree._describe(element)[key] for key in ("name", "role")) == control


def test_a_control_macos_cannot_name_asks_and_a_text_field_does_not(tree):
    click = {"x": 1, "y": 1, "target": "Notes", "intent": "routine"}

    def judged(element):
        return classify_action("computer.click", click, tree._describe(element), desktop=tree)["consequential"]
    assert judged({"AXRole": "AXWindow"}) is True
    assert judged({"AXRole": "AXTextField", "AXSubrole": "AXSecureTextField"}) is True
    assert judged({"AXRole": "AXTextArea"}) is False
    assert judged({"AXRole": "AXButton", "AXTitle": "Notes"}) is False


def row(number, title, layer=0, box=(0, 0, 800, 600), pid=7):
    return {"pid": pid, "number": number, "id": f"{pid}:{number}", "name": title, "title": title, "layer": layer, "box": box}


def test_only_the_menu_bar_and_davellm_redraw_by_themselves(make, monkeypatch):
    driver = make()[0]
    rows = [row(1, "Dock", mac.DOCK_LAYER, (0, 0, 1000, 800)), row(2, "Menubar", 24, (0, 0, 1000, 30)),
            row(3, "Notes", box=(0, 30, 400, 600)), row(4, "Live · DaveLLM - DaveLLM", box=(200, 30, 1000, 600))]
    monkeypatch.setattr(driver, "_all_rows", lambda: rows, raising=False)
    assert driver.redraws_by_itself(900, 10) is True
    assert driver.redraws_by_itself(300, 100) is False, "Notes lies over DaveLLM there"
    assert driver.redraws_by_itself(600, 100) is True
    assert driver.redraws_by_itself(600, 700) is False


def test_a_menu_belongs_to_its_app_so_davellms_own_menu_counts_as_davellm(tree, monkeypatch):
    rows = [row(4, "Live · DaveLLM - DaveLLM", pid=9), row(3, "Letter - TextEdit", pid=7)]
    monkeypatch.setattr(tree, "_window_rows", lambda: rows, raising=False)
    monkeypatch.setattr(tree, "_front_pid", lambda: 9, raising=False)
    monkeypatch.setattr(tree, "_element_at", lambda x, y: {"AXRole": "AXMenuBarItem"}, raising=False)
    tree._window_of = lambda window, number: 1

    def owner(_element, pointer):
        pointer._obj.value = 9
        return 0
    tree.ax.AXUIElementGetPid = owner
    found = tree.window_at(10, 10)
    assert found["id"] == "9:0" and OWN_WINDOW.match(found["title"]) and found["active"] is True


# Hosts -----------------------------------------------------------------------------------------

@pytest.mark.skipif(sys.platform == "darwin", reason="needs a host that is not a Mac")
def test_other_hosts_say_so_instead_of_failing():
    assert select_driver("mac").capability()["reason"] == "macOS desktop control is only available on a Mac"


def test_a_mac_that_cannot_start_the_driver_still_starts_the_router(monkeypatch):
    monkeypatch.setattr(cu.sys, "platform", "darwin")
    monkeypatch.setattr(MacDriver, "_declare", lambda self: (_ for _ in ()).throw(OSError("no framework")))
    capability = select_driver("auto").capability()
    assert capability["available"] is False and capability["reason"] == "macOS desktop control could not start"


def test_missing_permissions_are_named(make, monkeypatch):
    driver = make()[0]
    monkeypatch.setattr(driver, "monitors", lambda: [], raising=False)
    monkeypatch.setattr(driver, "permissions", lambda: {"screen_recording": True, "accessibility": False}, raising=False)
    capability = driver.capability()
    assert capability["available"] is False and "given DaveLLM Accessibility." in capability["reason"]
