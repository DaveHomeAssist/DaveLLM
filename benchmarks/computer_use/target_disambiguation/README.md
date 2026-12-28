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
