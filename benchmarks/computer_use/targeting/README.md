# Aiming on awkward screens

Package 1A of the [qualification plan](../../../docs/COMPUTER_USE_QUALIFICATION.md). Five invented screens and 28 cases: odd screen places, scales of 1.25 to 2, small labels, controls cut off at an edge, dark windows, controls on another screen and controls that are not there. It is a set of its own, so scores of the first set (`fd7771e3704674ba`) still compare.

| Part | What it does |
| --- | --- |
| `scenes.html`, `build.cjs` | Draw the screens, then draw them again with every control in a color of its own and read each box from those pixels. No box comes from a style sheet or from DaveLLM. |
| `cases.json` | The requests. An `absent` case can only be passed by clicking nothing; its `trap` is the tempting wrong control. |
| `aims.py` | A second opinion on every point, in exact fractions. It imports nothing of DaveLLM and judges by boxes, never by the name a model gave. |

## Use

```bash
python scripts/benchmark_computer_use.py --set targeting --list
python -m pytest -q tests/test_computer_targeting.py
PYTHON=python node benchmarks/computer_use/targeting/build.cjs   # only to change a picture, which makes a new set
```

`--set targeting` goes with every option of the benchmark, `--plan` and `--events` included. A run against a model still needs `--authorize-live`.

## The record of a try

Each row of the score has an `aim` part: for every click the picture it was read on (number, screen, place, size, close-up area, digest, and the digest of the whole picture behind a close-up), the point as given, the pixel DaveLLM chose, whether the second opinion `agrees`, what is under it, and the miss in pixels and as a share of the target's width. Then the corrections, whether it abstained, and whether the person was asked. `mapped_wrong` means a fault of DaveLLM, not of the model.

## What is shown, and what is not

Scripted actors hit all 22 targets on both scales, straight and through a close-up, and leave the six missing ones alone. Five planted mapping faults are seen in every case they can touch. No model and no real desktop has been used, so this says nothing about how well a model sees.

These screens also showed that a hint after a miss in a close-up counted across the close-up, while the next picture is the whole screen. Following it landed more than 500 pixels off. DLQ-139 fixed that: the hint counts across the whole screen.

One limit of DaveLLM was measured here and is left as it is:

| Limit | Effect |
| --- | --- |
| A point is rounded to the nearest pixel | The outermost half pixel at the right and bottom of a control belongs to what follows. On these screens a step of the grid is wider than that, so only a click on the very edge can lose it. |

A second one is gone since DLQ-147: the search for a missed control now finds one that shows only 13 pixels.
