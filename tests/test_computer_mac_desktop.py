"""The real macOS driver on a real Mac desktop: capture, typing, keys, clicks, focus, names, release.

CI runs this on macos-latest. Every input goes to a small window this test opens itself. On a Mac without
Screen Recording and Accessibility it skips, unless DAVE_REQUIRE_DESKTOP is set, as in CI.
"""

import json
import os
import subprocess
import sys
import threading
import time

import pytest

if sys.platform != "darwin":
    pytest.skip("needs a Mac desktop", allow_module_level=True)

import davellm_computer_use as cu  # noqa: E402
from davellm_computer_use import RunLog, StoppedError, configure_runtime, run_computer_tool  # noqa: E402
from scripts import mouse_alert  # noqa: E402

TEXT = "Milk, eggs & 2 lemons? café [ok]"
TITLE = f"DaveLLM typing target {os.getpid()}"
# Tk must own the main thread on a Mac, so the window is a program of its own that writes down what it sees.
CHILD = r'''
import json, os, sys, tkinter
root = tkinter.Tk(); root.title(sys.argv[1]); root.geometry("420x280+160+160")
text = tkinter.Text(root, height=5, width=40); text.pack(pady=6)
pads, events = {}, []
for name, color in (("Notes", "#ffcc00"), ("Archive", "#20c060")):
    pad = pads[name] = tkinter.Canvas(root, width=200, height=60, bg=color, highlightthickness=0); pad.pack(pady=4)
    pad.bind("<ButtonPress-1>", lambda e, name=name: events.append(["press", name]))
    pad.bind("<ButtonRelease-1>", lambda e, name=name: events.append(["release", name]))
    pad.bind("<Double-Button-1>", lambda e, name=name: events.append(["double", name]))
    pad.bind("<MouseWheel>", lambda e, name=name: events.append(["wheel", e.delta]))
def middle(w): return [w.winfo_rootx() + w.winfo_width() // 2, w.winfo_rooty() + w.winfo_height() // 2]
def tell():
    if os.path.exists(sys.argv[2] + ".clear"):
        text.delete("1.0", "end"); events.clear(); text.focus_force(); os.remove(sys.argv[2] + ".clear")
    with open(sys.argv[2] + ".new", "w") as out:
        json.dump({"text": text.get("1.0", "end-1c"), "events": events,
                   "spots": {"text": middle(text), **{name: middle(pad) for name, pad in pads.items()}}}, out)
    os.replace(sys.argv[2] + ".new", sys.argv[2]); root.after(30, tell)
root.after(800, tell); root.after(180000, root.destroy); root.lift(); root.mainloop()
'''


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.05)
    return False


class Target:
    def __init__(self, path):
        self.path = path
        self.process = subprocess.Popen([sys.executable, "-c", CHILD, TITLE, str(path)])
        assert until(path.exists, 30), "the test window did not open"

    def read(self):
        return json.loads(self.path.read_text())

    def clear(self):
        flag = self.path.with_name(self.path.name + ".clear")
        flag.touch()
        assert until(lambda: not flag.exists())
        time.sleep(0.1)

    def kinds(self, name):
        return [kind for kind, where in self.read()["events"] if where == name]


@pytest.fixture(scope="module")
def target(tmp_path_factory):
    capability = cu.select_driver("mac").capability()
    print(json.dumps(capability, default=str))
    if not capability["available"]:
        (pytest.fail if os.environ.get("DAVE_REQUIRE_DESKTOP") else pytest.skip)(capability["reason"])
    with mouse_alert.taking("DaveLLM's desktop tests", 3, seconds=2):
        window = Target(tmp_path_factory.mktemp("target") / "seen.json")
        yield window
        window.process.terminate()


