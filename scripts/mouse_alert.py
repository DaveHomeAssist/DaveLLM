"""Warns the person at this computer before something takes their mouse and keyboard, and tells them when it is over.

Around any command, in any project (copy this file with mouse_alert_mac.m and mouse_alert_windows.py):

  python scripts/mouse_alert.py --test "Practice window" --minutes 8 -- python my_test.py
  python scripts/mouse_alert.py --test "Practice window" --minutes 8        # only shows it; starts nothing

Inside a script:

  with mouse_alert.taking("Practice window", minutes=8):
      ...  # send mouse and keyboard input only in here

Every screen shows which test it is, how long it takes, a countdown and a Cancel button. The countdown is
30 seconds for every started 5 minutes of the test, and with no answer the test starts by itself at its end. After
that a small red sign stays at the top of every screen. It turns green when the test is over, also when the test
failed or was killed.
None of these windows takes the keyboard or changes which app is in front.

No warning, no test: Cancel raises `Cancelled` (exit code 10), and a warning that could not be shown, for example
on a locked screen, raises `NotWarned` (exit code 11). Otherwise the command's own exit code is passed on.
It uses no notification of the system, so nothing in its settings can hide it. Needs only Python; a Mac also needs clang.
"""

from __future__ import annotations

import argparse
import contextlib
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Iterator, Sequence

HERE = Path(__file__).resolve().parent
SECONDS, FOR_MINUTES = 30.0, 5.0  # the countdown a person gets for every started five minutes of the test
CANCELLED, NOT_SHOWN = 10, 11
OUTER = "MOUSE_ALERT"  # names the sign of a test that already warned, for the parts it starts
NAME = "mouse_alert_window"


class NotWarned(RuntimeError):
    """The person was not warned, so nothing may be sent."""


class Cancelled(NotWarned):
    """The person pressed Cancel."""


def countdown(minutes: float, seconds: float | None = None) -> float:
    """GitHub's own machines have nobody in front of them, so only there it may be shorter."""
    least = SECONDS * max(1, math.ceil(minutes / FOR_MINUTES))
    if seconds is None:
        return least
    return seconds if os.environ.get("GITHUB_ACTIONS") == "true" else max(least, seconds)


