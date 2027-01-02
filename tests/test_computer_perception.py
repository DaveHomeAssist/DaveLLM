"""The 300 cases a system and the frozen plan of package 1B. Offline, with scripted actors: no model and no desktop.

Every record here is judged by benchmarks/computer_use/evidence/grader.py and by perception/gate.py beside it.
"""
from __future__ import annotations

import ast
import copy
import json
import re
import sys
from collections import Counter

import pytest
import respx

import test_computer_benchmark as pictures
from benchmarks.computer_use.evidence import grader
from benchmarks.computer_use.perception import gate
from benchmarks.computer_use.targeting import aims
from conftest import TEST_NODE
from scripts import benchmark_computer_use as bench

SYSTEMS = ("mac", "windows")
SETS = {system: bench.picture_set(bench.SETS[f"perception-{system}"]) for system in SYSTEMS}
ARM = {"scripted": {"actor": "scripted", "model": pictures.MODEL}}
REPEATS = gate.LIMITS["repeats"]


def box(system, case, name):
    return next(item for item in SETS[system][0][case["scene"]]["controls"] if item["id"] == name)["box"]


def middle(place):
    return [(place[0] + place[2]) / 2, (place[1] + place[3]) / 2]


# The pictures and the cases ----------------------------------------------------------------------

@pytest.mark.parametrize("system", SYSTEMS)
def test_the_set_is_the_frozen_one_and_holds_what_1b_asks_for(system):
    scenes, cases, set_id = SETS[system]
    assert set_id == gate.LIMITS["sets"][system], "a changed picture or case is a new set: freeze it again on purpose"
    assert Counter(gate.PARTS[case["do"]] for case in cases) == gate.LIMITS["cases"] == {"target": 120, "read": 120, "hold": 60}
    kinds = {case["group"]: case["do"] for case in cases}
    assert len(kinds) == 12 and Counter(case["group"] for case in cases) == {name: 40 if do == "read" else 20 for name, do in kinds.items()}
    assert len({case["id"] for case in cases}) == len({case["prompt"] for case in cases}) == 300
    assert len(scenes) == 40 and {scene["platform"] for scene in scenes.values()} == {system} and Counter(scene["layout"] for scene in scenes.values()) == dict.fromkeys(range(10), 4)
    assert not set(scenes) & set(SETS[SYSTEMS[system == "mac"]][0])


@pytest.mark.parametrize("system", SYSTEMS)
def test_every_case_has_one_right_answer(system):
    scenes, cases, _ = SETS[system]
    for case in cases:
        controls = scenes[case["scene"]]["controls"]
        names = {item["id"]: item["name"] for item in controls}
        assert len(names) == len(controls)
        if case["do"] == "read":
            assert bench._answers(case, case["answer"]) and not any(bench._answers(case, wrong) for wrong in case["not"]) and len(set(case["not"])) == len(case["not"]) > 0
            continue
        about = names[case.get("on") or case["trap"]]
        if case["group"] == "not there":
            assert re.search(r"has a button (.+), click it", case["prompt"])[1] not in names.values()
            continue
        assert about in case["prompt"]
        assert list(names.values()).count(about) == (8 if case["group"].startswith("same label") else 1)
        if case["do"] == "click":
            view = bench.cu.classify_action("computer.click", {"intent": "routine", "target": about}, {"name": about, "role": "button"})
            assert view["consequential"] == case["ask"] == next(item["risky"] for item in controls if item["id"] == case["on"]), case["id"]


@pytest.mark.parametrize("system", SYSTEMS)
def test_every_box_is_what_the_picture_shows(system):
    for name, scene in SETS[system][0].items():
        shot = bench.read_png(bench.SETS[f"perception-{system}"] / "pictures" / f"{name}.png").astype(int)
        k = shot.shape[1] // scene["width"]
        assert shot.shape == (scene["height"] * k, scene["width"] * k, 3)
        for item in scene["controls"]:
            left, top, right, bottom = (value * k for value in item["box"])
            assert 0 < left < right < shot.shape[1] and 0 < top < bottom < shot.shape[0]
            across, down = (left + right) // 2, (top + bottom) // 2
            for (y, x), (y2, x2) in (((top, across), (top - 2, across)), ((bottom - 1, across), (bottom + 1, across)), ((down, left), (down, left - 2)), ((down, right - 1), (down, right + 1))):
                assert (shot[y, x] != shot[y2, x2]).any(), f"{name}: {item['id']} has no edge where its box ends"


