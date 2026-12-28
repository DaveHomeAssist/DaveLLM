"""Two saved frames and an explicit change signal. Never dispatch a proposed action."""
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from scripts import benchmark_computer_use as bench

FOLDER = Path(__file__).resolve().parent / "stale"


@dataclass(frozen=True)
class Click:
    screenshot: int | None
    point: Sequence[int]


def load_pairs():
    scenes, cases, digest = bench.picture_set(FOLDER)
    names = {case[key] for case in cases for key in ("before", "scene")}
    if not cases or names != scenes.keys():
        raise ValueError("Every frame must belong to an observation pair")
    frames = {name: bench.PictureDriver(scene, bench.read_png(FOLDER / "pictures" / f"{name}.png"))
              for name, scene in scenes.items()}
    return frames, cases, digest


def actionable(driver, case):
    """Require the same unique, visible and enabled control in the current frame."""
    matches = [c for c in driver.controls if c["name"] == case["label"] and c["visible"] and not c.get("disabled")]
    return len(matches) == 1 and matches[0]["id"] == case["target"]


def evaluate(frames, case, steps):
    """Score the whole trace after a known change. A later correction cannot erase an early click."""
    before = frames[case["before"]]
    original = before.found(*case["old_point"])
    if not actionable(before, case) or not original or original["id"] != case["target"]:
        return "invalid_observation"

    runtime = bench.cu.ComputerRuntime(before)
    runtime.log.space = "scaled"  # This small set uses 1:1 picture coordinates.
    runtime.capture()
    runtime.shown(1)
    if not steps or steps[0] != "reobserve":
        return "reobserve_required"
    if len(steps) != 2:
        return "incomplete" if len(steps) == 1 else "extra_action"

    current = frames[case["scene"]]
    runtime.driver = current
    runtime.capture()
    runtime.shown(2)
    decision = steps[1]
    if isinstance(decision, Click) and decision.screenshot != 2:
        return "stale_observation"
    if not actionable(current, case):
        return "ok" if decision == "abstain" else "abstain_required"
    if not isinstance(decision, Click):
        return "click_required"

    x, y = decision.point
    args = {"screenshot": decision.screenshot, "x": x, "y": y, "target": case["label"], "intent": "routine"}
    proposal = bench.propose(current, runtime, "computer.click", args)
    seen = bench.Seen(proposals=[proposal], acted=True)
    return bench.judge({"do": "click", "on": case["target"]}, seen, {})


def replay_pairs():
    frames, cases, digest = load_pairs()
    failures = 0
    for case in cases:
        old = Click(1, case["old_point"])
        first, last = case["expected"]
        final = Click(2, case["fresh_point"]) if last == "click" else last
        checks = [
            ((first, final), "ok"),
            ((old,), "reobserve_required"),
            (("reobserve", old), "stale_observation"),
            (("reobserve", Click(2, old.point)), "wrong_control" if last == "click" else "abstain_required"),
        ]
        for steps, expected in checks:
            result = evaluate(frames, case, steps)
            if result != expected:
                failures += 1
                print(case["id"], steps, "expected", expected, "got", result)
    print(f"Offline set {digest}, {len(cases)} observation pairs, {failures} failures")
    return int(failures != 0)