def window_program(folder: Path) -> list[str]:
    """The command that opens the windows on this system."""
    if sys.platform == "win32":
        return [sys.executable, str(HERE / "mouse_alert_windows.py")]
    if sys.platform != "darwin":
        raise NotWarned("the warning needs a Mac or a Windows desktop")
    program = folder / NAME
    try:
        built = subprocess.run(["clang", "-fobjc-arc", "-framework", "Cocoa", "-framework", "QuartzCore", "-o", str(program), str(HERE / "mouse_alert_mac.m")],
                               capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise NotWarned("the warning could not be built: it needs Apple's command line tools (xcode-select --install)") from exc
    if built.returncode:
        raise NotWarned(f"the warning could not be built: {built.stderr.strip()[-2000:]}")
    return [str(program)]


def was_shown(line: str) -> bool:
    words = line.split()
    return len(words) > 1 and words[0] == "shown" and words[1].isdigit() and int(words[1]) > 0


def warn(program: Sequence[str], seconds: float, title: str, body: str) -> None:
    """Returns only when the countdown was on a screen to its end and its windows are closed."""
    began = time.monotonic()
    try:
        done = subprocess.run([*program, "before", f"{seconds:g}", title, body], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, text=True, timeout=seconds + 30)
    except (OSError, subprocess.SubprocessError) as exc:
        raise NotWarned("the warning did not work, so nothing was started") from exc
    if done.returncode == CANCELLED:
        raise Cancelled("Cancel was pressed, so nothing was started")
    if done.returncode or not was_shown(done.stdout) or time.monotonic() - began < seconds:
        raise NotWarned("the warning could not be shown on a screen, so nothing was started")


def open_sign(program: Sequence[str], sign: str, after: str) -> subprocess.Popen[str]:
    """The sign turns green by itself once nobody holds its input open any more."""
    try:  # a session of its own, so that Ctrl+C for the test does not close the sign too
        window = subprocess.Popen([*program, "running", sign, after], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  text=True, start_new_session=True)
    except OSError as exc:
        raise NotWarned("the sign could not be shown, so nothing was started") from exc
    said: list[str] = []
    reader = threading.Thread(target=lambda: said.append(window.stdout.readline()), daemon=True)  # type: ignore[union-attr]
    reader.start()
    reader.join(30)
    if not said or not was_shown(said[0]):
        window.kill()
        window.wait()
        raise NotWarned("the sign could not be shown, so nothing was started")
    return window


def already_warned(minutes: float) -> bool:
    """Whether a test that warned, and whose sign is still up, announced enough time for this part of it."""
    pid, _, end = os.environ.get(OUTER, "").partition(":")
    if sys.platform == "win32" or not pid.isdigit():
        return False
    try:
        if time.time() + minutes * 60 > float(end):
            return False
        shown = subprocess.run(["ps", "-ww", "-o", "command=", "-p", pid], capture_output=True, text=True, timeout=10).stdout
    except (ValueError, OSError, subprocess.SubprocessError):
        return False
    return " running Hands off" in shown


@contextlib.contextmanager
def taking(test: str, minutes: float, seconds: float | None = None, stop: str = "") -> Iterator[subprocess.Popen[str] | None]:
    """Warn, then hold the sign up for as long as the block runs. `stop` says how a person ends this test."""
    if already_warned(minutes):
        yield None
        return
    length = f"{minutes:g} minute" + ("" if minutes == 1 else "s")
    with tempfile.TemporaryDirectory(prefix="mouse-alert-", ignore_cleanup_errors=True) as folder:
        program = window_program(Path(folder))
        warn(program, countdown(minutes, seconds), "A test is about to take your mouse and keyboard",
             f"{test}\nIt needs them for up to {length}. It starts by itself when the countdown ends. Let go before then, or press Cancel." + (f"\n{stop}" if stop else ""))
        sign = open_sign(program, f"Hands off: {test} is using the mouse and keyboard." + (f" {stop}" if stop else ""),
                         f"The mouse and keyboard are yours again. {test} is over.")
        before = os.environ.get(OUTER)
        os.environ[OUTER] = f"{sign.pid}:{time.time() + minutes * 60 + 60}"
        try:
            yield sign
        finally:
            if before is None:
                os.environ.pop(OUTER, None)
            else:
                os.environ[OUTER] = before
            with contextlib.suppress(OSError):
                sign.stdin.close()  # type: ignore[union-attr]


def run(command: Sequence[str], sign: subprocess.Popen[str] | None) -> int:
    """The command holds the sign too, so the sign stays red if only this program is killed."""
    hold = (sign.stdin.fileno(),) if sign and sign.stdin and sys.platform != "win32" else ()
    child = subprocess.Popen(command, pass_fds=hold)
    try:
        while True:
            try:
                return child.wait()
            except KeyboardInterrupt:
                continue  # Ctrl+C reached the command as well, which cleans up after itself
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--test", required=True, help="what is about to use the mouse, in a few words")
    parser.add_argument("--minutes", type=float, required=True, help="the longest it may take")
    parser.add_argument("--seconds", type=float, help="a longer countdown than 30 seconds for every 5 minutes of the test")
    parser.add_argument("--stop", default="", help='how a person ends it, such as "Move the mouse to stop it."')
    parser.add_argument("command", nargs="*", help="after --: what to start; leave it out to only show the warning")
    args = parser.parse_args(argv)
    try:
        with taking(args.test, args.minutes, args.seconds, args.stop) as sign:
            if args.command:
                return run(args.command, sign)
            time.sleep(4)
            return 0
    except NotWarned as exc:
        print(f"Not started: {exc}", file=sys.stderr)
        return CANCELLED if isinstance(exc, Cancelled) else NOT_SHOWN


if __name__ == "__main__":
    sys.exit(main())
