# Computer Use

Computer Use lets DaveLLM carry out routine desktop steps on the PC it runs on, show what it did, and stop when you tell it to. It asks before sending anything or making a consequential change.

It is off by default. Normal chat never captures the screen or moves the mouse: the desktop tools answer only to a run started from **Live**.

## Turn it on (Windows)

```powershell
$env:DAVE_ENABLE_TOOLS = "true"
$env:DAVE_ENABLE_COMPUTER_USE = "true"
```

Set both before you launch. `scripts/windows/launch-davellm.ps1` never turns them on by itself.

## Turn it on (macOS)

```bash
export DAVE_ENABLE_TOOLS=true
export DAVE_ENABLE_COMPUTER_USE=true
```

Set both in the terminal you start DaveLLM from. The first start makes macOS ask for two permissions. If a prompt does not show, open System Settings, Privacy & Security:

1. **Screen Recording:** turn on the app that started DaveLLM. That is Terminal, if you started it there.
2. **Accessibility:** turn on the same app.
3. Quit that app and start DaveLLM again.

Until both are on, **Live** names the one that is missing and no run starts. Only you can grant them. They go to the whole app, so everything else started from that Terminal gets them too.

## Pick a model

Pick one whose Ollama capabilities list both `vision` and `tools`, such as `qwen3.5` or `qwen3-vl`. `llava` and `qwen2.5vl` list no tools, so a run on them is refused before it starts.

Open **Live**, pick the model, monitor and mode, and describe the task.

## Modes

| Mode | What happens |
|---|---|
| Observe only | Screenshots, the window list and waits. No mouse or keyboard. |
| Step approve | Every input waits for your approval and says what it will do. |
| Live Auto | Steps known to be routine run. Everything else asks first. |

### What Live Auto runs without asking

- A click whose stated purpose is `routine`, `navigate`, `read` or `focus`, on a named control that carries no risky word.
- Typed text with such a purpose, with no Enter, Tab or leading space in it.
- A short list of keys and combinations, such as Tab, arrows, Ctrl+C and Ctrl+S. A Mac has its own list, below.
- Moving the pointer, scrolling, and bringing a window to the front.

Everything else asks, including anything unclear: a missing purpose, an unnamed target, Enter, Space, Delete, Alt+letter, and controls named Send, Submit, Delete, Buy, OK, Close and similar (`RISKY_WORDS` in `davellm_computer_use.py`).

The model's word is not enough. DaveLLM reads the name of the real control under the pointer, and under the place a drag would drop. A risky or different name asks, whatever the model called it. An app that does not answer within two seconds asks too, and so does any control that the system cannot name, except a plain text field. Some apps publish no names, so every click in them asks.

**Keys on a Mac.** Cmd+C, X, V, A, Z, F, L, T, N, Cmd+Space, Cmd+Tab and word or line movement run without asking. Cmd+S asks, because it replaces the saved file without a dialog. So do Cmd+O and Cmd+Down, which open what is selected in Finder, Cmd+D, which is Don't Save in a save dialog, Cmd+Q, Cmd+W, Cmd+Delete, and anything not on the list (`ROUTINE_COMBOS` in `davellm_computer_mac.py`). Hotkeys with letters or punctuation need a US keyboard layout; typed text does not.

An approval waits 5 minutes. If nobody answers, the action is not sent and the run can be continued.

## Stop, Pause and Continue

- **Emergency Stop** closes the input gate first, then ends the run. It needs no run id, so it works after a reload. Stop waits for a batch already handed to the system to finish, then returns. No input follows it, except letting go of a key or button that is already down.
- **Ctrl+Alt+Esc** (Ctrl+Option+Esc on a Mac) does the same from any app, in the desktop app. The Live view shows the keys only when the system really granted them.
- **Pause** holds before the next action. Resume takes a new screenshot and chooses again, since you may have used the PC meanwhile. Paused time does not count toward a time limit.
- **Continue** carries on a run that stopped short, with its history.

There is no step or time limit unless you set one under **Limits**. A run also ends after 5 failed actions in a row, or after 5 actions in a row that lead to nothing new on the screen. Whatever ends it, the view shows the reason and how far the last action got, such as "typed 3 of 6 characters, then stopped".

One run holds the desktop at a time. A second one is refused until the first ends.

### When nothing changes

After every action DaveLLM compares the new screenshot with the one before it. If they match, it gives the app up to one second to react and then tells the model that nothing changed, so it tries something else instead of repeating the click. An action that only goes back to the screen before that, such as opening and closing the same menu, counts toward the 5 as well. Looking and waiting do not count.

DaveLLM's own window, the Windows taskbar and the Mac menu bar are left out of the comparison, because their clocks change by themselves. Anything else that moves, such as a video or an app with a clock of its own, counts as a change, so a run beside one is not stopped by this check. **Continue** and Resume start the count again.

## Clicks

The model sees a screenshot at most 1280 pixels on its long edge and gives points from 0 to 1000 on each axis. DaveLLM maps them to physical pixels of the captured monitor, so 125%, 150% and 200% scaling stay aligned. A point off the scale is refused rather than moved to the edge.

Before a model's first run that can click, DaveLLM shows it a drawn practice window and asks it to hit four 24-pixel squares. Landing within 4 pixels of a square counts. That also finds models that answer in pixels. A model that misses any square asks before every click in Live Auto, and is measured again on its next run.

Each reply gets one action, then a new screenshot. Input goes only to the window the model saw: after you approve, that window comes back to the front, and if another one is there instead, nothing is sent. DaveLLM never types into or clicks its own window.

## Hosts

Windows and macOS are supported. Linux says that it is not, in plain words, and does not crash. A locked screen or an administrator prompt cannot be captured or controlled; the run ends and says that.

## Routes

| Route | Use |
|---|---|
| `GET /computer/status` | Capability, monitors, and `active_run_id` |
| `POST /computer/stop` | Stop whatever is running |
| `POST /computer/runs` | Start (`409` when the desktop is busy or the model does not fit) |
| `GET /computer/runs/{id}`, `/frame`, `/events` | State, newest screenshot, event stream |
| `POST /computer/runs/{id}/pause`, `/resume`, `/stop`, `/continue`, `/decisions` | Control one run |

## Tests

`tests/test_computer_use.py` and `tests/test_computer_use_driver.py` run anywhere with a mock desktop. `tests/test_computer_use_windows.py` drives the real input code against a real window; CI runs it on `windows-latest`. `tests/test_computer_mac.py` checks the Mac rules anywhere, and `tests/test_computer_use_mac.py` drives a real window on a Mac; CI runs it on `macos-latest`.

## Measured models (2026-12-22, local Ollama, practice window)

| Model | Squares hit | In Live Auto |
|---|---|---|
| `qwen3.6:35b-a3b-nvfp4` | 32 of 32, at most 14 px from the center | Routine clicks run by themselves |
| `qwen3.5:9b-nvfp4` | 1 of 16, up to 214 px from the center | Asks before every click |

Both finished a real three-step note task on a drawn desktop, with every click on the right control. The 9B model reads labelled buttons much better than plain squares, but one bad miss is enough to ask first.
