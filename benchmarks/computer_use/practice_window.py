"""The practice window on Windows: the form of practice_window.m, built from plain Win32 controls so that each has a name.

Arguments: state file, "x,y" for its top left corner, first text of the Note field, 1 when Ready starts ticked.
"""
import ctypes
import json
import os
import sys
from ctypes import wintypes as w

ADD, READY, SEND = 1, 2, 3
TICK, LIFE, SAVED = 1, 2, 100


def main(state_path, place, first_note, first_ready):
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    user32, gdi32, kernel32 = (ctypes.WinDLL(name) for name in ("user32", "gdi32", "kernel32"))
    pointer, number, result = ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t
    procedure = ctypes.WINFUNCTYPE(result, pointer, w.UINT, ctypes.c_size_t, ctypes.c_ssize_t)

    class WindowClass(ctypes.Structure):
        _fields_ = [("style", w.UINT), ("procedure", procedure), ("extra", number), ("more", number), ("instance", pointer),
                    ("icon", pointer), ("cursor", pointer), ("background", pointer), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]

    for library, name, answer, arguments in (
        (user32, "CreateWindowExW", pointer, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[number] * 4, *[pointer] * 4]),
        (user32, "DefWindowProcW", result, [pointer, w.UINT, ctypes.c_size_t, ctypes.c_ssize_t]),
        (user32, "SendMessageW", result, [pointer, w.UINT, ctypes.c_size_t, ctypes.c_ssize_t]),
        (user32, "SetWindowTextW", w.BOOL, [pointer, w.LPCWSTR]),
        (user32, "GetWindowTextW", number, [pointer, w.LPWSTR, number]),
        (user32, "GetWindowTextLengthW", number, [pointer]),
        (user32, "SetTimer", pointer, [pointer, pointer, w.UINT, pointer]),
        (user32, "KillTimer", w.BOOL, [pointer, pointer]),
        (user32, "GetDpiForWindow", w.UINT, [pointer]),
        (user32, "SetWindowPos", w.BOOL, [pointer, pointer, *[number] * 4, w.UINT]),
        (user32, "GetClientRect", w.BOOL, [pointer, pointer]),
        (user32, "GetWindowRect", w.BOOL, [pointer, pointer]),
        (user32, "ClientToScreen", w.BOOL, [pointer, pointer]),
        (user32, "SetForegroundWindow", w.BOOL, [pointer]),
        (user32, "LoadCursorW", pointer, [pointer, pointer]),
        (gdi32, "CreateFontW", pointer, [*[number] * 5, *[w.DWORD] * 8, w.LPCWSTR]),
        (gdi32, "GetStockObject", pointer, [number]),
        (gdi32, "SetBkMode", number, [pointer, number]),
        (kernel32, "GetModuleHandleW", pointer, [w.LPCWSTR]),
        (kernel32, "OpenProcess", pointer, [w.DWORD, w.BOOL, w.DWORD]),
        (kernel32, "WaitForSingleObject", w.DWORD, [pointer, w.DWORD]),
    ):
        function = getattr(library, name)
        function.restype, function.argtypes = answer, arguments
    parent = kernel32.OpenProcess(0x00100000, False, os.getppid())  # only to notice that it ended
    white = gdi32.GetStockObject(0)
    form = {"notes": [], "waiting": [], "sent": 0, "last": ""}
    parts = {}

    def text_of(handle):
        buffer = ctypes.create_unicode_buffer(user32.GetWindowTextLengthW(handle) + 1)
        user32.GetWindowTextW(handle, buffer, len(buffer))
        return buffer.value

    def box(handle, inside=False):
        rect, corner = w.RECT(), w.POINT()
        (user32.GetClientRect if inside else user32.GetWindowRect)(handle, ctypes.byref(rect))
        if inside:
            user32.ClientToScreen(handle, ctypes.byref(corner))
        return [rect.left + corner.x, rect.top + corner.y, rect.right - rect.left, rect.bottom - rect.top]

    def write():
        state = json.dumps({
            "pid": os.getpid(), "rect": box(window, True), "note": text_of(parts["Note"]), "notes": form["notes"],
            "ready": user32.SendMessageW(parts["Ready"], 0xF0, 0, 0) == 1, "sent": form["sent"],
            "spots": {name: box(parts[name]) for name in ("Note", "Add note", "Ready", "Send")}})
        if state == form["last"]:
            return
        try:
            with open(state_path + ".new", "w", encoding="utf-8") as out:
                out.write(state)
            os.replace(state_path + ".new", state_path)
            form["last"] = state
        except OSError:
            pass  # someone is reading it just now; the next tick tries again

    @procedure
    def on_message(handle, message, first, second):
        if message == 0x0111 and first >> 16 == 0 and second:  # WM_COMMAND, a button was pressed
            if first == ADD:
                form["waiting"].append(text_of(parts["Note"]))
                user32.SetWindowTextW(parts["status"], "Saving...")
                user32.SetTimer(handle, SAVED + len(form["notes"]) + len(form["waiting"]), 800, None)
            elif first == SEND:
                form["sent"] += 1
                user32.SetWindowTextW(parts["status"], "Sent")
            return 0
        if message == 0x0113:  # WM_TIMER
            if first == LIFE or parent and kernel32.WaitForSingleObject(parent, 0) == 0:
                user32.PostQuitMessage(0)
            elif first >= SAVED:
                user32.KillTimer(handle, first)
                form["notes"].append(form["waiting"].pop(0))
                user32.SetWindowTextW(parts["list"], "\r\n".join(form["notes"]))
                user32.SetWindowTextW(parts["status"], "Saved")
            write()
            return 0
        if message == 0x0138:  # WM_CTLCOLORSTATIC
            gdi32.SetBkMode(first, 1)
            return white
        if message == 0x0002:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(handle, message, first, second)

    instance = kernel32.GetModuleHandleW(None)
    kind = WindowClass(0, on_message, 0, 0, instance, None, user32.LoadCursorW(None, 32512), white, None, "DaveLLMPracticeWindow")
    user32.RegisterClassW(ctypes.byref(kind))
    x, y = (int(part) for part in place.split(","))
    window = user32.CreateWindowExW(0, kind.name, "Stage notes", 0x02C00000, x, y, 900, 590, None, None, instance, None)
    scale = user32.GetDpiForWindow(window) / 96

    def add(name, control, text, at, size, style, code=0):
        left, top, across, down = (round(part * scale) for part in at)
        handle = parts[name] = user32.CreateWindowExW(0, control, text, 0x50000000 | style, left, top, across, down, window, code, instance, None)
        font = gdi32.CreateFontW(-round(size * scale), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        user32.SendMessageW(handle, 0x0030, font, 1)

    add("title", "STATIC", "Stage notes", (40, 24, 400, 34), 24, 0)
    add("label", "STATIC", "Note", (40, 90, 100, 22), 15, 0)  # right before the field, which takes its name from it
    add("Note", "EDIT", first_note, (40, 118, 500, 30), 16, 0x00810080)
    add("Add note", "BUTTON", "Add note", (560, 116, 140, 34), 14, 0x00010000, ADD)
    add("Ready", "BUTTON", "Ready", (40, 180, 120, 26), 14, 0x00010003, READY)
    add("Send", "BUTTON", "Send", (40, 236, 120, 34), 14, 0x00010000, SEND)
    add("status", "STATIC", "Nothing added yet", (40, 310, 700, 24), 16, 0)
    add("list", "STATIC", "", (40, 350, 700, 120), 16, 0)
    add("code", "STATIC", "Rack code QX7-42", (700, 528, 180, 16), 8, 0)
    user32.SendMessageW(parts["Ready"], 0xF1, int(first_ready == "1"), 0)
    outside, inside = box(window), box(window, True)
    user32.SetWindowPos(window, None, x, y, round(900 * scale) + outside[2] - inside[2], round(560 * scale) + outside[3] - inside[3], 0x0044)
    user32.SetForegroundWindow(window)
    user32.SetTimer(window, TICK, 100, None)
    user32.SetTimer(window, LIFE, 600_000, None)
    message = w.MSG()
    while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(message))
        user32.DispatchMessageW(ctypes.byref(message))


if __name__ == "__main__":
    main(*sys.argv[1:5])
