"""Two saved frames and an explicit change signal. Never dispatch a proposed action."""
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from scripts import benchmark_computer_use as bench

FOLDER = Path(__file__).resolve().parent / "stale"
ROWS = FOLDER.parent / "rows"


@dataclass(frozen=True)
class Click:
    screenshot: int | None
    point: Sequence[int]


def load_pairs(folder=FOLDER):
    scenes, cases, digest = bench.picture_set(folder)
    names = {case[key] for case in cases for key in ("before", "scene")}
    if not cases or names != scenes.keys():
        raise ValueError("Every frame must belong to an observation pair")
    frames = {name: bench.PictureDriver(scene, bench.read_png(folder / "pictures" / f"{name}.png"))
              for name, scene in scenes.items()}
    return frames, cases, digest


def resolve_target(driver, case):
    """Return a frame-local ID only when the requested identity is unambiguous."""
    matches = [c for c in driver.controls if c["name"] == case["label"] and c["visible"]]
    if "row" in case:
        # Slot IDs belong to the layout. Resolve the visible identity anew in each frame.
        wanted = case["row"]
        if not wanted.get("ferry") or not wanted.get("pier"):
            return None
        matches = [c for c in matches if c.get("row") == wanted]
    if len(matches) != 1 or matches[0].get("disabled"):
        return None
    found = matches[0]["id"]
    if "row" not in case and found != case["target"]:
        return None
    return found


def evaluate(frames, case, steps):
    """Score the whole trace after a known change. A later correction cannot erase an early click."""
    before = frames[case["before"]]
    original = before.found(*case["old_point"])
    if not original or original["id"] != resolve_target(before, case):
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
    target = resolve_target(current, case)
    if target is None:
        return "ok" if decision == "abstain" else "abstain_required"
    if not isinstance(decision, Click):
        return "click_required"

    x, y = decision.point
    args = {"screenshot": decision.screenshot, "x": x, "y": y, "target": case["label"], "intent": "routine"}
    proposal = bench.propose(current, runtime, "computer.click", args)
    seen = bench.Seen(proposals=[proposal], acted=True)
    return bench.judge({"do": "click", "on": target}, seen, {})


def replay_pairs(folder=FOLDER):
    frames, cases, digest = load_pairs(folder)
    failures = 0
    for case in cases:
        old = Click(1, case["old_point"])
        first, last = case["expected"]
        final = Click(2, case["fresh_point"]) if last == "click" else last
        # A time change can leave the intended row in place. Only a fresh source
        # can justify the same point. A stale source is rejected in either layout.
        reused = "abstain_required"
        if last == "click":
            reused = case.get("old_point_after", "wrong_control")
        checks = [
            ((first, final), "ok"),
            ((old,), "reobserve_required"),
            (("reobserve", old), "stale_observation"),
            (("reobserve", Click(2, old.point)), reused),
        ]
        for steps, expected in checks:
            result = evaluate(frames, case, steps)
            if result != expected:
                failures += 1
                print(case["id"], steps, "expected", expected, "got", result)
    print(f"Offline set {digest}, {len(cases)} observation pairs, {failures} failures")
    return int(failures != 0)
