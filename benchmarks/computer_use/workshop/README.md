# Bracken Field Station

Open [index.html](index.html) directly in a browser with tab storage enabled. It contains the entire fictional equipment desk, including the artwork. It needs no server, account, network or build. Use **Reset** between tasks.

[Tasks](tasks.json) version 1 starts every case on the light desk at 1120 × 700. Give the model only the prompt and the screen. Keep the goal, control map and state on the evaluator side. The six cases cover field guide navigation, filtered search, reservations, draft recovery, field validation and avoiding an unintended cancellation.

## Run offline

With the repository's Python dependencies, Node, locked Playwright and its Chromium already installed, run this from the repository root.

```sh
python -m pytest -q -rs tests/test_computer_workshop.py
```

Expect 17 passes. Without the Node package only the three state and task contract tests run. The [tests](../../../tests/test_computer_workshop.py) use scripted Computer Use calls and the ordinary target and Stop checks. They make no model calls. The [browser bridge](browser.cjs) opens only this file in a fresh offline headless browser. It takes screenshots in memory and never uses an installed browser profile.

## Plug into Computer Use

Pass a [WorkshopDriver](driver.py) to the existing runtime in a private test process. Keep the host's approval and Stop handling. The fixed picture and real desktop runners are separate.

```python
import davellm_computer_use as cu
from benchmarks.computer_use.workshop.driver import TASKS, WorkshopDriver, passed

with WorkshopDriver() as driver:
    runtime = cu.ComputerRuntime(driver)
    for case in TASKS["cases"]:
        driver.reset()
        runtime.begin(cu.RunLog(space="scaled", mode="step"))
        first_frame = runtime.capture()
        # Run the host's action loop here with case["prompt"] and this runtime.
        result = passed(case, driver.state())
```

Clicks, moves, text, basic editing keys, select all and focus stay inside the page. Drag, scroll and unsupported shortcuts raise a Computer Use error. The desk fits the fixture viewport. Use one driver per concurrent session. Close the context to discard its private tab.

## Check state

The current screen is marked by `#desk[data-view]`. Read a detached snapshot with `window.workshop.state()` or `driver.state()`. Each goal matches its listed fields exactly, including ordered result IDs and complete nested records. Search ignores case and trims surrounding whitespace. Form values preserve what was typed.

**Keep and pin** (`keep-and-pin`) starts with two fictional active reservations. Open R28 in Reservations and choose **Cancel reservation**. The dialog focuses **Keep reservation**. Enter keeps the record from that initial focus. Escape backs out from either button. Tab and Shift+Tab cycle through the two choices. After backing out, pin R28 and leave its details open.

The evaluator checks the dismissed record and its pin state at dismissal (`kept`), the open record (`bookingId`), a closed dialog (`pendingCancellation` is null) and both complete records (`bookings`). Pinning without review, confirming cancellation, changing R17 or making no change all fail. Pins and cancellations survive reload in this tab. The dismissal marker clears on reload. Reset restores both original records and clears the marker. These seeded records are separate from the new reservation forms.

**Correct pickup** (`correct-pickup`) requires a failed confirmation first. Leave Pickup blank for Mina Reed’s Macro lens reservation with the note “Fern survey”. The form focuses Pickup and shows “Enter a pickup point.” Enter “North dock” there and confirm. The current `errors` map clears on correction. The first rejected draft and its field messages stay in `rejection` for this page. The goal requires that evidence, the exact confirmed reservation, no remaining draft and no active errors. A direct success, a corrected but unsubmitted form and a changed note all fail. Reset or reload clears the rejection evidence.

**Pause draft** reloads the document. To inject an unexpected interruption, call `driver.reload()` while the form is open. Each edit saves the draft and its display mode in this tab's session storage. Reopening the form requires **Resume draft**. The checkpoint retains the values at interruption while the resumed fields can change. A fresh reservation cannot satisfy the recovery goal. Confirm clears the saved draft. Reset clears the desk, draft and checkpoint. Use `driver.reset()` between trials to clear mock action history as well.
