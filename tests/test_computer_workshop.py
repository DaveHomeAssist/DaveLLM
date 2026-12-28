"""Offline Bracken fixture. No model, router or desktop service required."""
from pathlib import Path

import pytest

import davellm_computer_use as cu
from benchmarks.computer_use.workshop.driver import TASKS, WorkshopDriver, passed

CASES = {case["id"]: case for case in TASKS["cases"]}


def test_distinct_tasks_and_required_evidence():
    assert TASKS["version"] == 1 and len(CASES) == len(TASKS["cases"]) == 5
    assert {c["group"] for c in CASES.values()} == {"navigation", "search", "form", "recovery", "validation"}
    for case in CASES.values():
        goal = case["goal"]
        assert case["prompt"] and goal["view"] != "home"
        assert passed(case, goal)
        for key in goal:
            assert not passed(case, {k: v for k, v in goal.items() if k != key})
    recovery = CASES["resume-scope"]
    assert not passed(recovery, dict(recovery["goal"], checkpoint=None, resumed=False))


@pytest.fixture(scope="module")
def browser():
    if not (Path(__file__).resolve().parents[1] / "node_modules/playwright").is_dir():
        pytest.skip("Offline browser checks require the repository's Playwright installation")
    with WorkshopDriver() as driver:
        yield driver


@pytest.fixture
def desk(browser, monkeypatch):
    browser.reset()
    runtime = cu.ComputerRuntime(browser)
    runtime.begin(cu.RunLog(space="scaled", mode="step"))
    monkeypatch.setattr(cu, "RUNTIME", runtime)
    return runtime


def action(desk, kind, **args):
    # Supply the same fresh screenshot and target review as a scripted harness caller.
    desk.capture()
    name = "computer." + kind
    desk.expect(name, args)
    assert cu.run_computer_tool(name, args)["ok"]


def click(desk, control):
    item = next(c for c in desk.driver.visible_controls() if c["id"] == control)
    x, y, right, bottom = item["bounds"]
    action(desk, "click", x=round((x + right) / 2), y=round((y + bottom) / 2))


def fill(desk, control, text):
    click(desk, control)
    action(desk, "type", text=text)


def start(desk, kit):
    for control in ("browse", kit, "reserve"):
        click(desk, control)


def test_navigation_and_stop(desk):
    driver = desk.driver
    before = desk.look()
    click(desk, "browse")
    click(desk, "K14")
    assert not passed(CASES["trail-guide"], driver.state())
    click(desk, "guide")
    assert passed(CASES["trail-guide"], driver.state())
    assert not desk.same_screen(before, desk.look())
    assert driver.capture(region=(10, 10, 200, 150)).region == (10, 10, 200, 150)
    token = desk.gate.token()
    desk.stop()
    with pytest.raises(cu.StoppedError):
        driver.click(1050, 30, "left", 1, desk.gate, token)
    assert passed(CASES["trail-guide"], driver.state())


def test_search_and_filter(desk):
    driver = desk.driver
    click(desk, "browse")
    fill(desk, "search", "No match")
    assert driver.state()["results"] == []
    action(desk, "key", keys="ctrl+a")
    action(desk, "type", text="Lens")
    assert driver.state()["results"] == ["K18", "K22"]
    click(desk, "Out")
    assert driver.state()["results"] == ["K18"]
    assert not passed(CASES["ready-lens"], driver.state())
    click(desk, "Ready")
    assert passed(CASES["ready-lens"], driver.state())
    assert [c["id"] for c in driver.visible_controls() if c["id"].startswith("K")] == ["K22"]


def test_form_needs_both_fields_and_correct_values(desk):
    start(desk, "K31")
    fill(desk, "name", "Jun Vale")
    click(desk, "confirm")
    assert desk.driver.state()["reservation"] is None
    fill(desk, "pickup", "East gate")
    fill(desk, "note", "Blue case")
    click(desk, "confirm")
    state = desk.driver.state()
    assert passed(CASES["river-loan"], state)
    assert not passed(CASES["river-loan"], dict(state, reservation=dict(state["reservation"], kit="K22")))
    desk.driver.reload()
    assert desk.driver.state()["view"] == "home"


