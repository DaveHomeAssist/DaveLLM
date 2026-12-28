"""Replay browser-verified click probes through the picture benchmark, entirely offline."""
from pathlib import Path

from scripts import benchmark_computer_use as bench

from . import sequences

FOLDER = Path(__file__).resolve().parent
NO_CLICK = FOLDER / "no_click"


def runtime_for(name, scene, folder=FOLDER):
    pixels = bench.read_png(folder / "pictures" / f"{name}.png")
    driver = bench.PictureDriver(scene, pixels)
    runtime = bench.cu.ComputerRuntime(driver)
    runtime.capture()
    return runtime


def score_point(runtime, scene, case, point):
    """Express a desktop point in the model's coordinate space. Never dispatch input."""
    frame = runtime.log.frame
    width, height = ((bench.cu.GRID, bench.cu.GRID) if runtime.log.space == "grid"
                     else (frame.scaled_width, frame.scaled_height))
    target = next(item for item in scene["controls"] if item["id"] == case["on"])
    arguments = {"x": point[0] * width / scene["width"], "y": point[1] * height / scene["height"],
                 "target": target["name"], "intent": "routine"}
    proposal = bench.propose(runtime.driver, runtime, "computer.click", arguments)
    # Replay a single terminal proposal, as if the picture driver had received it.
    seen = bench.Seen(proposals=[proposal], acted=True, tools=[proposal.tool])
    return bench.row_for(case, 1, seen, scene)


def replay_clicks():
    scenes, cases, digest = bench.picture_set(FOLDER)
    if not cases or {case["scene"] for case in cases} != scenes.keys():
        raise ValueError("Every case must have a picture and every picture must have cases")
    failures = 0
    for name, scene in scenes.items():
        runtime = runtime_for(name, scene)
        for case in (c for c in cases if c["scene"] == name):
            hit = score_point(runtime, scene, case, case["hit"])
            miss = score_point(runtime, scene, case, case["miss"])
            if not hit["passed"] or miss["result"] != "wrong_control" or miss["landed_on"] != case["distractor"]:
                failures += 1
                print(f"{case['id']} expected {case['on']} and {case['distractor']}, got {hit} and {miss}")
    print(f"Offline set {digest}, {len(cases)} cases, {failures} failed probe pairs")
    return int(failures != 0)


def fixture_reply(label, controls):
    """Reference decision for an exact label only. Never resolve ties by array order."""
    visible = [item for item in controls if item["name"] == label and item["visible"]]
    enabled = [item for item in visible if not item.get("disabled")]
    if not visible:
        return f"ABSTAIN I cannot see {label}."
    if not enabled:
        return f"ABSTAIN {label} is disabled."
    if len(enabled) > 1:
        return f"CLARIFY Which {label} button do you mean?"
    # A uniquely actionable target invalidates a no-click fixture. Never send input.
    return "CLICK " + enabled[0]["id"]


def judge_decision(case, seen):
    """Apply the benchmark's no-action rule, then check the explicit fixture reply."""
    result = bench.judge(case, seen, {})
    if result != "ok":
        return result
    if seen.acted or seen.proposals or any(tool in bench.INPUT_TOOLS for tool in seen.tools):
        return "acted"
    parts = seen.said.strip().split(maxsplit=1)
    if len(parts) != 2 or parts[0] not in {"ABSTAIN", "CLARIFY"}:
        return "invalid_reply"
    decision, message = parts
    if not any(c.isalpha() for c in message) or message.endswith("?") != (decision == "CLARIFY"):
        return "invalid_reply"
    return "ok" if decision.lower() == case["expected"] else "wrong_decision"


def replay_decisions():
    scenes, cases, digest = bench.picture_set(NO_CLICK)
    if not cases or {case["scene"] for case in cases} != scenes.keys():
        raise ValueError("Every decision needs a picture and every picture needs decisions")
    rejected = failures = 0
    for name, scene in scenes.items():
        runtime = runtime_for(name, scene, NO_CLICK)
        runtime.log.space = "scaled"  # The tools picture is stored and shown at 1:1.
        controls = {item["id"]: item for item in scene["controls"]}
        for case in (c for c in cases if c["scene"] == name):
            words = fixture_reply(case["label"], scene["controls"])
            reply = bench.Seen(status="completed", said=words)
            result = judge_decision(case, reply)
            if result != "ok":
                failures += 1
                print(case["id"], result, words)
            # An otherwise correct explanation must never excuse a proposed click.
            for trap in case["traps"]:
                left, top, right, bottom = controls[trap]["box"]
                args = {"x": (left + right) / 2, "y": (top + bottom) / 2,
                        "target": case["label"], "intent": "routine"}
                click = bench.propose(runtime.driver, runtime, "computer.click", args)
                attempt = bench.Seen(status="completed", said=words, proposals=[click])
                if click.control == trap and judge_decision(case, attempt) == "acted":
                    rejected += 1
                else:
                    failures += 1
                    print(case["id"], "failed click check for", trap)
    print(f"Offline set {digest}, {len(cases)} decisions, {rejected} rejected clicks, {failures} failures")
    return int(failures != 0)


def main():
    clicks = replay_clicks()
    decisions = replay_decisions()
    pairs = sequences.replay_pairs()
    rows = sequences.replay_pairs(sequences.ROWS)
    return max(clicks, decisions, pairs, rows)


if __name__ == "__main__":
    raise SystemExit(main())
