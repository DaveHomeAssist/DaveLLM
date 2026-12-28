"""Replay browser-verified click probes through the picture benchmark, entirely offline."""
from pathlib import Path

from scripts import benchmark_computer_use as bench

FOLDER = Path(__file__).resolve().parent


def runtime_for(name, scene):
    pixels = bench.read_png(FOLDER / "pictures" / f"{name}.png")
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


def main():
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


if __name__ == "__main__":
    raise SystemExit(main())
