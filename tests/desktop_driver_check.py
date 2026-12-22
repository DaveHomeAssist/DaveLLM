"""Drive the real desktop driver of this machine and prove what each action did.

Run by CI on throwaway Windows and macOS machines, and by hand on a computer whose desktop you can
spare for a minute: it opens its own small window, clicks and types in it, and closes it. It never
sends input unless its own window is in front.

    python tests/desktop_driver_check.py            capture, windows, lookups and input
    python tests/desktop_driver_check.py --look     capture, windows and lookups only
"""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TITLE = f"DaveLLM driver check {os.getpid()}"
CHILD = r'''
import json, sys, tkinter as tk
root = tk.Tk(); root.title(sys.argv[1]); root.geometry("420x260+140+140"); root.configure(bg="#2060c0")
log = []
def say(kind, event=None, **extra):
    log.append({"kind": kind, **extra}); open(sys.argv[2], "w").write(json.dumps({"log": log, "text": box.get("1.0", "end-1c"), "spots": spots}))
box = tk.Text(root, height=4, width=40, undo=True); box.place(x=20, y=20)
pad = tk.Canvas(root, width=360, height=90, bg="#ffcc00", highlightthickness=0); pad.place(x=20, y=130)
spots = {}
def place():
    root.update_idletasks()
    spots.update(text=[box.winfo_rootx() + 60, box.winfo_rooty() + 20], pad=[pad.winfo_rootx() + 60, pad.winfo_rooty() + 40])
    say("ready")
pad.bind("<ButtonPress-1>", lambda e: say("press", x=e.x_root, y=e.y_root))
pad.bind("<ButtonRelease-1>", lambda e: say("release", x=e.x_root, y=e.y_root))
pad.bind("<Double-Button-1>", lambda e: say("double"))
pad.bind("<MouseWheel>", lambda e: say("wheel", delta=e.delta))
box.bind("<KeyRelease>", lambda e: root.after(10, lambda: say("key", key=e.keysym)))
root.after(500, place); root.after(90000, root.destroy); root.lift(); root.attributes("-topmost", True); root.after(1500, lambda: root.attributes("-topmost", False)); root.mainloop()
'''


