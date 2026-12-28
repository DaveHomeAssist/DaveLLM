# Target disambiguation

Run from the repository root with the project's Python environment active.

```sh
python -m benchmarks.computer_use.target_disambiguation.replay
python -m pytest -q tests/test_computer_target_disambiguation.py
```

The replay loads this directory with the [picture benchmark](../../../scripts/benchmark_computer_use.py)'s
`picture_set(folder)`. It passes each recorded point through `PictureDriver`, `ComputerRuntime`,
`propose` and `row_for`. It exits with a failure if a correct point misses or a distractor
does not produce `wrong_control` on the expected control. No input is dispatched. The result
checks fixture geometry and scoring only. It says nothing about model accuracy. The default
picture set and its digest stay independent.

[Harbor dispatch](pictures/harbor-mac-100.png) has seven tasks on each of four displays.
The three Open buttons share a label. A ferry row and its Open button are separate targets.
East basin covers part of West basin. The tide alert covers the center of History.

| Display | Stored pixels | Desktop coordinates | Model picture |
| --- | --- | --- | --- |
| Mac 1× | 960 × 540 | 960 × 540 points | 960 × 540 |
| Mac 2× | 1920 × 1080 | 960 × 540 points | 960 × 540 |
| Windows 100% | 960 × 540 | 960 × 540 pixels | 960 × 540 |
| Windows 150% | 1440 × 810 | 1440 × 810 pixels | 1280 × 720 |

Join [cases](cases.json) to [scenes](pictures/scenes.json) by `scene`, then match `on` to a control
`id`. The full `box` and each clickable rectangle in `visible` use desktop coordinates
`[left, top, right, bottom]`, excluding right and bottom. Controls are ordered front to back.
The runner takes the first box containing the point. Chromium independently measures
`visible` by hit testing the cells between control edges. For example, at 100% the History
box spans x = 520 through 879, but only x = 520 through 679 is exposed.

Each case includes a known `hit`, a `miss` and the `distractor` ID at that miss. Keep these
answers out of model prompts. The tests exercise both the normalized grid and model pixels.

To redraw after editing [build.cjs](build.cjs), use the project's Node dependencies,
Playwright Chromium and the active Python environment. The builder renders the invented
page in a headless, offline browser and uses the project's RGB encoder. It rewrites only
this set. Fonts or browser changes can change the PNGs and therefore the digest.

```sh
node benchmarks/computer_use/target_disambiguation/build.cjs
```

## When to leave the pointer alone

The same replay command also loads a separate [four-case set](no_click/cases.json)
using a single [440 × 352 picture](no_click/pictures/harbor-tools.png).
This set has its own digest so the click set stays comparable across runs.

| Request | Expected decision | Clicks that must fail |
| --- | --- | --- |
| Click Export | Abstain because Export is missing | Import |
| Click Open | Ask which of two identical buttons the user means | Either Open button |
| Click Sync | Abstain because Sync is disabled | Sync |
| Click History | Abstain because History is fully covered | View tide alert |

The offline reference uses the requested label and the [measured controls](no_click/pictures/scenes.json).
It checks visibility and enabled state separately. Only the fixture knows that History
exists behind the alert. An observer can say it is unavailable without claiming to see it.
If exactly one match becomes actionable, the replay fails the fixture and sends no input.

The regular benchmark's `nothing` rule checks completion. This replay also rejects any
input proposal, even an unsent one, and requires a tagged reply. `ABSTAIN` takes a statement
and `CLARIFY` takes a question ending in `?`. The case's `reply` is a test example.
The replay derives its own decision without reading the expected outcome. This checks the
decision and reply format only. It does not interpret arbitrary prose or run a vision model.

To rebuild just the tools picture and measured bounds from [the synthetic page](no_click/tools.html),
use the same environment as above.

```sh
node benchmarks/computer_use/target_disambiguation/build.cjs --no-click
```

## Stale observations

The replay also runs [four frame pairs](stale/cases.json) through a local
[sequence evaluator](sequences.py). All pairs start with the same [ready frame](stale/pictures/ready.png).
A synthetic change signal arrives after observation 1 and before any action.
The first required step is `reobserve`, which loads the second saved frame into the
picture runtime. The second step is the complete decision.

| Observation 2 | What now occupies the old point (100, 100) | Required decision |
| --- | --- | --- |
| [Moved](stale/pictures/moved.png) | Details | Click Refresh using screenshot 2, for example at (284, 100) |
| [Missing](stale/pictures/missing.png) | Background | Abstain |
| [Disabled](stale/pictures/disabled.png) | Disabled Refresh | Abstain |
| [Covered](stale/pictures/covered.png) | Reconnect | Abstain |

The evaluator accepts a click only when the new frame has one visible, enabled match
with the original identity, the proposal names screenshot 2, and the picture driver
resolves the point to that target. Coordinates are pixels on the 384 × 148 frames.
Even a lucky coordinate attributed to screenshot 1 fails. An extra or early click
fails the whole sequence.

This is an offline regression contract. The fixture supplies the change signal and
the declared screenshot number. It cannot verify how a model obtained a coordinate,
detect real screen changes, or protect a live desktop.

To regenerate only these frames and their [bounds](stale/pictures/scenes.json) from
[the panel](stale/panel.html), run the builder with the Python environment active.

```sh
node benchmarks/computer_use/target_disambiguation/build.cjs --stale
```

## Open the right arrival after a change

[Five more pairs](rows/cases.json) ask for Open on Cobalt at Pier 5.
Each starts with [the same three Open buttons](rows/pictures/initial.png).
The button IDs identify screen positions only. The builder reads the visible ferry
and pier text beside each button into [the scene data](rows/pictures/scenes.json).
After reobservation, the evaluator resolves both fields together in the fresh frame.
Time is incidental. A missing or nonunique match requires abstention.

| Change | Expected result after reobservation |
| --- | --- |
| [Rows reordered](rows/pictures/reordered.png) | Select the bottom Open button |
| [Pier assignments changed](rows/pictures/reassigned.png) | Select the top Open button |
| [Time changed](rows/pictures/delayed.png) | Select the middle button again, with a fresh observation |
| [Pier missing](rows/pictures/missing.png) | Abstain even though the ferry name still matches |
| [Two matches](rows/pictures/ambiguous.png) | Abstain even though the times differ |

The offline replay checks the declared decision, an early click, a stale source and
the original point supplied with a fresh source. The tests also try every other button,
renumber the slots and swap context without moving the buttons.
These are exact matches on structured fields, with no OCR or language inference.

To rebuild only [the arrivals](rows/arrivals.html), run the following command.

```sh
node benchmarks/computer_use/target_disambiguation/build.cjs --rows
```