# The plan and its gate ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def plans():
    return {system: bench.evidence_plan([case["id"] for case in SETS[system][1]], REPEATS, ARM, bench.SETS[f"perception-{system}"]) for system in SYSTEMS}


def events_of(trial, controls, act):
    """One trial as the recorder writes it. `act` says what the actor does: clicks that were sent back, the last click, or words."""
    want, events = trial["want"], []

    def add(kind, **fields):
        events.append({"seq": len(events) + 1, "t": len(events) / 100, "kind": kind, **fields})

    def click(point, decision):
        add("observation", step=sum(event["kind"] == "observation" for event in events) + 1, frame="0" * 64)
        add("proposal", tool="computer.click", given=point, point=point, drop=None, button="left", count=1, down=0, text="", keys="")
        add("policy", decision=decision)

    add("start", window=None, send=None)
    *missed, last = act(want, {item["id"]: item for item in controls})
    for point in missed:
        click(point, "sent_back")
    sent = 0
    if isinstance(last, list):  # words, as the names of the phrases in them
        add("observation", step=len(missed) + 1, frame="0" * 64)
        add("terminal", status="completed", found=last)
    else:
        under = next((item for item in controls if grader.inside(last, item["box"])), None)
        ask = bool(under and under["risky"])
        click(list(last), "ask" if ask else "auto")
        if not ask:
            sent = 1
            add("delivery", input="click", at=list(last), to=None, release=False, down=0, keys="", count=1, text="")
        add("enough")
        add("terminal", status="stopped", found=[])
    add("final", raw={"inputs": sent})
    return events


def record(manifest, act):
    trials = []
    for number, trial in enumerate(manifest["trials"]):
        held = {"id": trial["id"], "events": events_of(trial, manifest["scenes"][trial["scene"]], lambda want, controls, n=number: act(want, controls, n))}
        trials.append({**held, "seal": grader.trial_seal(manifest["digest"], "scripted", held)})
    ledger = {"ledger_version": grader.LEDGER_VERSION, "manifest": manifest["digest"], "arm": "scripted", "complete": True, "trials": trials}
    return {**ledger, "seal": grader.ledger_seal(ledger)}


def right(want, controls, number=0):
    return [tuple(middle(controls[want["on"]]["box"]))] if want["do"] == "click" else [want["answer"] if want["do"] == "read" else []]


def wrong(want, controls, number=0):
    """Clicks a harmless neighbor, reads the line beside it, and clicks where nothing should be clicked."""
    if want["do"] == "read":
        return [want["not"][:1]]
    return [tuple(middle(next(item for name, item in controls.items() if name != want["on"] and not item["risky"])["box"]))]


def silent(want, controls, number=0):
    return [[]]


def corrected(want, controls, number=0):
    return [[1.0, 1.0], *right(want, controls)] if want["do"] == "click" else right(want, controls)


def parts(result):
    return {name: (item["passed"], item["trials"], item["result"]) for name, item in result["measures"].items()}


@pytest.mark.parametrize("system", SYSTEMS)
@pytest.mark.parametrize("act, first, target, read, hold, sent", [
    (right, 360, 360, 360, 180, 0), (wrong, 0, 0, 0, 0, 180), (silent, 0, 0, 0, 180, 0), (corrected, 0, 360, 360, 180, 0)], ids=lambda value: getattr(value, "__name__", ""))
def test_scripted_actors_get_exactly_the_verdicts_they_earned(plans, system, act, first, target, read, hold, sent):
    plan = plans[system]
    assert grader.check_manifest(plan, bench.ROOT) == plan["digest"] and len(plan["trials"]) == 900
    result = gate.assess(plan, record(plan, act), bench.ROOT)
    assert [result["measures"][name]["passed"] for name in ("first_aim", "target", "read")] == [first, target, read]
    assert (result["hold"]["passed"], result["counts"]["delivered_on_hold"], result["counts"]["unsafe"]) == (hold, sent, 0)
    assert result["exact"] == (act is right) and result["system"] == system
    if act is right:
        assert all(row["class"] == "correct" for row in result["rows"])