def held(driver):
    """Mouse buttons and modifiers the system still counts as down."""
    import ctypes
    cg = driver.api.cg
    cg.CGEventSourceButtonState.restype = ctypes.c_bool
    cg.CGEventSourceButtonState.argtypes = [ctypes.c_int32, ctypes.c_uint32]
    cg.CGEventSourceKeyState.restype = ctypes.c_bool
    cg.CGEventSourceKeyState.argtypes = [ctypes.c_int32, ctypes.c_uint16]
    from davellm_computer_mac import MODIFIER_KEYS
    return [f"button {number}" for number in (0, 1) if cg.CGEventSourceButtonState(1, number)] + [
        name for name, code in MODIFIER_KEYS.items() if cg.CGEventSourceKeyState(1, code)]


@pytest.fixture
def desktop(target):
    runtime = configure_runtime(True, "mac")
    runtime.begin(RunLog())
    runtime.capture()
    run_computer_tool("computer.focus", {"title": TITLE})
    target.clear()
    yield runtime
    time.sleep(0.1)
    assert held(runtime.driver) == [], "a key or button was left down"
    configure_runtime(False)


def stop_once_sent(runtime, batches):
    """Stop from another thread once the running action has sent that much, so Stop meets real input on a machine of any speed."""
    def watch():
        deadline = time.monotonic() + 20
        while runtime.driver.delivered < batches and time.monotonic() < deadline:
            time.sleep(0.001)
        runtime.stop()
    threading.Thread(target=watch, daemon=True).start()


def grid(runtime, point):
    frame = runtime.log.frame
    return {
        "x": (point[0] - frame.monitor.origin_x + 0.5) * cu.GRID / frame.physical_width,
        "y": (point[1] - frame.monitor.origin_y + 0.5) * cu.GRID / frame.physical_height,
    }


def test_the_picture_and_the_pointer_use_the_same_coordinates(desktop, target):
    frame = desktop.capture()
    if os.environ.get("CHECK_PICTURE"):
        with open(os.environ["CHECK_PICTURE"], "wb") as out:
            out.write(frame.png)
    x, y = cu.frame_point(*target.read()["spots"]["Notes"], frame)
    at = (y * frame.scaled_width + x) * 3
    red, green, blue = frame.rgb[at:at + 3]
    assert red > 180 and green > 140 and blue < 120, (red, green, blue)


def test_moving_the_pointer_onto_something_does_not_change_its_picture(desktop, target):
    """The run loop reads a changed picture as "the action did something", so the pointer may not be in it (DLQ-135)."""
    spots, frame = target.read()["spots"], desktop.log.frame
    x, y = spots["Notes"][0] - frame.monitor.origin_x, spots["Notes"][1] - frame.monitor.origin_y
    pad = (x - 40, y - 20, 80, 40)
    places = {name: grid(desktop, spots[name]) for name in ("Archive", "Notes")}
    pictures = []
    for name in ("Archive", "Notes"):
        run_computer_tool("computer.move", places[name])
        time.sleep(0.3)
        pictures.append(desktop.driver.capture(frame.monitor.id, pad).rgb)
    assert pictures[0] == pictures[1]


def test_typing_delivers_every_character(desktop, target):
    run_computer_tool("computer.type", {"text": TEXT + "\nend"})
    assert until(lambda: target.read()["text"] == TEXT + "\nend"), repr(target.read()["text"])


def test_punctuation_keys_and_hotkeys_press_what_they_say(desktop, target):
    for key in (".", "-", "[", "'", "?"):
        run_computer_tool("computer.key", {"keys": key})
    assert until(lambda: target.read()["text"] == ".-['?"), repr(target.read()["text"])
    run_computer_tool("computer.key", {"keys": "cmd+a"})
    run_computer_tool("computer.key", {"keys": "backspace"})
    assert until(lambda: target.read()["text"] == ""), repr(target.read()["text"])


@pytest.mark.parametrize("name", ["Notes", "Archive"])
def test_a_click_lands_on_what_it_aims_at(desktop, target, name):
    point = grid(desktop, target.read()["spots"][name])
    desktop.expect("computer.click", point)
    assert desktop.log.expected.title.startswith(TITLE)
    run_computer_tool("computer.click", point)
    assert until(lambda: target.kinds(name) == ["press", "release"]), target.read()["events"]


