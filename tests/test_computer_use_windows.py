"""The real Windows driver on a real Windows desktop: capture, typing, keys, clicks, focus, release.

CI runs this on windows-latest. Every input goes to a small window this test opens itself.
"""

import ctypes
import sys
import threading
import time
from ctypes import wintypes

import pytest

if sys.platform != "win32":
    pytest.skip("needs a Windows desktop", allow_module_level=True)

import davellm_computer_use as cu  # noqa: E402
from davellm_computer_use import RunLog, StoppedError, configure_runtime, run_computer_tool  # noqa: E402
from scripts import mouse_alert  # noqa: E402

TEXT = "Milk, eggs & 2 lemons? café 😀 [ok]"
user32 = ctypes.WinDLL("user32")
user32.GetAsyncKeyState.argtypes, user32.GetAsyncKeyState.restype = [ctypes.c_int], ctypes.c_short


def held(*keys):
    return [hex(key) for key in keys if user32.GetAsyncKeyState(key) & 0x8000]


class Target:
    """A Tk window with a text box and two buttons, on its own thread like any other app."""

    def __init__(self, title):
        self.title, self.clicks, self.ready, self.jobs = title, [], threading.Event(), []
        threading.Thread(target=self._run, daemon=True).start()
        assert self.ready.wait(20), "the test window did not open"

    def _run(self):
        import tkinter

        root = self.root = tkinter.Tk()
        root.title(self.title)
        root.geometry("420x260+60+60")
        self.text = tkinter.Text(root, height=5, width=40)
        self.text.pack(pady=6)
        self.buttons = {}
        for name in ("Notes", "Archive"):
            self.buttons[name] = tkinter.Button(root, text=name, width=16, height=2, command=lambda name=name: self.clicks.append(name))
            self.buttons[name].pack(pady=4)
        root.attributes("-topmost", True)

        def work():
            while self.jobs:
                job, box, done = self.jobs.pop(0)
                try:
                    box.append(job())
                finally:
                    done.set()
            root.after(10, work)

        root.after(300, self.ready.set)
        work()
        root.mainloop()

    def do(self, job):
        box, done = [], threading.Event()
        self.jobs.append((job, box, done))
        assert done.wait(10)
        return box[0] if box else None

    def read(self):
        return self.do(lambda: self.text.get("1.0", "end-1c"))

    def clear(self):
        self.do(lambda: (self.text.delete("1.0", "end"), self.text.focus_force()))

    def center(self, widget):
        return self.do(lambda: (widget.winfo_rootx() + widget.winfo_width() // 2, widget.winfo_rooty() + widget.winfo_height() // 2))


def until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.03)
    return False


def settled(target, quiet=0.4, timeout=8.0):
    """Wait until keys already handed to Windows have reached the text box."""
    last, changed_at = target.read(), time.monotonic()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.05)
        now = target.read()
        if now != last:
            last, changed_at = now, time.monotonic()
        elif time.monotonic() - changed_at >= quiet:
            return last
    raise AssertionError(f"typed text never settled: {last!r}")


@pytest.fixture(scope="module")
def target():
    with mouse_alert.taking("DaveLLM's desktop tests", 3, seconds=2):
        yield Target("DaveLLM typing target")


@pytest.fixture
def desktop(target):
    runtime = configure_runtime(True, "windows")
    runtime.begin(RunLog())
    runtime.capture()
    run_computer_tool("computer.focus", {"title": target.title})
    target.clear()
    target.clicks.clear()
    yield runtime
    assert held(0x10, 0x11, 0x12, 0x5B, 0x01, 0x02) == [], "a key or button was left down"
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


def test_capture_is_the_real_screen(desktop):
    frame = desktop.capture()
    assert frame.png.startswith(b"\x89PNG") and frame.physical_width >= 640
    assert len(set(frame.rgb[index:index + 3] for index in range(0, len(frame.rgb), 3 * 997))) > 1, "one flat colour"
    assert desktop.capability()["monitors"], "no monitors were listed"


def screen_pixels(points):
    """What Windows itself says is on the screen, read without the driver."""
    gdi32 = ctypes.WinDLL("gdi32")
    user32.GetDC.argtypes, user32.GetDC.restype = [ctypes.c_void_p], ctypes.c_void_p
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.GetPixel.argtypes, gdi32.GetPixel.restype = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int], wintypes.DWORD
    screen = user32.GetDC(None)
    try:
        colors = [gdi32.GetPixel(screen, x, y) for x, y in points]
    finally:
        user32.ReleaseDC(None, screen)
    return [(color & 255, color >> 8 & 255, color >> 16 & 255) for color in colors]


def test_a_close_up_shows_the_real_pixels_and_a_click_on_it_lands_there(desktop, target):
    x, y = target.center(target.buttons["Notes"])
    middle = grid(desktop, (x, y))
    run_computer_tool("computer.zoom", {**middle, "x2": middle["x"], "y2": middle["y"]})
    frame = desktop.zoomed()
    assert frame.region[2:] == (128, 128)
    step = frame.scaled_width // 128
    points = [(frame.left + across, frame.top + down) for down in range(2, 128, 6) for across in range(2, 128, 6)]
    shown = []
    for across, down in points:
        start = ((down - frame.top) * step * frame.scaled_width + (across - frame.left) * step) * 3
        shown.append(tuple(frame.rgb[start:start + 3]))
    assert len(set(shown)) > 1, "one flat colour proves nothing"
    assert shown == screen_pixels(points)
    run_computer_tool("computer.click", {
        "x": (x - frame.left + 0.5) * cu.GRID / 128, "y": (y - frame.top + 0.5) * cu.GRID / 128,
    })
    assert until(lambda: target.clicks == ["Notes"]), target.clicks