def main() -> int:
    import davellm_computer_use as cu
    results: list[tuple[str, bool, object]] = []

    def check(name, passed, detail=""):
        results.append((name, bool(passed), detail))
        print(("PASS " if passed else "FAIL ") + name, detail, flush=True)

    driver = cu.select_driver("auto")
    capability = driver.capability()
    print(json.dumps(capability, indent=1))
    look_only = "--look" in sys.argv
    if not (capability["available"] or (look_only and capability.get("observe_available"))):
        print("Cannot run:", capability["reason"])
        return 2
    state = Path(os.environ.get("RUNNER_TEMP") or "/tmp") / f"davellm-driver-check-{os.getpid()}.json"
    child = subprocess.Popen([sys.executable, "-c", CHILD, TITLE, str(state)])

    def read():
        for _ in range(100):
            try:
                return json.loads(state.read_text())
            except (OSError, ValueError):
                time.sleep(0.1)
        raise RuntimeError("the test window never appeared")
    gate = cu.ActionGate()
    token = gate.token()
    try:
        spots = read()["spots"]
        time.sleep(2)
        listed = [row for row in driver.windows() if TITLE in row["title"]]
        check("window is listed by title", listed, listed)
        frame = driver.capture()
        if os.environ.get("CHECK_PICTURE"):
            Path(os.environ["CHECK_PICTURE"]).write_bytes(frame.png)
        import numpy as np
        picture = np.frombuffer(frame.rgb, dtype=np.uint8).reshape(frame.scaled_height, frame.scaled_width, 3)
        x, y = cu.frame_point(*spots["pad"], frame)
        colour = [int(value) for value in picture[y, x]]
        check("the picture and the pointer use the same coordinates",
              colour[0] > 180 and colour[1] > 140 and colour[2] < 110, {"pixel": colour, "size": [frame.scaled_width, frame.scaled_height]})
        started = time.monotonic()
        driver.capture()
        check("capture is quick enough", time.monotonic() - started < 3, round(time.monotonic() - started, 2))
        print("element at text:", driver.element_at(*spots["text"]), " element at pad:", driver.element_at(*spots["pad"]))
        if look_only:
            return 0 if all(passed for _, passed, _ in results) else 1

        front = driver.focus(None, listed[0]["id"], gate, token) if listed else {}
        check("window comes to the front", TITLE in front.get("title", ""), front)
        if TITLE not in driver.active_window()["title"]:
            print("The test window is not in front, so no input is sent.")
            return 1
        driver.click(*spots["pad"], "left", 1, gate, token)
        time.sleep(0.4)
        presses = [item for item in read()["log"] if item["kind"] == "press"]
        check("click lands on the point", presses and abs(presses[0]["x"] - spots["pad"][0]) <= 2
              and abs(presses[0]["y"] - spots["pad"][1]) <= 2, {"wanted": spots["pad"], "got": presses[:1]})
        time.sleep(0.8)
        driver.click(*spots["pad"], "left", 2, gate, token)
        time.sleep(0.4)
        check("double click is one gesture", any(item["kind"] == "double" for item in read()["log"]))
        driver.scroll(*spots["pad"], 0, -2, gate, token)
        time.sleep(0.4)
        wheel = [item for item in read()["log"] if item["kind"] == "wheel"]
        check("negative dy scrolls down", wheel and all(item["delta"] < 0 for item in wheel), wheel[:2])
        driver.drag(*spots["pad"], spots["pad"][0] + 120, spots["pad"][1] + 20, gate, token)
        time.sleep(0.4)
        release = [item for item in read()["log"] if item["kind"] == "release"][-1]
        check("drag ends where it should", abs(release["x"] - spots["pad"][0] - 120) <= 3, release)

        driver.click(*spots["text"], "left", 1, gate, token)
        time.sleep(0.3)
        print("focused:", driver.focused_element())
        wanted = "Hello, World. [1/2] caf\u00e9"
        driver.type_text(wanted + "\nend", gate, token)
        time.sleep(0.6)
        check("typed text arrives exactly", read()["text"] == wanted + "\nend", repr(read()["text"]))
        driver.key((".",), gate, token)
        time.sleep(0.4)
        check("the full stop key types a full stop", read()["text"].endswith("end."), repr(read()["text"][-6:]))
        driver.key(("shift", "left"), gate, token)
        driver.key(("backspace",), gate, token)
        time.sleep(0.4)
        check("shift+left selects, backspace removes", read()["text"].endswith("\nend"), repr(read()["text"][-6:]))

        # Stop in the middle: nothing may stay held.
        stopper = cu.ActionGate()
        stop_token = stopper.token()
        before = len([item for item in read()["log"] if item["kind"] == "release"])
        threading.Timer(0.06, stopper.stop).start()
        try:
            driver.drag(*spots["pad"], spots["pad"][0] + 200, spots["pad"][1] + 30, stopper, stop_token)
            stopped = False
        except cu.StoppedError:
            stopped = True
        time.sleep(0.4)
        after = len([item for item in read()["log"] if item["kind"] == "release"])
        check("stop during a drag lets the button go", stopped and after == before + 1, {"stopped": stopped})

        check("Escape reads as up", driver.stop_key_down() is False)
        if sys.platform == "win32":
            driver._send([driver._key_event(0x1B)], gate, token)
            held = driver.stop_key_down()
            driver._release([driver._key_event(0x1B, True)])
        else:
            driver._key(0x35, True, 0)
            time.sleep(0.1)
            held = driver.stop_key_down()
            driver._key(0x35, False, 0)
        time.sleep(0.2)
        check("a held Escape is seen, then released", held and driver.stop_key_down() is False)
    finally:
        child.terminate()
        state.unlink(missing_ok=True)
    failed = [name for name, passed, _ in results if not passed]
    print(f"{len(results) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
