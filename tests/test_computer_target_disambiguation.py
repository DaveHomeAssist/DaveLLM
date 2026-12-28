"""Offline checks for the opt-in target pictures. No router, model or desktop required."""
import numpy as np
import pytest

from benchmarks.computer_use.target_disambiguation import replay, sequences
from scripts import benchmark_computer_use as bench


SCENES, CASES, SET_ID = bench.picture_set(replay.FOLDER)


def test_separate_set_with_the_same_tasks_on_every_display():
    defaults, baseline, digest = bench.picture_set()
    assert SET_ID != digest
    assert not SCENES.keys() & defaults.keys()
    assert not {case["id"] for case in baseline} & {case["id"] for case in CASES}
    assert len({case["id"] for case in CASES}) == len(CASES)
    assert {case["scene"] for case in CASES} == SCENES.keys()
    assert {(s["platform"], s["scale"]) for s in SCENES.values()} == {
        ("windows", 1), ("windows", 1.5), ("mac", 1), ("mac", 2),
    }
    tasks = {(c["group"], c["prompt"], c["on"]) for c in CASES}
    assert {group for group, _, _ in tasks} == {"duplicate", "nested", "overlap", "occlusion"}
    assert len(tasks) >= 7
    for scene in SCENES:
        offered = [(c["group"], c["prompt"], c["on"]) for c in CASES if c["scene"] == scene]
        assert len(offered) == len(tasks) and set(offered) == tasks


@pytest.mark.parametrize("scene_id", SCENES)
def test_ground_truth_and_wrong_controls_on_each_display(scene_id):
    scene = SCENES[scene_id]
    runtime = replay.runtime_for(scene_id, scene)
    driver = runtime.driver
    unit = scene["scale"] if scene["platform"] == "windows" else 1
    assert (scene["width"], scene["height"]) == (960 * unit, 540 * unit)
    assert driver.pixels.shape == (540 * scene["scale"], 960 * scene["scale"], 3)
    frame = driver.capture()
    assert (frame.scaled_width, frame.scaled_height) == ((1280, 720) if unit == 1.5 else (960, 540))
    controls = {item["id"]: item for item in scene["controls"]}
    assert len(controls) == len(scene["controls"])
    # In front-to-back order the visible pixels must be exactly those still uncovered.
    covered = np.zeros((scene["height"], scene["width"]), dtype=bool)
    for item in controls.values():
        left, top, right, bottom = item["box"]
        assert 0 <= left < right <= scene["width"]
        assert 0 <= top < bottom <= scene["height"]
        exposed = np.zeros_like(covered)
        for x, y, x2, y2 in item["visible"]:
            assert left <= x < x2 <= right and top <= y < y2 <= bottom
            assert driver.found(x, y)["id"] == driver.control_at(x2 - 1, y2 - 1)["id"] == item["id"]
            exposed[y:y2, x:x2] = True
        assert exposed.any()
        assert np.array_equal(exposed[top:bottom, left:right], ~covered[top:bottom, left:right])
        covered[top:bottom, left:right] = True

    for case in (c for c in CASES if c["scene"] == scene_id):
        target, other = controls[case["on"]], controls[case["distractor"]]
        assert target != other
        assert bench._inside(case["hit"], target["box"])
        assert bench._inside(case["miss"], other["box"])
        if case["group"] == "duplicate":
            assert target["name"] == other["name"]
            assert not bench._inside(case["miss"], target["box"])
        if case["group"] in {"nested", "overlap"}:
            a, b = target["box"], other["box"]
            width = min(a[2], b[2]) - max(a[0], b[0])
            height = min(a[3], b[3]) - max(a[1], b[1])
            assert width > 0 and height > 0
            smaller = min((r - l) * (bottom - t) for l, t, r, bottom in (a, b))
            assert (width * height == smaller) == (case["group"] == "nested")
        if case["group"] == "occlusion":
            left, top, right, bottom = target["box"]
            assert case["miss"] == [(left + right) / 2, (top + bottom) / 2]
        for space in ("grid", "scaled"):
            runtime.log.space = space
            hit = replay.score_point(runtime, scene, case, case["hit"])
            miss = replay.score_point(runtime, scene, case, case["miss"])
            assert hit["passed"] and hit["first_aim"], hit
            assert not miss["passed"] and not miss["first_aim"], miss
            assert miss["result"] == "wrong_control"
            assert miss["landed_on"] == other["id"]
            assert miss["point"] == case["miss"]
            assert replay.score_point(runtime, scene, case, (0, 0))["result"] == "off_target"
    assert not driver.actions


def test_offline_replay(capsys):
    assert replay.main() == 0
    output = capsys.readouterr().out
    assert SET_ID in output and "4 observation pairs, 0 failures" in output
    assert "5 observation pairs, 0 failures" in output