def test_a_wait_sees_the_window_that_is_really_in_front(desktop, target):
    assert run_computer_tool("computer.wait", {"seconds": 2, "expect_window": "typing target"})["expected"] == "met"
    assert run_computer_tool("computer.wait", {"seconds": 0.3, "expect_gone": "typing target"})["expected"] == "timed_out"


def test_typing_delivers_every_character(desktop, target):
    run_computer_tool("computer.type", {"text": TEXT})
    # Tk 8.6 may show the emoji as two halves, so compare the UTF-16 units that Windows delivered.
    wanted = TEXT.encode("utf-16-le")
    assert until(lambda: target.read().encode("utf-16-le", "surrogatepass") == wanted), repr(target.read())


def test_punctuation_keys_and_hotkeys_press_what_they_say(desktop, target):
    for key in (".", "-", "[", "'", "?"):
        run_computer_tool("computer.key", {"keys": key})
    assert until(lambda: target.read() == ".-['?"), repr(target.read())
    run_computer_tool("computer.key", {"keys": "shift+home"})
    run_computer_tool("computer.key", {"keys": "backspace"})
    assert until(lambda: target.read() == ""), repr(target.read())


@pytest.mark.parametrize("name", ["Notes", "Archive"])
def test_a_click_lands_on_the_button_it_aims_at(desktop, target, name):
    point = grid(desktop, target.center(target.buttons[name]))
    desktop.expect("computer.click", point)
    assert desktop.log.expected.title == target.title
    run_computer_tool("computer.click", point)
    assert until(lambda: target.clicks == [name]), target.clicks


def test_focus_brings_the_window_forward_and_an_unknown_one_is_an_error(desktop, target):
    assert desktop.driver.active_window()["title"] == target.title
    with pytest.raises(cu.ComputerUseError, match="not found"):
        run_computer_tool("computer.focus", {"title": "no such window 7f3a"})


def test_a_minimized_window_is_restored(desktop, target):
    hwnd = int(desktop.driver.active_window()["id"])
    target.do(target.root.iconify)
    assert until(lambda: user32.IsIconic(hwnd))  # with no other window open, Windows still calls it the active one
    run_computer_tool("computer.focus", {"title": target.title})
    assert not user32.IsIconic(hwnd)
    assert desktop.driver.active_window()["title"] == target.title


def test_stop_cuts_typing_short_and_says_how_much_was_typed(desktop, target):
    text = "abcdefghij" * 150
    stop_once_sent(desktop, 3)
    with pytest.raises(StoppedError):
        for _ in range(200):
            run_computer_tool("computer.type", {"text": text})
    first = settled(target)
    time.sleep(0.3)
    assert target.read() == first, "typing went on after Stop"
    entry = desktop.log.history[-1]
    assert entry.status in {"partial", "stopped"} and "stopped" in entry.result


def test_stop_during_a_drag_lets_go_of_the_button(desktop, target):
    start, end = target.center(target.text), target.center(target.buttons["Notes"])
    here, there = grid(desktop, start), grid(desktop, end)
    stop_once_sent(desktop, 3)
    with pytest.raises(StoppedError):
        for _ in range(100):
            run_computer_tool("computer.drag", {**here, "x2": there["x"], "y2": there["y"]})
    assert held(0x01) == []


def test_the_name_of_a_native_button_is_read(desktop):
    """Tk draws its own buttons, so this uses the plain Win32 kind that most dialogs have."""
    created = {}

    def window():
        create = user32.CreateWindowExW
        create.restype = ctypes.c_void_p
        create.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4,
                           *[ctypes.c_void_p] * 4]
        created["hwnd"] = create(0x8, "BUTTON", "Send now", 0x90000000, 620, 80, 160, 50, None, None, None, None)
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(message))

    threading.Thread(target=window, daemon=True).start()
    assert until(lambda: created.get("hwnd"))
    assert until(lambda: desktop.driver.control_at(700, 105)["name"] == "Send now"), desktop.driver.control_at(700, 105)
    assert desktop.driver.control_at(700, 105)["role"] == "button"


def test_typed_text_changes_the_screen_and_only_the_taskbar_redraws_by_itself(desktop, target):
    before = desktop.look()
    assert desktop.same_screen(before, before)
    run_computer_tool("computer.type", {"text": "milk"})
    settled(target)
    assert until(lambda: not desktop.same_screen(before, desktop.look()))
    assert desktop.driver.redraws_by_itself(*target.center(target.text)) is False
    user32.FindWindowW.restype = ctypes.c_void_p
    taskbar, box = user32.FindWindowW("Shell_TrayWnd", None), wintypes.RECT()
    if taskbar and user32.IsWindowVisible(ctypes.c_void_p(taskbar)):
        user32.GetWindowRect(ctypes.c_void_p(taskbar), ctypes.byref(box))
        assert desktop.driver.redraws_by_itself((box.left + box.right) // 2, (box.top + box.bottom) // 2) is True
