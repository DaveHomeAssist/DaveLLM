"""The warning before a test takes the mouse: no warning on the screen, no test.

The rules are held on any system with a pretend window program. The real windows are opened only on GitHub's own
Mac and Windows machines, so running this file never puts anything on a person's screen.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from scripts import mouse_alert

ROOT = Path(__file__).resolve().parents[1]
ON_GITHUB = os.environ.get("GITHUB_ACTIONS") == "true"


# The rules, with a pretend window ----------------------------------------------------------------

PRETEND = """
import json, sys, time
log, how, mode = sys.argv[1], sys.argv[2], sys.argv[3]
def say(what):
    with open(log, "a") as out: out.write(json.dumps(what) + "\\n")
say([mode, *sys.argv[4:]])
if how == mode + " crashes": sys.exit(1)
if how == mode + " is silent": sys.exit(0)
if how == mode + " shows nowhere": print("shown 0", flush=True); sys.exit(0)
print("shown 1", flush=True)
if mode == "before":
    if how == "cancel": sys.exit(10)
    if how != "too quick": time.sleep(float(sys.argv[4]))
    say(["before closed"])
else:
    sys.stdin.read()
    say(["yours again"])
"""


@pytest.fixture
def pretend(monkeypatch, tmp_path):
    """Puts a pretend window in place and returns what it was told and what it did, in order."""
    log, script = tmp_path / "log", tmp_path / "pretend.py"
    script.write_text(PRETEND)
    log.touch()
    monkeypatch.setenv("GITHUB_ACTIONS", "true")  # which allows a countdown shorter than the length of the test asks for
    monkeypatch.delenv(mouse_alert.OUTER, raising=False)

    def use(how=""):
        monkeypatch.setattr(mouse_alert, "window_program", lambda folder: [sys.executable, str(script), str(log), how])
        return lambda: [json.loads(line) for line in log.read_text().splitlines()]

    return use


def until(check, seconds=10.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.05)
    return False


def test_the_warning_is_closed_before_the_test_starts_and_the_end_is_told(pretend):
    did = pretend()
    with mouse_alert.taking("Practice window", 8, seconds=0.3):
        assert until(lambda: len(did()) == 3)
        assert [line[0] for line in did()] == ["before", "before closed", "running"]
    assert until(lambda: did()[-1] == ["yours again"])


def test_the_warning_names_the_test_and_how_long_it_takes(pretend):
    did = pretend()
    with mouse_alert.taking("Practice window", 8, seconds=0.3):
        pass
    told = " ".join(did()[0])
    assert "Practice window" in told and "8 minutes" in told


def test_a_test_that_fails_still_gives_the_mouse_back(pretend):
    did = pretend()
    with pytest.raises(ZeroDivisionError), mouse_alert.taking("Practice window", 8, seconds=0.3):
        1 / 0
    assert until(lambda: did()[-1] == ["yours again"])


def test_cancel_stops_the_test_before_it_starts(pretend):
    did = pretend("cancel")
    with pytest.raises(mouse_alert.Cancelled), mouse_alert.taking("Practice window", 8, seconds=0.3):
        pytest.fail("the test started after Cancel")
    assert [line[0] for line in did()] == ["before"]


@pytest.mark.parametrize("how", ["before crashes", "before is silent", "before shows nowhere", "too quick",
                                 "running crashes", "running is silent", "running shows nowhere"])
def test_a_warning_nobody_could_see_stops_the_test(pretend, how):
    pretend(how)
    with pytest.raises(mouse_alert.NotWarned), mouse_alert.taking("Practice window", 8, seconds=1.5):
        pytest.fail("the test started without a warning")


def test_a_system_without_a_window_stops_the_test(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv(mouse_alert.OUTER, raising=False)
    with pytest.raises(mouse_alert.NotWarned), mouse_alert.taking("Practice window", 8):
        pytest.fail("the test started without a warning")


def test_the_warning_says_that_the_test_starts_by_itself(pretend):
    did = pretend()
    with mouse_alert.taking("Practice window", 8, seconds=0.3):
        assert "starts by itself" in did()[0][3]


@pytest.mark.parametrize("minutes, seconds", [(0.5, 30), (5, 30), (5.1, 60), (8, 60), (10, 60), (15, 90), (60, 360)])
def test_every_started_five_minutes_of_the_test_give_thirty_seconds(monkeypatch, minutes, seconds):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert mouse_alert.countdown(minutes) == seconds
    assert mouse_alert.countdown(minutes, 1) == seconds  # a script may ask for more time, not for less
    assert mouse_alert.countdown(minutes, 400) == 400


def test_the_length_of_the_test_sets_the_countdown_on_the_screen(monkeypatch):
    asked = []
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv(mouse_alert.OUTER, raising=False)
    monkeypatch.setattr(mouse_alert, "window_program", lambda folder: ["pretend"])

    def warn(program, seconds, title, body):
        asked.append(seconds)
        raise mouse_alert.Cancelled("enough seen")

    monkeypatch.setattr(mouse_alert, "warn", warn)
    with pytest.raises(mouse_alert.Cancelled), mouse_alert.taking("Practice window", 8):
        pass
    assert mouse_alert.main(["--test", "Practice window", "--minutes", "12"]) == 10
    assert asked == [60, 90]


@pytest.mark.skipif(sys.platform == "win32", reason="on Windows every part warns for itself")
def test_a_part_of_a_test_that_was_announced_does_not_warn_again(pretend):
    did = pretend()
    with mouse_alert.taking("Both parts", 8, seconds=0.3):
        with mouse_alert.taking("Second part", 3, seconds=0.3):
            assert [line[0] for line in did()].count("before") == 1
        assert ["yours again"] not in did()


@pytest.mark.skipif(sys.platform == "win32", reason="on Windows every part warns for itself")
def test_a_part_that_takes_longer_than_was_announced_warns_for_itself(pretend):
    did = pretend()
    with mouse_alert.taking("Short", 1, seconds=0.3), mouse_alert.taking("Long", 30, seconds=0.3):
        assert [line[0] for line in did()].count("before") == 2


def test_an_old_note_of_a_warning_does_not_count(pretend, monkeypatch):
    did = pretend()
    monkeypatch.setenv(mouse_alert.OUTER, f"{os.getpid()}:{time.time() + 9999}")  # alive, but no sign
    with mouse_alert.taking("Practice window", 1, seconds=0.3):
        assert did()[0][0] == "before"


def command(*words):
    return ["--test", "Practice window", "--minutes", "8", "--seconds", "0.3", "--", *words]


def test_any_command_can_be_started_behind_the_warning(pretend, tmp_path):
    did = pretend()
    mark = tmp_path / "mark"
    code = mouse_alert.main(command(sys.executable, "-c", f"open({str(mark)!r}, 'w').close(); raise SystemExit(7)"))
    assert code == 7 and mark.exists()
    assert until(lambda: did()[-1] == ["yours again"])


@pytest.mark.parametrize("how, code", [("cancel", 10), ("before crashes", 11)])
def test_a_command_never_starts_without_the_warning(pretend, tmp_path, how, code):
    pretend(how)
    mark = tmp_path / "mark"
    assert mouse_alert.main(command(sys.executable, "-c", f"open({str(mark)!r}, 'w').close()")) == code
    assert not mark.exists()


REAL_INPUT = re.compile(r"WindowsDriver\(\)|MacApi\(\)|MacDriver\(\)|configure_runtime\(True, \"(mac|windows)\"\)|CGEventPost\b|SendInput\b")


def test_every_script_and_test_that_sends_real_input_warns_first():
    files = [path for folder in ("scripts", "tests") for path in sorted((ROOT / folder).rglob("*.py"))]
    senders = {path.name: path.read_text(encoding="utf-8") for path in files
               if path.name != Path(__file__).name and REAL_INPUT.search(path.read_text(encoding="utf-8"))}
    assert {"benchmark_computer_use_full.py", "test_computer_mac_desktop.py", "test_computer_use_windows.py"} <= set(senders)
    made_up = {"test_computer_use_mac.py", "test_computer_use_driver.py", "test_computer_use.py"}  # their system calls are pretend ones
    assert [name for name, text in senders.items() if name not in made_up and "mouse_alert.taking(" not in text] == []


# The real windows, on GitHub's machines ----------------------------------------------------------

real = pytest.mark.skipif(not ON_GITHUB or sys.platform not in {"darwin", "win32"}, reason="opens windows, so only on GitHub's Mac and Windows")


def front():
    if sys.platform == "darwin":
        from davellm_computer_mac import MacApi
        return MacApi().front_pid()
    import ctypes
    return ctypes.windll.user32.GetForegroundWindow()


def picture(name):
    folder = os.environ.get("CHECK_ALERT")
    if folder:
        import davellm_computer_use as cu
        Path(folder).mkdir(exist_ok=True)
        frame = cu.select_driver("mac" if sys.platform == "darwin" else "windows").capture()
        (Path(folder) / f"{name}.png").write_bytes(frame.png)


@real
def test_the_real_warning_counts_down_and_leaves_the_front_alone(monkeypatch, tmp_path):
    monkeypatch.delenv(mouse_alert.OUTER, raising=False)
    was, began = front(), time.monotonic()
    with mouse_alert.taking("The Computer Use benchmark (24 small tasks)", 8, seconds=3, stop="Moving the mouse ends it."):
        assert time.monotonic() - began >= 3
        assert front() == was
        picture("running")
    time.sleep(1)
    picture("after")
    assert front() == was


def click(x, y):
    if sys.platform == "darwin":
        import davellm_computer_mac as mac
        api = mac.MacApi()
        for kind in (mac.LEFT_DOWN, mac.LEFT_UP):
            api.mouse(kind, x, y, 0, 1)
            time.sleep(0.1)
    else:
        import ctypes
        ctypes.windll.user32.SetCursorPos(x, y)
        for flag in (2, 4):
            ctypes.windll.user32.mouse_event(flag, 0, 0, 0, 0)
            time.sleep(0.1)


def open_real(tmp_path, *words):
    return subprocess.Popen([*mouse_alert.window_program(tmp_path), *words], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)


@real
def test_a_click_on_the_real_cancel_button_cancels(tmp_path):
    was = front()
    window = open_real(tmp_path, "before", "20", "A test is about to use your mouse", "Practice window")
    try:
        shown = window.stdout.readline().split()
        assert shown[0] == "shown" and int(shown[1]) >= 1, shown
        x, y = (round(float(part)) for part in shown[2:4])
        time.sleep(0.5)
        picture("before")
        click(x, y)
        assert window.wait(5) == mouse_alert.CANCELLED
        assert front() == was
    finally:
        window.kill()


@real
@pytest.mark.parametrize("how, code", [("press", mouse_alert.CANCELLED), ("wait", 0)])
def test_the_real_result_window_opens_the_results_or_goes_by_itself(tmp_path, how, code):
    was = front()
    window = open_real(tmp_path, "results", "20" if how == "press" else "2", "The test is over", "Practice window\nFAILED: 6 passed, 2 failed", "6 of 8",
                       "bad" if how == "press" else "good")
    try:
        shown = window.stdout.readline().split()
        assert shown[:2] == ["shown", "1"], shown
        time.sleep(0.5)
        picture(f"results_{how}")
        if how == "press":
            click(*(round(float(part)) for part in shown[2:4]))
        assert window.wait(8) == code
        assert front() == was
    finally:
        window.kill()


@real
def test_the_real_sign_goes_when_the_test_is_killed(tmp_path):
    folder = tmp_path / "program"
    folder.mkdir()
    code = textwrap.dedent("""
        import json, os, pathlib, subprocess, sys
        from scripts import mouse_alert
        sign = subprocess.Popen([*mouse_alert.window_program(pathlib.Path(sys.argv[1])), "running", "Hands off", "Yours again"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        print(json.dumps([sign.stdout.readline(), sign.pid]), flush=True)
        os._exit(9)
    """)
    done = subprocess.run([sys.executable, "-c", code, str(folder)], cwd=ROOT, stdout=subprocess.PIPE, text=True, timeout=90)
    line, pid = json.loads(done.stdout)
    assert line.startswith("shown ") and done.returncode == 9

    def gone():
        if sys.platform == "win32":
            return str(pid) not in subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout
        return subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode != 0

    assert until(gone, 25)