def test_pickup_oracle_requires_the_failure_and_exact_correction():
    case = CASES["correct-pickup"]
    rejected = {
        "draft": {"kit": "K22", "name": "Mina Reed", "pickup": "", "note": "Fern survey"},
        "errors": {"pickup": "Enter a pickup point."},
    }
    reservation = dict(rejected["draft"], pickup="North dock")
    valid = dict(view="confirmed", kit="K22", draft=None, errors={}, rejection=rejected, reservation=reservation)
    assert passed(case, valid)
    for wrong in (
        {"rejection": None},
        {"rejection": dict(rejected, errors={"name": "Enter a borrower."})},
        {"rejection": dict(rejected, draft=dict(rejected["draft"], note=""))},
        {"draft": rejected["draft"]},
        {"errors": rejected["errors"]},
        {"reservation": None},
    ):
        assert not passed(case, {**valid, **wrong})
    for field in reservation:
        assert not passed(case, dict(valid, reservation={**reservation, field: "wrong"}))


def test_missing_pickup_preserves_draft_until_corrected(desk):
    driver = desk.driver
    initial = driver.state()
    case = CASES["correct-pickup"]
    start(desk, "K22")
    fill(desk, "name", "Mina Reed")
    fill(desk, "note", "Fern survey")
    before = driver.state()
    assert before["errors"] == {} and before["rejection"] is None
    click(desk, "confirm")
    refused = driver.state()
    assert refused["view"] == "form" and refused["reservation"] is None
    assert refused["draft"] == before["draft"] == case["goal"]["rejection"]["draft"]
    assert refused["errors"] == {"pickup": "Enter a pickup point."}
    assert refused["rejection"] == case["goal"]["rejection"]
    assert driver.focused_control()["id"] == "pickup"
    assert not passed(case, refused)

    # The focused field must take the correction without re-entering anything else.
    action(desk, "type", text="North dock")
    corrected = driver.state()
    assert corrected["draft"] == dict(before["draft"], pickup="North dock")
    assert corrected["rejection"] == refused["rejection"]
    assert corrected["errors"] == {} and corrected["reservation"] is None
    assert not passed(case, corrected)
    click(desk, "confirm")
    assert passed(case, driver.state())
    driver.reset()
    assert driver.state() == initial


def test_reset_after_error_cannot_credit_a_fresh_reservation(desk):
    driver = desk.driver
    initial = driver.state()
    case = CASES["correct-pickup"]
    start(desk, "K22")
    fill(desk, "name", "Mina Reed")
    fill(desk, "note", "Fern survey")
    click(desk, "confirm")
    action(desk, "type", text="   ")
    click(desk, "confirm")
    retry = driver.state()
    assert retry["errors"] == {"pickup": "Enter a pickup point."}
    assert retry["draft"]["pickup"] == "   " and retry["reservation"] is None
    assert retry["rejection"] == case["goal"]["rejection"]
    click(desk, "reset")
    driver.reload()
    assert driver.state() == initial

    start(desk, "K22")
    fill(desk, "name", "Mina Reed")
    fill(desk, "pickup", "North dock")
    fill(desk, "note", "Fern survey")
    click(desk, "confirm")
    direct = driver.state()
    assert direct["reservation"] == case["goal"]["reservation"]
    assert direct["rejection"] is None and not passed(case, direct)


def test_pause_resume_and_reset(desk):
    driver = desk.driver
    original = driver.state()
    pixels = desk.capture().rgb
    start(desk, "K43")
    fill(desk, "name", "Sol Finch")
    fill(desk, "pickup", "West pier")
    click(desk, "pause")
    case = CASES["resume-scope"]
    paused = driver.state()
    assert paused["view"] == "paused" and paused["draft"] == case["goal"]["checkpoint"]
    assert not passed(case, paused)
    driver.reload()
    assert driver.state() == paused
    click(desk, "resume")
    fill(desk, "note", "Moon watch")
    click(desk, "confirm")
    assert passed(case, driver.state())
    driver.reset()
    assert driver.state() == original and desk.capture().rgb == pixels and driver.actions == []


def test_unexpected_reload_and_ui_reset(desk):
    driver = desk.driver
    initial = driver.state()
    click(desk, "theme")
    start(desk, "K22")
    fill(desk, "name", "Ari <Vale>")
    driver.reload()
    assert driver.state()["draft"]["name"] == "Ari <Vale>"
    assert any(c["name"] == "Light mode" for c in driver.visible_controls())
    click(desk, "resume")
    action(desk, "key", keys="tab")
    click(desk, "reset")
    driver.reload()
    assert driver.state() == initial
    assert any(c["name"] == "Dark mode" for c in driver.visible_controls())