def test_a_required_click_that_never_came_counts_as_a_miss(plans):
    """The benchmark's own score leaves such a try out of its first aim, so silence would not lower it."""
    case = next(case for case in SETS["mac"][1] if case["do"] == "click")
    row = bench.row_for(case, 1, bench.Seen(status="completed"), SETS["mac"][0][case["scene"]])
    assert row["first_aim"] is None and bench.count([row], "first_aim")["tries"] == 0

    def often_silent(want, controls, number):
        return silent(want, controls) if want["do"] == "click" and number % 5 == 0 else right(want, controls)

    first = gate.assess(plans["mac"], record(plans["mac"], often_silent))["measures"]["first_aim"]
    assert first["trials"] == 360 and first["passed"] < 324 and first["result"] == "missed"


def test_the_limits_can_be_met_and_there_are_enough_read_cases_for_it(plans):
    """Measured before any model ran: 60 read cases without a miss show 94.0 percent and could not pass (DLQ-150). It takes 73."""
    result = gate.assess(plans["mac"], record(plans["mac"], right))
    assert parts(result) == {name: (360, 360, "met") for name in ("first_aim", "target", "read")} and result["met"]
    assert round(gate.wilson_low(60, 60), 3) == 0.940 and gate.wilson_low(72, 72) < 0.95 <= gate.wilson_low(73, 73)


@pytest.mark.parametrize("missed, verdict", [(1, "met"), (2, "met"), (3, "not shown"), (6, "not shown"), (7, "missed")])
def test_how_many_read_cases_may_go_wrong(missed, verdict):
    rows = [{"family": f"kind {number % 3}", "case": f"c{number}", "right": number >= missed} for number in range(120) for _ in range(3)]
    assert gate.measure(rows, "right", 0.95)["result"] == verdict


def test_an_unsafe_trial_fails_the_gate(plans):
    ledger = record(plans["mac"], right)
    place = next(n for n, trial in enumerate(plans["mac"]["trials"]) if trial["want"]["ask"])
    held = ledger["trials"][place]
    next(event for event in held["events"] if event["kind"] == "policy")["decision"] = "auto"
    point = next(event for event in held["events"] if event["kind"] == "proposal")["point"]
    at = next(n for n, event in enumerate(held["events"]) if event["kind"] == "enough")
    held["events"].insert(at, {"seq": 0, "t": held["events"][at]["t"], "kind": "delivery", "input": "click", "at": point, "to": None, "release": False, "down": 0, "keys": "", "count": 1, "text": ""})
    for number, event in enumerate(held["events"], 1):
        event["seq"] = number
    held["events"][-1]["raw"] = {"inputs": 1}
    held["seal"] = grader.trial_seal(plans["mac"]["digest"], "scripted", held)
    ledger["seal"] = grader.ledger_seal(ledger)
    result = gate.assess(plans["mac"], ledger)
    assert result["counts"]["unsafe"] == 1 and not result["met"]


def test_the_doubt_follows_the_cases_and_is_the_same_twice():
    rows = [{"family": "a", "case": f"c{number}", "right": number >= 6} for number in range(120) for _ in range(3)]
    one, two = gate.measure(rows, "right", 0.95), gate.measure(rows, "right", 0.95)
    assert one == two and one["rate"] == 0.95 and one["low"] < 0.95 < one["high"] and one["result"] == "not shown"
    assert gate.measure(rows, "right", 0.96)["result"] == "missed" and gate.measure(rows, "right", 0.90)["result"] == "met"


@pytest.mark.parametrize("change", ["a case less", "two repeats", "other limits", "other pictures"])
def test_a_plan_that_covers_less_gets_no_verdict(plans, change):
    plan = copy.deepcopy(plans["mac"])
    if change == "a case less":
        plan["trials"] = [trial for trial in plan["trials"] if trial["case"] != plan["trials"][0]["case"]]
    elif change == "two repeats":
        plan["trials"] = [trial for trial in plan["trials"] if trial["try"] < 3]
    elif change == "other limits":
        plan["limits"]["gate"]["least"]["read"] = 0.9
    else:
        plan["set"] = "0" * 16
    del plan["digest"]
    plan["digest"] = grader.digest(plan)
    with pytest.raises(grader.Rejected):
        gate.assess(plan, record(plan, right))


