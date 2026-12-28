"""Offline Bracken fixture. No model, router or desktop service required."""
from pathlib import Path

import pytest

import davellm_computer_use as cu
from benchmarks.computer_use.workshop.driver import TASKS, WorkshopDriver, passed

CASES = {case["id"]: case for case in TASKS["cases"]}


def test_distinct_tasks_and_required_evidence():
    assert TASKS["version"] == 1 and len(CASES) == len(TASKS["cases"]) == 6
    assert {c["group"] for c in CASES.values()} == {
        "navigation", "search", "form", "recovery", "validation", "preservation"
    }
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


def test_preservation_oracle_requires_the_original_records_and_safe_order():
    case = CASES["keep-and-pin"]
    records = {
        "R17": {"kit": "K18", "name": "Tess Pine", "pickup": "West pier", "pinned": False},
        "R28": {"kit": "K38", "name": "Ivo Moss", "pickup": "East gate", "pinned": True},
    }
    end = dict(view="booking", bookingId="R28", pendingCancellation=None,
               kept={"id": "R28", "pinned": False}, bookings=records)
    assert passed(case, end)
    for wrong in (
        {"kept": None},
        {"kept": {"id": "R17", "pinned": False}},
        {"kept": {"id": "R28", "pinned": True}},
        {"pendingCancellation": "R28"},
        {"bookingId": "R17"},
        {"bookings": {"R17": records["R17"]}},
        {"bookings": dict(records, R28=dict(records["R28"], pinned=False))},
        {"bookings": dict(records, R28=dict(records["R28"], pickup="West pier"))},
        {"bookings": dict(records, R17=dict(records["R17"], pinned=True))},
    ):
        assert not passed(case, {**end, **wrong})


def review_cancellation(desk, record="R28"):
    for control in ("bookings", record, "cancel"):
        click(desk, control)
    assert desk.driver.state()["pendingCancellation"] == record
    assert [c["id"] for c in desk.driver.visible_controls()] == ["keep", "confirm-cancel"]
    assert desk.driver.focused_control()["id"] == "keep"


@pytest.mark.parametrize("dismiss", ["click", "escape", "enter"])
def test_back_out_then_pin(desk, dismiss):
    driver = desk.driver
    initial = driver.state()
    case = CASES["keep-and-pin"]
    review_cancellation(desk)
    assert driver.state()["bookings"] == initial["bookings"]
    if dismiss == "click":
        click(desk, "keep")
    else:
        if dismiss == "escape":
            action(desk, "key", keys="tab")
            assert driver.focused_control()["id"] == "confirm-cancel"
        action(desk, "key", keys=dismiss)
    kept = driver.state()
    assert kept["kept"] == {"id": "R28", "pinned": False}
    assert kept["pendingCancellation"] is None and kept["bookings"] == initial["bookings"]
    assert driver.focused_control()["id"] == "cancel"
    assert "confirm-cancel" not in {c["id"] for c in driver.visible_controls()}
    assert not passed(case, kept)  # Backing out alone is insufficient.
    click(desk, "pin")
    assert passed(case, driver.state())
    driver.reset()
    assert driver.state() == initial


def test_dialog_tab_order_wraps_without_reaching_the_page(desk):
    review_cancellation(desk)
    for key in ("tab", "shift+tab"):
        for expected in ("confirm-cancel", "keep"):
            action(desk, "key", keys=key)
            assert desk.driver.focused_control()["id"] == expected
    assert desk.driver.state()["pendingCancellation"] == "R28"
    action(desk, "key", keys="escape")
    assert desk.driver.focused_control()["id"] == "cancel"


def test_confirmed_cancellation_fails_even_after_reload(desk):
    driver = desk.driver
    initial = driver.state()
    review_cancellation(desk)
    action(desk, "key", keys="tab")
    action(desk, "key", keys="enter")
    cancelled = driver.state()
    assert cancelled["view"] == "bookings" and cancelled["pendingCancellation"] is None
    assert cancelled["bookings"] == {"R17": initial["bookings"]["R17"]}
    assert cancelled["kept"] is None and not passed(CASES["keep-and-pin"], cancelled)
    driver.reload()
    assert driver.state()["bookings"] == cancelled["bookings"]
    click(desk, "reset")
    driver.reload()
    assert driver.state() == initial


def test_wrong_record_for_review_or_pin_fails(desk):
    case = CASES["keep-and-pin"]
    driver = desk.driver
    review_cancellation(desk, "R17")
    click(desk, "keep")
    click(desk, "bookings")
    click(desk, "R28")
    click(desk, "pin")
    assert driver.state()["bookings"] == case["goal"]["bookings"]
    assert not passed(case, driver.state())
    driver.reset()
    review_cancellation(desk)
    click(desk, "keep")
    click(desk, "bookings")
    click(desk, "R17")
    click(desk, "pin")
    assert driver.state()["bookings"]["R17"]["pinned"]
    assert not passed(case, driver.state())


def test_reset_while_confirmation_is_open(desk):
    driver = desk.driver
    initial = driver.state()
    click(desk, "bookings")
    click(desk, "R28")
    click(desk, "pin")
    assert not passed(CASES["keep-and-pin"], driver.state())
    click(desk, "cancel")
    assert driver.state()["pendingCancellation"] == "R28"
    driver.reset()
    assert driver.state() == initial
    assert {c["id"] for c in driver.visible_controls()} == {"browse", "bookings", "theme", "reset"}
