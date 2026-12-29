"""The windows of mouse_alert.py on Windows. They never activate, so the app in front stays in front.

  before SECONDS TITLE BODY   a countdown with a Cancel button on every screen; exit 0 at its end, 10 after Cancel
  results SECONDS TITLE BODY BIG good|bad   how a test went, on the main screen; exit 10 after Open the results, 0 after Close or in time
  running SIGN AFTER          a sign at the top of every screen; it says AFTER once stdin ends, then goes

It prints "shown SCREENS X Y" once the windows are on screen (X Y: the middle of Cancel). Exit 12: nobody can see them.
"""
import ctypes
import math
import os
import sys
import threading
import time
import tkinter
from ctypes import wintypes as w

CANCELLED, UNSEEN = 10, 12
RED, GREEN, SLATE = "#b31212", "#0d6b29", "#293345"


def main(mode, *words):
    user32 = ctypes.WinDLL("user32")
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    pointer = ctypes.c_void_p
    for name, result, arguments in (
        ("OpenInputDesktop", pointer, [w.DWORD, w.BOOL, w.DWORD]), ("GetAncestor", pointer, [pointer, w.UINT]),
        ("GetForegroundWindow", pointer, []), ("SetForegroundWindow", w.BOOL, [pointer]), ("IsWindowVisible", w.BOOL, [pointer]),
        ("GetWindowLongW", ctypes.c_long, [pointer, ctypes.c_int]), ("SetWindowLongW", ctypes.c_long, [pointer, ctypes.c_int, ctypes.c_long]),
    ):
        function = getattr(user32, name)
        function.restype, function.argtypes = result, arguments
    if not user32.OpenInputDesktop(0, False, 0x100):  # a locked screen, or a session nobody sees
        return UNSEEN
    screens = []
    procedure = ctypes.WINFUNCTYPE(w.BOOL, pointer, pointer, ctypes.POINTER(w.RECT), w.LPARAM)

    def found(monitor, context, box, data):
        x, y = w.UINT(96), w.UINT(96)
        ctypes.windll.shcore.GetDpiForMonitor(pointer(monitor), 0, ctypes.byref(x), ctypes.byref(y))
        screens.append((box[0].left, box[0].top, box[0].right - box[0].left, x.value / 96))
        screens[-1] += (box[0].bottom - box[0].top,)
        return True

    user32.EnumDisplayMonitors(None, None, procedure(found), 0)
    was = user32.GetForegroundWindow()
    root = tkinter.Tk()
    root.withdraw()
    running, results, tops, numbers, signs, buttons = mode == "running", mode == "results", [], [], [], []
    color = RED if not results else GREEN if words[4] == "good" else SLATE
    if results:
        screens[:] = sorted(screens, key=lambda screen: (screen[0], screen[1]) != (0, 0))[:1]  # the main screen starts at 0, 0
    outcome = []

    def close(code):
        outcome.append(code)
        root.destroy()

    for left, top, across, scale, down in screens:
        def px(value, scale=scale):
            return round(value * scale)

        window = tkinter.Toplevel(root, bg=color)
        window.withdraw()
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        width, height = (min(px(960), across - 40), px(30)) if running else (px(680), px(420))
        y = top if running else top + (down - height) // 2
        window.geometry(f"{width}x{height}+{left + (across - width) // 2}+{y}")

        def text(value, size, bold, window=window, width=width, px=px):
            label = tkinter.Label(window, text=value, bg=color, fg="white", wraplength=width - px(40),
                                  font=("Segoe UI", -px(size), "bold" if bold else "normal"))
            return label

        if running:
            signs.append(text(words[0], 14, True))
            size = 14
            while size > 9 and signs[-1].winfo_reqheight() > height:  # long words get smaller, so that their end is never cut off
                size -= 1
                signs[-1].configure(font=("Segoe UI", -px(size), "bold"))
            signs[-1].pack(expand=True)
        else:
            text(words[1], 26, True).pack(pady=(px(28), px(8)))
            text(words[2], 17, False).pack()
            row = tkinter.Frame(window, bg=color)
            row.pack(side="bottom", pady=px(24))
            for title, code in (("Open the results", CANCELLED), ("Close", 0)) if results else (("Cancel the test", CANCELLED),):
                button = tkinter.Button(row, text=title, command=lambda code=code: close(code), bg="white", fg=color, relief="flat",
                                        takefocus=0, font=("Segoe UI", -px(22), "bold"), padx=px(40), pady=px(8))
                button.pack(side="left", padx=px(10))
                buttons.append(button)
            big = text(words[3] if results else "", 88, True)
            big.pack(side="bottom")
            if not results:
                numbers.append(big)
        window.update_idletasks()
        handle = user32.GetAncestor(window.winfo_id(), 2)
        # Never activated, not in the taskbar; clicks go through the sign
        user32.SetWindowLongW(handle, -20, user32.GetWindowLongW(handle, -20) | 0x08000000 | 0x80 | (0x20 | 0x80000 if running else 0))
        if running:
            window.attributes("-alpha", 0.99)  # a layered window stays empty until it is given an opacity
        window.deiconify()
        tops.append(window)
    root.update()
    if was and user32.GetForegroundWindow() != was:
        user32.SetForegroundWindow(was)
    end = time.monotonic() + (0 if running else float(words[0]))
    parent = ctypes.WinDLL("kernel32")
    parent.OpenProcess.restype, parent.OpenProcess.argtypes = pointer, [w.DWORD, w.BOOL, w.DWORD]
    parent.WaitForSingleObject.argtypes = [pointer, w.DWORD]
    starter = parent.OpenProcess(0x00100000, False, os.getppid())
    ended = threading.Event()

    def tick():
        if running:
            if ended.is_set():
                for window, sign in zip(tops, signs):
                    window.configure(bg=GREEN)
                    sign.configure(bg=GREEN, text=words[1])
                user32.MessageBeep(0x40)
                root.after(8000, lambda: close(0))
                return
        else:
            left = end - time.monotonic()
            if starter and parent.WaitForSingleObject(starter, 0) == 0:
                return close(UNSEEN)
            if left <= 0:
                return close(0)
            for number in numbers:
                number.configure(text=str(math.ceil(left)))
        root.after(100, tick)

    def say():
        seen = sum(bool(user32.IsWindowVisible(user32.GetAncestor(window.winfo_id(), 2))) for window in tops)
        if not seen or seen < len(screens):
            return close(UNSEEN)
        x, y = (buttons[0].winfo_rootx() + buttons[0].winfo_width() // 2, buttons[0].winfo_rooty() + buttons[0].winfo_height() // 2) if buttons else (0, 0)
        print("shown", seen, x, y, flush=True)
        if running:
            threading.Thread(target=lambda: (sys.stdin.read(), ended.set()), daemon=True).start()

    if not running:
        user32.MessageBeep(0x40 if results else 0x30)
    tick()
    root.after(300, say)
    root.mainloop()
    return outcome[0] if outcome else UNSEEN


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
