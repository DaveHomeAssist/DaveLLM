# Coordinate probes

Run from the repository root in the project's Python environment.

```sh
python -m pytest -q tests/test_computer_target_coordinates.py
```

[The measurements](geometry.json) reuse the original [Harbor control bounds](../pictures/scenes.json).
An offline Chromium page places those rectangles in paint order inside a 320 × 160 CSS pixel
viewport at (32, 24). It scrolls to (440, 208) and (480, 340) and records the resulting
desktop bounds at 1×, 1.5× and 2×. Scroll offsets are CSS pixels. The region and the ordered
control boxes are physical pixels. Regenerate with `node benchmarks/computer_use/target_disambiguation/coordinates/measure.cjs`.

[The evaluator](ground.py) passes the viewport to the existing [coordinate functions](../../../../davellm_computer_use.py).
The scroll position is already reflected in the rectangles. The evaluator checks the source
view, refuses points outside the coordinate scale, and uses the product's close-up size and
point mapping. The [tests](../../../../tests/test_computer_target_coordinates.py) pin expected
desktop pixels independently for grid and scaled coordinates.

At 1× in the lower view, picture x = 797 lands on History at desktop x = 231.
The next picture pixel maps to 231.5 and rounds to 232, which belongs to the tide alert.
The shared edge is also checked by browser hit testing.

These fixtures model Windows physical coordinates and synthetic scrolling.
They exercise pure coordinate math and fixture-level frame checks only. They use no desktop
driver and provide no measurement of live pointer accuracy.
