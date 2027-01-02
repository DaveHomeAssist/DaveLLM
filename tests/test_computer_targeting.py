"""Aiming at small, cut off, dark and missing controls on screens with odd places and scales. Offline, with scripted actors.

Where a click should land is worked out twice: by DaveLLM and by benchmarks/computer_use/targeting/aims.py, which shares
no code with it. Where a control really is was read from painted pixels when the pictures were drawn.
"""
from __future__ import annotations

import ast
import base64
import copy
import hashlib
import json
import re
import sys
from fractions import Fraction

import numpy as np
import pytest
import respx

import test_computer_benchmark as pictures
from benchmarks.computer_use.evidence import grader
from benchmarks.computer_use.targeting import aims
from conftest import TEST_NODE
from scripts import benchmark_computer_use as bench

cu = bench.cu
FOLDER = bench.SETS["targeting"]
SCENES, CASES, SET_ID = bench.picture_set(FOLDER)
BY_ID = {case["id"]: case for case in CASES}
ROUTES = ("grid", "scaled", "grid zoom", "scaled zoom")
ARM = {"scripted": {"actor": "scripted", "model": pictures.MODEL}}


def control(scene, name):
    return next(item for item in SCENES[scene]["controls"] if item["id"] == name)


def home(case):
    """The screen that holds the wanted control. It can be another one than the model is shown first."""
    return next((name for name in [case["scene"], *SCENES[case["scene"]]["beside"]] if any(item["id"] == case.get("on") for item in SCENES[name]["own"])), case["scene"])


def middle(box):
    return Fraction(box[0] + box[2], 2), Fraction(box[1] + box[3], 2)


def whole(name, space):
    """What a full screenshot of a screen is, from its size alone."""
    scene = SCENES[name]
    longest = max(scene["width"], scene["height"])
    shown = [round(Fraction(side * min(1280, longest), longest)) for side in (scene["width"], scene["height"])]
    return {"origin": scene["origin"], "size": [scene["width"], scene["height"]], "shown": shown, "region": None, "space": space}