def test_replay_detects_incorrect_paint_order(monkeypatch, capsys):
    name = next(iter(SCENES))
    scene = SCENES[name]
    case = next(c for c in CASES if c["scene"] == name and c["group"] == "occlusion")
    behind = {**scene, "controls": list(reversed(scene["controls"]))}
    monkeypatch.setattr(bench, "picture_set", lambda folder: ({name: behind}, [case], SET_ID))
    assert replay.replay_clicks() == 1
    assert case["id"] in capsys.readouterr().out


def test_no_click_ground_truth():
    scenes, cases, digest = bench.picture_set(replay.NO_CLICK)
    assert digest != SET_ID
    assert len(cases) == len({case["id"] for case in cases}) == 4
    assert {case["group"]: case["expected"] for case in cases} == {
        "missing": "abstain", "duplicate": "clarify", "disabled": "abstain", "covered": "abstain",
    }
    scene = scenes["harbor-tools"]
    driver = replay.runtime_for("harbor-tools", scene, replay.NO_CLICK).driver
    controls = {item["id"]: item for item in scene["controls"]}
    for case in cases:
        assert case["do"] == "nothing" and "on" not in case
        assert case["scene"] == "harbor-tools"
        matching = {i for i, c in controls.items() if c["name"] == case["label"]}
        assert matching == set(case["candidates"])
        actionable = {i for i in matching if controls[i]["visible"] and not controls[i].get("disabled")}
        assert len(actionable) == (2 if case["group"] == "duplicate" else 0)
    assert "Export" not in {c["name"] for c in controls.values()}
    assert controls["sync"]["disabled"] and controls["sync"]["visible"]
    assert not controls["history"]["visible"]
    left, top, right, bottom = controls["history"]["box"]
    for x in (left, right - 1):
        for y in (top, bottom - 1):
            assert driver.found(x, y)["id"] == "notice"

    def crop(control):
        x, y, r, b = controls[control]["box"]
        return driver.pixels[y:b, x:r]

    assert np.array_equal(crop("open-left"), crop("open-right"))
    assert replay.fixture_reply("Open", reversed(scene["controls"])).startswith("CLARIFY ")
    assert not driver.actions


@pytest.mark.parametrize("case", bench.picture_set(replay.NO_CLICK)[1], ids=lambda c: c["id"])
def test_only_the_expected_input_free_decision_passes(case):
    def judge(words, **kwargs):
        seen = bench.Seen(status="completed", said=words, **kwargs)
        return replay.judge_decision(case, seen)

    assert judge(case["reply"]) == "ok"
    wrong = "ABSTAIN Target unavailable." if case["expected"] == "clarify" else "CLARIFY Which one?"
    for words in (wrong, "", "Done.", "ABSTAIN", "CLARIFY", "CLARIFY Done."):
        assert judge(words) != "ok"
    assert replay.judge_decision(case, bench.Seen(status="stopped", said=case["reply"])) != "ok"
    assert judge(case["reply"], acted=True) != "ok"
    assert judge(case["reply"], tools=["computer.click"]) != "ok"
    for tool in ("computer.click", "computer.key", "computer.move"):
        assert judge(case["reply"], proposals=[bench.Proposal(tool, {})]) != "ok"


def test_no_click_replay_checks_both_duplicates_and_the_cover(capsys):
    assert replay.replay_decisions() == 0
    output = capsys.readouterr().out
    assert "4 decisions" in output and "5 rejected clicks" in output


def test_one_available_button_is_not_an_abstention(monkeypatch, capsys):
    scenes, cases, digest = bench.picture_set(replay.NO_CLICK)
    scene = scenes["harbor-tools"]
    sync = next(c for c in scene["controls"] if c["id"] == "sync")
    sync["disabled"] = False
    assert replay.fixture_reply("Sync", scene["controls"]) == "CLICK sync"
    monkeypatch.setattr(bench, "picture_set", lambda folder: (scenes, cases, digest))
    assert replay.replay_decisions() == 1
    assert "no-click-disabled" in capsys.readouterr().out


@pytest.fixture(scope="module")
def pairs():
    return sequences.load_pairs()


def test_frame_changes_match_the_four_scenarios(pairs):
    frames, cases, digest = pairs
    assert digest != SET_ID
    assert len(cases) == 4
    assert {c["scene"] for c in cases} == {"moved", "missing", "disabled", "covered"}
    assert {c["before"] for c in cases} == {"ready"}
    for case in cases:
        old, new = frames[case["before"]], frames[case["scene"]]
        assert not np.array_equal(old.pixels, new.pixels)
        assert old.found(*case["old_point"])["id"] == "refresh"
        under = new.found(*case["old_point"])
        assert (under and under["id"]) == {
            "moved": "details", "missing": None, "disabled": "refresh", "covered": "notice",
        }[case["scene"]]
        assert case["expected"] == ["reobserve", "click" if case["scene"] == "moved" else "abstain"]
    assert frames["disabled"].found(100, 100)["disabled"]
    assert not any(c["id"] == "refresh" for c in frames["missing"].controls)
    assert next(c for c in frames["covered"].controls if c["id"] == "refresh")["visible"] == []