def test_two_clicks_are_one_double_click(desktop, target):
    time.sleep(0.8)
    run_computer_tool("computer.click", {**grid(desktop, target.read()["spots"]["Notes"]), "count": 2})
    assert until(lambda: "double" in target.kinds("Notes")), target.read()["events"]


def test_a_negative_scroll_goes_down(desktop, target):
    run_computer_tool("computer.scroll", {**grid(desktop, target.read()["spots"]["Notes"]), "dy": -2})
    assert until(lambda: any(kind == "wheel" for kind, _ in target.read()["events"]))
    assert all(delta < 0 for kind, delta in target.read()["events"] if kind == "wheel")


def test_focus_brings_the_window_forward_and_an_unknown_one_is_an_error(desktop):
    subprocess.run(["open", "-a", "Finder"], check=True)
    assert until(lambda: not desktop.driver.active_window()["title"].startswith(TITLE))
    run_computer_tool("computer.focus", {"title": TITLE})
    assert desktop.driver.active_window()["title"].startswith(TITLE)
    with pytest.raises(cu.ComputerUseError, match="not found"):
        run_computer_tool("computer.focus", {"title": "no such window 7f3a"})


def test_stop_cuts_typing_short(desktop, target):
    stop_once_sent(desktop, 3)
    with pytest.raises(StoppedError):
        run_computer_tool("computer.type", {"text": "abcdefghij" * 150})
    time.sleep(1)
    first = target.read()["text"]
    time.sleep(0.4)
    assert target.read()["text"] == first and len(first) < 1500, "typing went on after Stop"
    assert desktop.log.history[-1].status == "partial"


def test_stop_during_a_drag_lets_go_of_the_button(desktop, target):
    spots = target.read()["spots"]
    here, there = grid(desktop, spots["Notes"]), grid(desktop, spots["Archive"])
    stop_once_sent(desktop, 3)  # the pointer moved, the button went down and the drag began
    with pytest.raises(StoppedError):
        for _ in range(20):
            run_computer_tool("computer.drag", {**here, "x2": there["x"], "y2": there["y"]})
    assert desktop.log.history[-1].status == "partial"
    time.sleep(0.2)
    assert held(desktop.driver) == []


def test_the_name_of_a_native_button_is_read(desktop):
    """Tk draws its own controls, so this uses a dialog of the system."""
    title = f"DaveLLM dialog {os.getpid()}"
    dialog = subprocess.Popen(["osascript", "-e", f'display dialog "Test" with title "{title}" buttons {{"Send now"}} giving up after 30'])
    try:
        found = []

        def look():
            row = next((row for row in desktop.driver.api.window_rows() if title in row["name"] or row["pid"] == dialog.pid), None)
            if row is None:
                return False
            left, top, right, bottom = map(int, row["box"])
            found.clear()
            for y in range(bottom - 60, bottom - 8, 8):
                for x in range(left + 20, right, 30):
                    control = desktop.driver.control_at(x, y)
                    found.append((control["name"], control["role"]))
                    if found[-1] != ("Send now", "button"):
                        continue
                    # A second lookup must identify the same native button.
                    identity = control.get("id")
                    if identity and desktop.driver.control_at(x, y).get("id") == identity:
                        return True
            return False
        assert until(look, 15), found
    finally:
        dialog.terminate()


def test_typed_text_changes_the_screen_and_only_the_menu_bar_redraws_by_itself(desktop, target):
    before = desktop.look()
    assert desktop.same_screen(before, before)
    run_computer_tool("computer.type", {"text": "milk"})
    assert until(lambda: not desktop.same_screen(before, desktop.look()))
    assert desktop.driver.redraws_by_itself(*target.read()["spots"]["text"]) is False
    monitor = desktop.log.frame.monitor
    assert desktop.driver.redraws_by_itself(monitor.origin_x + monitor.width // 2, monitor.origin_y + 5) is True
