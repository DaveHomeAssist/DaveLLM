# Computer Use

Computer Use lets DaveLLM look at the desktop of the computer that runs the router, take routine steps there, show each one, and stop when you say so. It works on Windows and macOS.

It is off by default. Normal chat never captures the screen or moves the mouse, and the desktop tools are not offered to ordinary tool runs: they only work inside a run started from **Live**.

## Turn it on

Windows (PowerShell), before you start DaveLLM:

```powershell
$env:DAVE_ENABLE_TOOLS = "true"
$env:DAVE_ENABLE_COMPUTER_USE = "true"
```

macOS (Terminal), before you start DaveLLM:

```bash
export DAVE_ENABLE_TOOLS=true
export DAVE_ENABLE_COMPUTER_USE=true
```

Neither launcher turns Computer Use on by itself.

macOS also asks you for two permissions, for the program that runs the router. DaveLLM cannot grant them.

| Permission | Needed for |
|---|---|
| Screen Recording | Screenshots. Without it no mode works. |
| Accessibility | Mouse, keyboard, and reading what kind of control is under the pointer. Without it only Observe only works. |

The **Permissions** button in Live asks macOS to show its prompts. Both switches are in System Settings, Privacy & Security. Restart the router after changing them.

Pick a local Ollama model whose `/api/show` capabilities include `vision`, for example `qwen2.5vl`. Then open **Live**, choose the monitor and a mode, and describe the task.

## Modes

| Mode | Behavior |
|---|---|
| Observe only | Screenshots, window list and waits. No mouse or keyboard. |
| Step approve | Every desktop input waits for your approval. The marker shows where the waiting click will land. |
| Live Auto | Only the actions in the next table run by themselves. Everything else waits for approval. |

## What Live Auto runs by itself

The model describes each action, but its description can only add a reason to ask. An action runs unattended only when the operating system confirms what it will touch.

| Action | Runs by itself when |
|---|---|
| Move, scroll, wait, focus a window | The model did not describe it as risky |
| Left click | The system reports a text field, menu, disclosure control or scroll bar there |
| Type | The system reports that a text field has focus, and the text holds no Enter or Tab |
| Hotkey | It is on the short list in `SAFE_COMBOS`: Tab, Escape, arrows, Home, End, Page Up, Page Down, Shift with an arrow, select all, find |

The Windows driver cannot look up controls yet, so on Windows every click and all typing wait for approval.

Just before an action runs, DaveLLM checks that the same window is in front and that the screen around the target has not changed since the screenshot. If either changed, nothing is done and the model gets a new screenshot.

## Stop

- **Emergency Stop** in Live. It works after a page reload too, because the router knows which run owns the desktop.
- **Hold Escape for one second** on the controlled computer, from any app.

Stop blocks further input first, releases any key or mouse button that is held, and then cancels the run.

Only one run can control the desktop at a time. A second start is refused.

## Coordinates

The model sees a screenshot whose long edge is at most 1280 pixels. Models answer in different units, so DaveLLM picks one from the model name: Qwen3-VL and Qwen3.5 use 0 to 1000, and the others use pixels of the picture they were shown. A model can also name the space itself: `scaled`, `normalized` (0 to 1), `permille` (0 to 1000) or `screen`. DaveLLM maps the point to the captured monitor and clamps it there.

Windows input uses physical pixels with per-monitor DPI awareness. macOS input uses screen points.

## Tests and what they prove

| Check | Proves |
|---|---|
| `tests/test_computer_use.py` | Approval rules, Stop, one run at a time, mapping and routes, on a mock desktop |
| `tests/test_computer_mac.py` | macOS key and permission logic without a Mac |
| `tests/browser_computer_use.cjs` | Live view, reload and Stop, with a made-up router |
| `tests/desktop_driver_check.py` | The real driver on a real desktop, inside a window the script opens. `--look` sends no input |

None of these shows how well a particular vision model finds controls. Check a new model in Observe only and Step approve first.

Linux has no desktop driver. Live says so and stays unavailable.
