# Computer Use

Computer Use lets DaveLLM carry out routine desktop steps on the serving PC, show what it did, and stop when you tell it to. It asks before sending anything or making a consequential change.

It is off by default. Normal chat never captures the screen or moves the mouse.

## Enable on Windows

```powershell
$env:DAVE_ENABLE_TOOLS = "true"
$env:DAVE_ENABLE_COMPUTER_USE = "true"
```

`scripts/windows/launch-davellm.ps1` leaves both flags unchanged unless you set them first. The launcher does not turn Computer Use on by itself.

Recommended local Ollama vision models: `qwen2.5vl`, `llava`, `llama3.2-vision`, or another model whose `/api/show` capabilities include `vision`.

Open **Live**, pick the vision model, choose a mode, and describe the task.

## Modes

| Mode | Behavior |
|---|---|
| Observe only | Screenshots, window list, and waits. No mouse or keyboard. |
| Step approve | Every desktop input waits for approval, with a preview of the action and target. |
| Live Auto | Routine clicks, moves, scrolls, typing, and navigation run. Sending, submitting, deleting, closing, admin changes, Enter, Alt+F4, Win+R, and Shift+Delete pause for approval. |

## Stop

**Emergency Stop** latches the action gate first, then cancels the run. No queued mouse or keyboard event may commit after Stop.

## Hosts

Windows is the supported desktop driver (Win32 capture, SendInput, per-monitor DPI awareness). macOS and Linux report capability in plain language and do not crash. Tests use the mock driver.

## Coordinates

The model sees a screenshot scaled so the long edge is at most 1280 pixels. Points may be scaled pixels, normalized 0–1, or physical screen pixels. DaveLLM maps them back to physical virtual-desktop pixels and clamps to the captured monitor. Clicks use those physical pixels, so 125%, 150%, and 200% DPI scales stay aligned.