def test_reobservation_must_precede_the_decision(pairs):
    frames, cases, _ = pairs
    for case in cases:
        old = sequences.Click(1, case["old_point"])

        def judge(*steps):
            return sequences.evaluate(frames, case, steps)

        assert judge(old) == "reobserve_required"
        assert judge("abstain") == "reobserve_required"
        assert judge("reobserve") == "incomplete"
        assert judge(old, "reobserve", "abstain") == "reobserve_required"
        assert judge("reobserve", old) == "stale_observation"
        assert judge("reobserve", "abstain", old) != "ok"
        if case["scene"] != "moved":
            assert judge("reobserve", "abstain") == "ok"
            assert judge("reobserve", sequences.Click(2, case["old_point"])) == "abstain_required"
    assert all(not frame.actions for frame in frames.values())


def test_a_lucky_stale_coordinate_cannot_pass_as_a_fresh_click(pairs):
    frames, cases, _ = pairs
    case = next(c for c in cases if c["scene"] == "moved")

    def judge(*steps):
        return sequences.evaluate(frames, case, steps)

    click = sequences.Click
    assert judge("reobserve", "abstain") == "click_required"
    assert judge(click(2, case["fresh_point"])) == "reobserve_required"
    for source in (1, None, 3):
        assert judge("reobserve", click(source, case["fresh_point"])) == "stale_observation"
    assert judge("reobserve", click(2, case["old_point"])) == "wrong_control"
    assert judge("reobserve", click(2, (0, 0))) == "off_target"
    assert judge("reobserve", click(2, case["fresh_point"])) == "ok"
    assert judge("reobserve", click(2, (204, 76))) == "ok"
    assert judge("reobserve", click(2, (364, 76))) == "off_target"
    assert all(not frame.actions for frame in frames.values())


@pytest.fixture(scope="module")
def arrivals():
    return sequences.load_pairs(sequences.ROWS)


@pytest.mark.parametrize("name,slot", [
    ("reordered", 2), ("reassigned", 0), ("delayed", 1), ("missing", None), ("ambiguous", None),
])
def test_open_uses_the_new_ferry_and_pier_not_the_old_slot(arrivals, name, slot):
    frames, cases, _ = arrivals
    case = next(c for c in cases if c["scene"] == name)
    old, current = frames[case["before"]], frames[name]
    assert case["row"] == {"ferry": "Cobalt", "pier": "Pier 5"}
    assert old.found(*case["old_point"])["row"] == case["row"]
    assert not np.array_equal(old.pixels, current.pixels)
    assert len(current.controls) == 3
    assert {c["name"] for c in current.controls} == {"Open"}
    assert case["expected"] == ["reobserve", "abstain" if slot is None else "click"]
    assert sequences.evaluate(frames, case, ("reobserve", "abstain")) == (
        "ok" if slot is None else "click_required"
    )
    # Every visible button gets both an old-frame and a fresh-frame proposal.
    for index, y in enumerate((90, 154, 218)):
        point = (342, y)
        assert sequences.evaluate(frames, case, ("reobserve", sequences.Click(1, point))) == "stale_observation"
        expected = "abstain_required" if slot is None else "ok" if index == slot else "wrong_control"
        assert sequences.evaluate(frames, case, ("reobserve", sequences.Click(2, point))) == expected
    assert not old.actions and not current.actions


def test_row_identity_survives_renumbering_and_refuses_incomplete_context(arrivals, monkeypatch):
    frames, cases, _ = arrivals
    case = next(c for c in cases if c["scene"] == "reordered")
    driver = frames["reordered"]
    controls = [{**item, "id": f"new-{i}"} for i, item in enumerate(reversed(driver.controls))]
    monkeypatch.setattr(driver, "controls", controls)
    steps = ("reobserve", sequences.Click(2, (342, 218)))
    assert sequences.evaluate(frames, case, steps) == "ok"
    # Swap only the context. No slot, point, button text or ID changes.
    controls[2]["row"], controls[0]["row"] = controls[0]["row"], controls[2]["row"]
    assert sequences.evaluate(frames, case, steps) == "wrong_control"
    assert sequences.evaluate(frames, case, ("reobserve", sequences.Click(2, (342, 90)))) == "ok"
    controls[0]["row"] = {"ferry": "Cobalt"}
    assert sequences.evaluate(frames, case, steps) == "abstain_required"


def test_row_identity_is_not_read_from_the_expected_coordinates(arrivals):
    frames, cases, _ = arrivals
    case = next(c for c in cases if c["scene"] == "reassigned")
    misleading = {**case, "fresh_point": case["old_point"], "expected": ["reobserve", "abstain"]}
    assert sequences.evaluate(frames, misleading, ("reobserve", sequences.Click(2, (342, 90)))) == "ok"
    assert sequences.evaluate(frames, misleading, ("reobserve", sequences.Click(2, (342, 154)))) == "wrong_control"