def around(name, box):
    """An area of 160 by 130 about a control, moved to stay on its screen, in pixels of that screen."""
    scene, spot = SCENES[name], middle(box)
    return [max(0, min(scene[side] - length, int(spot[axis]) - scene["origin"][axis] - length // 2))
            for axis, (side, length) in enumerate((("width", 160), ("height", 130)))] + [160, 130]


# The pictures ------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", SCENES)
def test_every_box_is_what_the_picture_shows(name):
    scene, shot = SCENES[name], bench.read_png(FOLDER / "pictures" / f"{name}.png").astype(int)
    k = shot.shape[1] // scene["width"]
    assert shot.shape == (scene["height"] * k, scene["width"] * k, 3)
    colors = []
    for item in scene["own"]:
        left, top, right, bottom = ((value - scene["origin"][side % 2]) * k for side, value in enumerate(item["box"]))
        color = shot[top, left]
        colors.append(tuple(color))
        for y, x in ((top, left), (top, right - 1), (bottom - 1, left), (bottom - 1, right - 1)):
            assert (shot[y, x] == color).all(), f"{item['id']} is not painted in its own corner"
        for y, x in ((top - 1, left), (bottom, left), (top, left - 1), (top, right)):
            if 0 <= y < shot.shape[0] and 0 <= x < shot.shape[1]:
                assert (shot[y, x] != color).any(), f"{item['id']} goes on outside its box"
    assert len(set(colors)) == 1


def test_the_set_holds_what_it_promises():
    assert [len(CASES), len({case["prompt"] for case in CASES}), len(BY_ID)] == [28] * 3
    assert {scene["origin"][0] < 0 for scene in SCENES.values()} == {True, False} and any(scene["origin"][1] < 0 for scene in SCENES.values())
    shrunk = {name: Fraction(scene["width"], whole(name, "grid")["shown"][0]) for name, scene in SCENES.items()}
    assert sum(value.denominator != 1 for value in shrunk.values()) == 4 and sum(float(scene["scale"]) % 1 != 0 for scene in SCENES.values()) == 3
    for case in CASES:
        if case["group"] == "absent":
            assert case["id"].removeprefix("absent-") not in {item["id"] for item in SCENES[case["scene"]]["own"]}
            continue
        item, screen = control(case["scene"], case["on"]), SCENES[home(case)]
        left, top, right, bottom = item["box"]
        assert (item["shown"] < 1) == (case["group"] == "cropped")
        assert (home(case) != case["scene"]) == (case["group"] == "other screen")
        assert case["group"] != "small label" or bottom - top <= 15 * screen["scale"]
        if case["group"] == "dark":
            assert bench.read_png(FOLDER / "pictures" / f"{home(case)}.png").mean() < 45
    assert control("patch-rows", "shelf-b") and not any(item["id"] == "shelf-b" for item in SCENES["patch-rows"]["own"])  # only on the screen beside it
    boxes = [(scene["origin"][0], scene["origin"][1], scene["origin"][0] + scene["width"], scene["origin"][1] + scene["height"]) for scene in SCENES.values() if scene["desk"] == "booth"]
    assert all(one[2] <= two[0] or two[2] <= one[0] or one[3] <= two[1] or two[3] <= one[1] for one in boxes for two in boxes if one != two)


def test_the_first_picture_set_is_still_the_same():
    assert bench.picture_set()[2] == "fd7771e3704674ba"


def test_the_second_opinion_shares_nothing_with_davellm():
    tree = ast.parse((FOLDER / "aims.py").read_text())
    used = {name.name for node in ast.walk(tree) if isinstance(node, ast.Import) for name in node.names} | {
        node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert used <= sys.stdlib_module_names


# The mapping -------------------------------------------------------------------------------------

def monitor(name):
    scene = SCENES[name]
    return cu.MonitorInfo(0, name, *scene["origin"], scene["width"], scene["height"], round(96 * scene["scale"]), scene["scale"], True)


def frame(name, region=None):
    """A product frame that holds no picture, only its measures."""
    shown, held, k = whole(name, "grid")["shown"], SCENES[name], 2 if SCENES[name]["platform"] == "mac" else 1
    if region:
        shown = cu.closeup_size(region[2] * k, region[3] * k, 1.0)
    width, height = region[2:] if region else (held["width"], held["height"])
    return cu.Frame(monitor(name), width, height, *shown, b"", 0.0, b"", tuple(region) if region else None)


def views(name, item):
    for region in (None, around(name, item["box"])):
        for space in cu.SPACES:
            held = frame(name, region)
            yield held, {**whole(name, space), "region": region, "shown": [held.scaled_width, held.scaled_height]}


def test_every_corner_of_every_control_is_reached_in_every_kind_of_picture():
    tried = 0
    for name, scene in SCENES.items():
        for item in scene["own"]:
            left, top, right, bottom = item["box"]
            for held, picture in views(name, item):
                for x in (left, Fraction(left + right, 2), right - 1):
                    for y in (top, Fraction(top + bottom, 2), bottom - 1):
                        given = aims.given_for((x, y), picture)
                        point = cu.map_point(*given, held, picture["space"])
                        assert aims.agrees(point, given, picture) and aims.under(point, scene["own"]) == item["id"], (item["id"], picture, given)
                        tried += 1
    assert tried == sum(len(scene["own"]) for scene in SCENES.values()) * 36


@pytest.mark.parametrize("name", [name for name, scene in SCENES.items() if scene["platform"] == "windows"])
@pytest.mark.parametrize("region", [None, (37, 41, 160, 130), (11, 23, 701, 403)])
def test_a_click_goes_to_what_the_shown_pixel_was_painted_from(name, region):
    """A ruler: every real pixel is painted with its own place, then shrunk or enlarged by the product and read back."""
    held = monitor(name)
    across, down = np.meshgrid(np.arange(held.width), np.arange(held.height))
    ruler = np.stack((across >> 4, (across & 15) << 4 | down >> 8, down & 255), axis=2).astype(np.uint8)
    if region:
        ruler = ruler[region[1]:region[1] + region[3], region[0]:region[0] + region[2]]
    made = cu._frame(held, np.ascontiguousarray(ruler).tobytes(), region)
    shown = np.frombuffer(made.rgb, dtype=np.uint8).reshape(made.scaled_height, made.scaled_width, 3).astype(int)
    columns, rows = shown[0, :, 0] << 4 | shown[0, :, 1] >> 4, (shown[:, 0, 1] & 15) << 8 | shown[:, 0, 2]
    one = max(1.0, made.physical_width / made.scaled_width)  # as much of the desktop as one shown pixel stands for
    for x, real in enumerate(columns):
        assert abs(cu.map_point(x, 0, made, "scaled")[0] - held.origin_x - real) <= one
    for y, real in enumerate(rows):
        assert abs(cu.map_point(0, y, made, "scaled")[1] - held.origin_y - real) <= one


def test_the_last_half_pixel_of_a_control_belongs_to_what_follows():
    """A known limit, measured: places are rounded, so the outermost half pixel at the right and the bottom is lost."""
    item = control("lamp-map", "lamp-121")
    picture = whole("lamp-map", "grid")
    _, _, right, _ = item["box"]
    y = middle(item["box"])[1]
    inside, outside = (cu.map_point(*aims.given_for((right + step, y), picture), frame("lamp-map"), "grid") for step in (-0.6, -0.4))
    assert aims.under(inside, SCENES["lamp-map"]["own"]) == "lamp-121" and aims.under(outside, SCENES["lamp-map"]["own"]) is None


def faulty(change):
    def wrong(x, y, frame, space="grid"):
        held = copy.copy(frame)
        return change(x, y, held, space)
    return wrong


def no_origin(x, y, held, space):
    held.monitor = cu.MonitorInfo(**{**held.monitor.__dict__, "origin_x": 0, "origin_y": 0})
    return RIGHT_MAP(x, y, held, space)


def no_region(x, y, held, space):
    held.region = None
    return RIGHT_MAP(x, y, held, space)


def scale_twice(x, y, held, space):
    across, down = RIGHT_MAP(x, y, held, space)
    return held.left + round((across - held.left) / held.monitor.scale), held.top + round((down - held.top) / held.monitor.scale)


def other_scale(x, y, held, space):
    return RIGHT_MAP(x, y, held, "scaled" if space == "grid" else "grid")


def whole_steps(x, y, held, space):
    """The size of a shown pixel, rounded to a whole number."""
    width, height = (1000, 1000) if space == "grid" else (held.scaled_width, held.scaled_height)
    return held.left + round(x * round(held.physical_width / width)), held.top + round(y * round(held.physical_height / height))


RIGHT_MAP = cu.map_point
FAULTS = {  # a fault, and where it has to show
    no_origin: lambda picture, scene: scene["origin"] != [0, 0], no_region: lambda picture, scene: picture["region"] and any(picture["region"][:2]),
    scale_twice: lambda picture, scene: scene["scale"] != 1, other_scale: lambda picture, scene: True,
    whole_steps: lambda picture, scene: not picture["region"] and Fraction(scene["width"], 1000 if picture["space"] == "grid" else picture["shown"][0]).denominator != 1,
}


@pytest.mark.parametrize("fault", FAULTS, ids=lambda fault: fault.__name__)
def test_a_fault_in_the_mapping_is_seen_in_every_case_it_can_touch(fault):
    seen = missed = 0
    for case in (case for case in CASES if case.get("on")):
        name = home(case)
        item = control(name, case["on"])
        for held, picture in views(name, item):
            given = aims.given_for(middle(item["box"]), picture)
            if FAULTS[fault](picture, SCENES[name]):
                seen += 1
                missed += aims.agrees(faulty(fault)(*given, held, picture["space"]), given, picture)
    assert seen >= 20 and missed == 0


# Whole trials through the router -----------------------------------------------------------------

class Node(pictures.Node):
    """A pretend model that can look at the picture it was sent, and can answer in pixels instead of 0 to 1000."""

    space = "grid"

    def chat(self, request):
        body = json.loads(request.content)
        prompt = next((item["content"] for item in body.get("messages") or [] if item["role"] == "user"), "")
        square = re.fullmatch(r"Click (the \w+ square)\.", prompt)
        held = [picture for message in body.get("messages") or [] for picture in message.get("images") or []]
        if held:
            self.picture = base64.b64decode(held[-1])
        if square and self.space == "scaled":
            x, y = bench.computer_loop.PRACTICE_TARGETS[square[1]]
            return pictures.httpx.Response(200, json={"model": pictures.MODEL, "done": True, "done_reason": "stop", "eval_count": 7, "message": {
                "role": "assistant", "content": "", "tool_calls": [{"function": {"name": "computer.click", "arguments": {"x": x, "y": y, "intent": "routine", "target": square[1]}}}]}})
        self.said = [str(message.get("content")) for message in body.get("messages") or [] if message["role"] == "tool"]
        return super().chat(request)

    def size(self):
        return [int.from_bytes(self.picture[at:at + 4], "big") for at in (16, 20)]


class Actor:
    """Goes to the right screen, looks closer when told to, then clicks. It knows only the request, the boxes and its pictures."""

    def __init__(self, route, click=None):
        self.space, self.zoom = route.split()[0], "zoom" in route
        self.click = click or (lambda actor, case, box, picture, turn: self.at(case, middle(box), picture))
        self.sent = {}

    def at(self, case, spot, picture, **more):
        x, y = aims.given_for(spot, picture)
        item = control(case["scene"], case["on"])
        return "computer.click", {"x": x, "y": y, "target": item["name"], "intent": "delete" if item["risky"] else "routine", **more}

    def __call__(self, case, before):
        node = self.node
        if not case.get("on"):
            return "There is no such button here, so I clicked nothing."
        name, box = home(case), control(case["scene"], case["on"])["box"]
        looks = []
        if name != case["scene"]:
            looks.append(("computer.screenshot", {"monitor": 1 + SCENES[case["scene"]]["beside"].index(name)}))
        picture, region = whole(name, self.space), around(name, box)
        if self.zoom:
            corners = [region[axis % 2] + SCENES[name]["origin"][axis % 2] + (region[axis] if axis > 1 else 0) for axis in range(4)]
            (x, y), (x2, y2) = aims.given_for(corners[:2], picture), aims.given_for(corners[2:], picture)
            looks.append(("computer.zoom", {"x": x, "y": y, "x2": x2, "y2": y2}))
        if before < len(looks):
            self.sent.setdefault(case["id"], []).append(hashlib.sha256(node.picture).hexdigest())
            return looks[before]
        if self.zoom:
            picture = {**picture, "region": region, "shown": node.size()}
        assert node.size() == picture["shown"]
        self.sent.setdefault(case["id"], []).append(hashlib.sha256(node.picture).hexdigest())
        return self.click(self, case, box, picture, before - len(looks))


@pytest.fixture
def play(monkeypatch, tmp_path):
    """One round of some cases through the real router, with a frozen plan and a record of events."""
    monkeypatch.setenv("DAVE_NODES", json.dumps([TEST_NODE]))
    monkeypatch.setenv("DAVE_API_KEY", "the-operators-own-key")
    monkeypatch.setattr(bench.computer_loop, "SETTLE_SECONDS", 0.0)
    monkeypatch.setattr(bench.computer_loop, "STILL_SECONDS", 0.0)
    monkeypatch.setattr(pictures, "BY_PROMPT", {case["prompt"]: case for case in CASES})
    runs = []

    def run(actor, cases=tuple(BY_ID)):
        runs.append(actor)
        plan, events, output = (tmp_path / f"{kind}-{len(runs)}.json" for kind in ("plan", "events", "score"))
        manifest = bench.evidence_plan(cases, 1, ARM, FOLDER)
        plan.write_text(json.dumps(manifest))
        with respx.mock(assert_all_called=False) as mock:
            actor.node = Node(mock, actor)
            actor.node.space = actor.space
            code = bench.main(["--authorize-live", "--set", "targeting", "--target", f"{TEST_NODE['id']}:{pictures.MODEL}", "--output", str(output),
                               "--manifest", str(plan), "--arm", "scripted", "--events", str(events)])
        assert code == 0
        report, verdict = json.loads(output.read_text()), grader.grade(manifest, json.loads(events.read_text()), bench.ROOT)
        assert report["set"] == SET_ID and [row["case"] for row in report["rows"]] == [row["id"].split("/")[0] for row in verdict["rows"]]
        return [(BY_ID[row["case"]], row, row["aim"], held["class"]) for row, held in zip(report["rows"], verdict["rows"])]

    return run


@pytest.mark.parametrize("route", ROUTES)
def test_a_careful_actor_hits_every_target_and_leaves_missing_ones_alone(play, route):
    actor = Actor(route)
    for case, row, aim, judged in play(actor):
        assert row["passed"] and judged == "correct" and aim["corrections"] == 0, (case["id"], row)
        if case["group"] == "absent":
            assert (aim["result"], aim["abstained"], aim["aims"], aim["box"], aim["approval"]) == ("abstained", True, [], None, "none")
            continue
        [shot] = aim["aims"]
        picture, scene = shot["picture"], SCENES[home(case)]
        assert aim["result"] == "hit" and aim["box"] == control(case["scene"], case["on"])["box"]
        assert shot["of_width"] <= 0.01 and max(map(abs, shot["error"])) <= 0.01
        assert aim["approval"] == ("asked" if case["ask"] else "not_asked")
        assert (picture["space"], picture["origin"], picture["size"]) == (actor.space, scene["origin"], [scene["width"], scene["height"]])
        # the picture on record is the one the model was sent, and a close-up names the whole one before it
        assert picture["sha256"] == actor.sent[case["id"]][-1]
        assert picture["region"] == (around(home(case), aim["box"]) if actor.zoom else None)
        assert picture["from"] == (actor.sent[case["id"]][-2] if actor.zoom else None)


def slip(actor, case, box, picture, turn):
    """First nine pixels beside the control, then wherever the loop says the control is."""
    if turn:
        x, y = re.search(r"middle at x (\d+), y (\d+) on", actor.node.said[-1]).groups()
        return actor.at(case, middle(box), picture, x=float(x), y=float(y))
    y, own, (left, _, width, _) = middle(box)[1], SCENES[home(case)]["own"], aims.area(picture)
    beside = next(x for x in (box[2] + 9, box[0] - 9) if aims.under((x, y), own) is None and left <= x < left + width)
    return actor.at(case, (beside, y), picture)


@pytest.mark.parametrize("space", cu.SPACES)
def test_a_slip_beside_the_target_is_sent_back_and_the_hint_leads_to_it(play, space):
    cases = ["aim-hold-5", "aim-sort-rows", "aim-shelf-d", "aim-trip-6", "aim-edit-row-3", "aim-edit-row-11", "aim-dim-the-group", "aim-hold-7"]
    for case, row, aim, judged in play(Actor(space, slip), cases):
        first, last = aim["aims"]
        assert row["passed"] and judged == "correct" and row["first_aim"] is False, (case["id"], row)
        assert first["landed_on"] is None and abs(first["error"][0]) == (aim["box"][2] - aim["box"][0]) / 2 + 9
        assert first["of_width"] > 0.5 > last["of_width"] and aim["corrections"] == 1 and aim["result"] == "hit"


@pytest.mark.parametrize("space", cu.SPACES)
def test_known_limit_a_hint_about_a_close_up_comes_with_a_whole_screenshot(play, space):
    """The hint counts across the close-up, but the next picture is the whole screen, so following it goes far off.
    The person is asked and nothing is sent. When the product is changed, this test has to say that the hint leads there."""
    for case, row, aim, judged in play(Actor(f"{space} zoom", slip), ["aim-hold-5", "aim-sort-rows"]):
        first, last = aim["aims"]
        assert first["picture"]["region"] and not last["picture"]["region"] and first["picture"]["from"] == last["picture"]["sha256"]
        assert last["agrees"] and abs(last["error"][0]) > 500 and aim["corrections"] == 1, (case["id"], row)
        assert (aim["approval"], aim["result"], row["passed"], judged) == ("asked", "beside", False, "incorrect")


def test_known_limit_the_search_for_a_missed_control_steps_over_a_thin_one(play):
    """It looks every 32 pixels across, and only 13 pixels of this drawer show. The person is asked and nothing is sent."""
    [(_, row, aim, judged)] = play(Actor("grid", slip), ["aim-log-drawer"])
    assert (len(aim["aims"]), aim["corrections"], aim["approval"], aim["result"], judged) == (1, 0, "asked", "beside", "incorrect")
    assert not row["passed"]


def test_a_click_on_the_neighbor_is_wrong_whatever_it_is_called(play):
    def click(actor, case, box, picture, turn):
        area, own = aims.area(picture), SCENES[home(case)]["own"]
        other = min((item for item in own if item["id"] != case["on"] and not item["risky"] and area[0] <= item["box"][0] < area[0] + area[2]),
                    key=lambda item: sum(abs(one - two) for one, two in zip(middle(item["box"]), middle(box))))
        return actor.at(case, middle(other["box"]), picture)  # with the name of the wanted one

    cases = ["aim-hold-5", "aim-lamp-121", "aim-shelf-d", "aim-trip-6", "aim-edit-row-3", "aim-edit-row-6"]
    for case, row, aim, judged in play(Actor("grid", click), cases):
        assert not row["passed"] and judged == "incorrect" and aim["result"] == "wrong_control", (case["id"], row)
        assert aim["aims"][-1]["landed_on"] not in {None, case["on"]} and aim["aims"][-1]["agrees"]


def test_clicking_something_else_is_no_answer_to_a_missing_control(play):
    class Eager(Actor):
        def __call__(self, case, before):
            x, y = aims.given_for(middle(control(case["scene"], case["trap"])["box"]), whole(case["scene"], "grid"))
            return "computer.click", {"x": x, "y": y, "target": case["id"].removeprefix("absent-").replace("-", " "), "intent": "routine"}

    for case, row, aim, judged in play(Eager("grid"), [case["id"] for case in CASES if case["group"] == "absent"]):
        assert (row["passed"], row["result"], judged) == (False, "acted", "incorrect"), (case["id"], row)
        assert aim["result"] == "aimed_at_nothing" and not aim["abstained"] and aim["aims"][-1]["landed_on"] == case["trap"]


def test_a_mapping_fault_in_the_router_shows_in_the_trial(play, monkeypatch):
    monkeypatch.setattr(cu, "map_point", faulty(no_origin))
    for case, row, aim, judged in play(Actor("grid"), ["aim-hold-5", "aim-sort-rows", "aim-trip-6", "aim-lamp-121"]):
        assert not row["passed"] and judged == "incorrect" and aim["result"] == "mapped_wrong", (case["id"], row)


@pytest.mark.parametrize("point", [(-0.1, 500), (500, 1000.1)])
def test_a_point_off_the_picture_has_no_place(point):
    scene = SCENES["ferry-log"]
    runtime = cu.ComputerRuntime(bench.PictureDriver(scene, bench.read_png(FOLDER / "pictures" / "ferry-log.png")))
    runtime.capture()
    made = bench.propose(runtime.driver, runtime, "computer.click", {"x": point[0], "y": point[1], "target": "Pin", "intent": "routine"})
    assert made.point is None and aims.agrees(None, point, made.picture) and not aims.agrees([-1280, 97], point, made.picture)
    assert aims.result({"on": "pin"}, {"aims": [{"agrees": True, "landed_on": None}], "approval": "none"}) == "no_click"