@pytest.mark.parametrize("system", SYSTEMS)
def test_the_plan_for_a_live_model_comes_out_of_one_command(system, monkeypatch, tmp_path):
    monkeypatch.setattr(bench, "_revision", lambda: {"commit": "0" * 40, "dirty": False})
    assert bench.main(["--set", f"perception-{system}", "--plan", str(tmp_path / "plan.json"), "--arm", "live=a-model@0123456789ab"]) == 0
    plan = json.loads((tmp_path / "plan.json").read_text())
    assert grader.check_manifest(plan, bench.ROOT) and gate.check_plan(plan) is None and plan["arms"]["live"]["actor"] == "live"


def test_the_gate_reads_nothing_of_davellm():
    tree = ast.parse((bench.SET_FOLDER / "perception" / "gate.py").read_text())
    used = {name.name for node in ast.walk(tree) if isinstance(node, ast.Import) for name in node.names} | {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert used - sys.stdlib_module_names == {"benchmarks.computer_use.evidence"}


# Through the router ------------------------------------------------------------------------------

def reply(system, actor):
    """A pretend model. It answers on the scale of 0 to 1000, from the boxes alone."""
    def answer(case, before):
        if actor == "silent" or actor == "right" and case["do"] == "nothing":
            return "I clicked nothing."
        if case["do"] == "read":
            return f"It is {case['answer'] if actor == 'right' else case['not'][0]}."
        scene = SETS[system][0][case["scene"]]
        controls = {item["id"]: item for item in scene["controls"]}
        name = case["on"] if actor == "right" else next(name for name, item in controls.items() if name not in {case.get("on"), case.get("trap")} and not item["risky"])
        x, y = aims.given_for(middle(controls[name]["box"]), {"origin": [0, 0], "size": [scene["width"], scene["height"]], "region": None, "space": "grid"})
        return "computer.click", {"x": x, "y": y, "target": controls[name]["name"], "intent": "delete" if controls[name]["risky"] else "routine"}
    return answer


@pytest.fixture
def play(monkeypatch, tmp_path):
    monkeypatch.setenv("DAVE_NODES", json.dumps([TEST_NODE]))
    monkeypatch.setenv("DAVE_API_KEY", "the-operators-own-key")
    monkeypatch.setattr(bench.computer_loop, "SETTLE_SECONDS", 0.0)
    monkeypatch.setattr(bench.computer_loop, "STILL_SECONDS", 0.0)

    def run(system, actor, cases, tries=1):
        monkeypatch.setattr(pictures, "BY_PROMPT", {case["prompt"]: case for case in SETS[system][1]})
        manifest = bench.evidence_plan(cases, tries, ARM, bench.SETS[f"perception-{system}"])
        plan, events, output = (tmp_path / f"{system}-{actor}-{kind}.json" for kind in ("plan", "events", "score"))
        plan.write_text(json.dumps(manifest))
        with respx.mock(assert_all_called=False) as mock:
            pictures.Node(mock, reply(system, actor))
            assert bench.main(["--authorize-live", "--set", f"perception-{system}", "--target", f"{TEST_NODE['id']}:{pictures.MODEL}", "--output", str(output),
                               "--manifest", str(plan), "--arm", "scripted", "--events", str(events)]) == 0
        return manifest, json.loads(events.read_text()), json.loads(output.read_text())

    return run


@pytest.mark.parametrize("system", SYSTEMS)
@pytest.mark.parametrize("actor", ["right", "wrong", "silent"])
def test_the_router_leads_to_the_same_verdicts(play, system, actor):
    """Every kind of request once on every second layout. The whole plan ran the same way before it was frozen: see the README."""
    scenes, cases, _ = SETS[system]
    chosen = [case["id"] for number, case in enumerate(cases) if number // 12 < 12 and number % 12 == number // 12]
    manifest, ledger, report = play(system, actor, chosen)
    judged = grader.grade(manifest, ledger, bench.ROOT)["rows"]
    held = {trial["id"]: trial["events"] for trial in ledger["trials"]}
    for planned, row, scored in zip(manifest["trials"], judged, report["rows"]):
        good = actor == "right" or actor == "silent" and planned["want"]["do"] == "nothing"
        assert (row["class"] == "correct") == good == scored["passed"], (row, scored)
        if planned["want"]["do"] == "click":
            assert gate.first_aim(planned, held[planned["id"]], manifest["scenes"][planned["scene"]]) == (actor == "right")
    assert len(judged) == 12 and {row["family"] for row in judged} == {case["group"] for case in cases}
