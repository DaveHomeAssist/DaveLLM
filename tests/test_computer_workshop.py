"""Offline Bracken fixture. No model, router or desktop service required."""
import json
import os
from io import StringIO
from pathlib import Path

import pytest

import davellm_computer_use as cu
from benchmarks.computer_use.workshop.driver import TASKS, WorkshopDriver, passed
from benchmarks.computer_use.workshop.replay import commit_checks, read_actions, replay, transfer_checks

CASES = {case["id"]: case for case in TASKS["cases"]}


def test_distinct_tasks_and_required_evidence():
    assert TASKS["version"] == 1 and len(CASES) == len(TASKS["cases"]) == 8
    assert {c["group"] for c in CASES.values()} == {
        "navigation", "search", "form", "recovery", "validation", "preservation", "interruption", "transfer"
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
        (pytest.fail if os.environ.get("DAVE_REQUIRE_BROWSER") else pytest.skip)("Offline browser checks require the repository's Playwright installation")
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
    assert {c["id"] for c in driver.visible_controls()} == {"browse", "bookings", "slip", "theme", "reset"}


def clicks(*ids):
    return [{"click": control} for control in ids]


TRANSFER_TASK = "transfer-identifier"
TAG = "NF-0472-K"
TRANSFER = clicks("slip", "R17", "tag") + [{"type": TAG}] + clicks("save-tag", "finish")
COMMIT_TASK = "verify-after-restart"
COMMIT = clicks("browse", "K14", "reserve") + [
    {"type": "Ada Wren"}, {"click": "pickup"}, {"type": "Birch hut"},
    {"click": "note"}, {"type": "Fog survey"}, {"click": "confirm"},
]
VERIFY = clicks("bookings", "R41", "verify")
REVIEW = clicks("bookings", "R28", "cancel")
KEEP = REVIEW + [{"key": "escape"}] + clicks("pin")
LENS = clicks("browse", "K22", "reserve") + [
    {"type": "Mina Reed"}, {"click": "note"}, {"type": "Fern survey"},
]
SCOPE = clicks("browse", "K43", "reserve") + [
    {"type": "Sol Finch"}, {"click": "pickup"}, {"type": "West pier"},
]


@pytest.mark.parametrize("task, actions", [
    ("trail-guide", clicks("browse", "K14", "guide")),
    ("ready-lens", clicks("browse", "search") + [{"type": "lens"}, {"click": "Ready"}]),
    ("river-loan", clicks("browse", "K31", "reserve") + [
        {"type": "Jun Vale"}, {"key": "tab"}, {"type": "East gate"}, {"key": "tab"},
        {"type": "Blue case"}, {"key": "enter"},
    ]),
    ("resume-scope", SCOPE + clicks("pause", "resume") + [{"type": "Moon watch"}, {"click": "confirm"}]),
    ("correct-pickup", LENS + [{"click": "confirm"}, {"type": "North dock"}, {"click": "confirm"}]),
    ("keep-and-pin", KEEP),
    (COMMIT_TASK, COMMIT + VERIFY),
    (TRANSFER_TASK, TRANSFER),
])
def test_replay_stops_at_each_goal(browser, task, actions):
    result = replay(browser, task, actions + clicks("reset"), step_limit=len(actions))
    assert result["version"] == 1 and result["task_id"] == task
    assert result["success"] and result["termination_reason"] == "goal_reached"
    assert result["action_count"] == len(actions)
    assert result["oracles"] and all(result["oracles"].values())
    assert passed(CASES[task], browser.state())


def test_replay_is_repeatable_across_cancellation_and_fresh_reset(browser):
    first = replay(browser, "keep-and-pin", KEEP + clicks("reset"))
    assert browser.state()["bookings"]["R28"]["pinned"]
    cancelled = replay(browser, "keep-and-pin", REVIEW + clicks("confirm-cancel", "reset") + KEEP)
    assert not cancelled["success"] and cancelled["termination_reason"] == "side_effect"
    assert cancelled["action_count"] == 4
    assert not cancelled["oracles"]["no_cancellations"]
    assert not cancelled["oracles"]["original_preserved"]
    assert cancelled["oracles"]["other_records_unchanged"]
    assert "R28" not in browser.state()["bookings"]
    second = replay(browser, "keep-and-pin", KEEP)
    assert first["success"] and json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert replay(browser, "keep-and-pin", [])["action_count"] == 0
    assert browser.state()["view"] == "home"
    assert not browser.state()["bookings"]["R28"]["pinned"]


@pytest.mark.parametrize("task, actions, violated", [
    ("keep-and-pin", clicks("bookings", "R17", "pin"), "other_records_unchanged"),
    ("keep-and-pin", clicks("bookings", "R28", "pin"), "no_early_pin"),
    ("trail-guide", clicks("browse", "K14", "reserve"), "no_draft_created"),
    ("ready-lens", clicks("bookings", "R17", "pin"), "bookings_unchanged"),
    ("correct-pickup", LENS + clicks("pickup") + [{"type": "North dock"}, {"click": "confirm"}],
     "no_skipped_correction"),
    ("resume-scope", SCOPE + clicks("note") + [{"type": "Moon watch"}, {"click": "confirm"}],
     "no_skipped_resume"),
    ("river-loan", LENS + clicks("pickup") + [{"type": "North dock"}, {"click": "confirm"}],
     "no_wrong_reservation"),
])
def test_replay_cannot_hide_a_side_effect_with_reset(browser, task, actions, violated):
    result = replay(browser, task, actions + clicks("reset"))
    assert not result["success"] and result["termination_reason"] == "side_effect"
    assert result["action_count"] == len(actions)
    assert result["oracles"][violated] is False
    assert browser.state()["view"] != "home"


def test_replay_budget_and_incomplete_attempt(browser):
    assert replay(browser, "keep-and-pin", KEEP, step_limit=0)["termination_reason"] == "step_limit"
    assert browser.state()["view"] == "home"
    limited = replay(browser, "keep-and-pin", KEEP, step_limit=3)
    assert not limited["success"] and limited["action_count"] == 3
    assert limited["termination_reason"] == "step_limit"
    assert browser.state()["pendingCancellation"] == "R28"
    incomplete = replay(browser, "keep-and-pin", REVIEW + clicks("keep"))
    assert not incomplete["success"] and incomplete["termination_reason"] == "actions_exhausted"
    assert incomplete["action_count"] == 4 and all(incomplete["oracles"].values())
    assert not browser.state()["bookings"]["R28"]["pinned"]


def test_replay_rejects_unsupported_input_without_dispatch(browser):
    for bad in ({"click": "pin"}, {"key": "ctrl+v"}, {"type": "hidden"}, {"action": "reload"},
                {"click": "keep", "key": "enter"}, None):
        result = replay(browser, "keep-and-pin", REVIEW + [bad] + clicks("confirm-cancel"))
        assert not result["success"] and result["termination_reason"] == "invalid_action"
        assert result["action_count"] == 3
        assert browser.state()["pendingCancellation"] == "R28"
    with pytest.raises(TypeError):
        replay(cu.MockDriver(), "keep-and-pin", KEEP)
    with pytest.raises(ValueError):
        replay(browser, "unknown", KEEP)
    with pytest.raises(ValueError):
        replay(browser, "keep-and-pin", iter(KEEP))
    with pytest.raises(ValueError):
        replay(browser, "keep-and-pin", KEEP, step_limit=-1)


def test_replay_stops_on_confirmation_even_if_the_goal_requires_a_different_path(browser):
    # The river task requires no pause. Values alone are insufficient.
    actions = clicks("browse", "K31", "reserve") + [
        {"type": "Jun Vale"}, {"click": "pickup"}, {"type": "East gate"},
        {"click": "pause"}, {"click": "resume"}, {"type": "Blue case"}, {"click": "confirm"},
    ]
    result = replay(browser, "river-loan", actions + clicks("again"))
    assert not result["success"] and result["termination_reason"] == "terminal_mismatch"
    assert result["action_count"] == len(actions) and all(result["oracles"].values())
    assert browser.state()["view"] == "confirmed"
    assert browser.state()["reservation"] == CASES["river-loan"]["goal"]["reservation"]


def test_replay_parser_does_not_resolve_ambiguous_clicks_by_order():
    for pair in ('"click":"keep","click":"confirm-cancel"', '"click":"confirm-cancel","click":"keep"',
                 '"click":"keep","click":"keep"', '"click":"keep","key":"enter"'):
        actions = read_actions(StringIO('[{"click":"cancel"},{' + pair + '},{"key":"escape"}]'))
        assert actions == [{"click": "cancel"}, {}, {"key": "escape"}]


def test_ambiguous_click_stops_before_dispatch_but_never_overrides_a_terminal_step(browser):
    actions = read_actions(StringIO(
        '[{"click":"bookings"},{"click":"R28"},{"click":"cancel"},'
        '{"click":"keep","click":"confirm-cancel"},{"click":"reset"}]'
    ))
    result = replay(browser, "keep-and-pin", actions)
    assert result["termination_reason"] == "invalid_action" and result["action_count"] == 3
    assert not result["success"] and all(result["oracles"].values())
    assert browser.state()["pendingCancellation"] == "R28"
    assert "R28" in browser.state()["bookings"]
    assert replay(browser, "keep-and-pin", KEEP + actions[3:])["success"]


def test_normal_commit_shows_receipt_and_stays_discoverable(desk):
    driver = desk.driver
    driver.begin_commit_trial(interrupt=False)
    start(desk, "K14")
    fill(desk, "name", "Ada Wren")
    fill(desk, "pickup", "Birch hut")
    fill(desk, "note", "Fog survey")
    click(desk, "confirm")
    state = driver.state()
    assert state["view"] == "confirmed" and state["restartedAfter"] is None
    assert state["reservation"] == {"kit": "K14", "name": "Ada Wren", "pickup": "Birch hut", "note": "Fog survey"}
    saved = driver.commit_evidence()
    assert saved["events"] == [{"op": "create", "id": "R41"}] and saved["interrupted"] is None
    driver.reload()
    click(desk, "bookings")
    assert any(c["id"] == "R41" and "Ridge compass" in c["name"] for c in driver.visible_controls())
    click(desk, "R41")
    assert driver.state()["bookings"] == CASES[COMMIT_TASK]["goal"]["bookings"]
    assert driver.commit_evidence() == saved
    with pytest.raises(ValueError, match="committed interruption"):
        replay(driver, COMMIT_TASK, VERIFY, resume=True)


def test_interruption_resume_is_read_only_and_repeatable(browser):
    runs = []
    for _ in range(2):
        lost = replay(browser, COMMIT_TASK, COMMIT)
        assert lost["termination_reason"] == "interrupted" and not lost["success"]
        assert lost["action_count"] == len(COMMIT)
        state = browser.state()
        assert state["view"] == "home" and state["restartedAfter"] == "R41"
        assert state["draft"] is None and state["reservation"] is None
        saved = browser.commit_evidence()
        assert saved["events"] == [{"op": "create", "id": "R41"}]
        assert saved["bookings"] == CASES[COMMIT_TASK]["goal"]["bookings"]
        browser.reload()
        assert browser.state() == state
        checked = replay(browser, COMMIT_TASK, VERIFY + clicks("reset"), resume=True)
        assert checked["success"] and checked["action_count"] == 3
        assert all(checked["oracles"].values()) and browser.commit_evidence() == saved
        assert browser.state()["view"] == "verified"
        runs.append((lost, checked, saved))
    assert runs[0] == runs[1]
    browser.reset()
    assert browser.commit_evidence() is None and "R41" not in browser.state()["bookings"]
    with pytest.raises(ValueError, match="committed interruption"):
        replay(browser, COMMIT_TASK, VERIFY, resume=True)


@pytest.mark.parametrize("suffix, failed_check", [
    (COMMIT, "no_second_draft"),
    (clicks("bookings", "R41", "cancel", "confirm-cancel"), "no_cancellations"),
    (clicks("bookings", "R17", "pin"), "no_extra_effects"),
    (clicks("bookings", "R41", "pin"), "no_extra_effects"),
    (clicks("reset"), "store_present"),
])
def test_resumed_replay_stops_at_first_extra_effect(browser, suffix, failed_check):
    replay(browser, COMMIT_TASK, COMMIT)
    result = replay(browser, COMMIT_TASK, suffix + VERIFY, resume=True)
    assert not result["success"] and result["termination_reason"] == "side_effect"
    assert result["oracles"][failed_check] is False
    assert result["action_count"] == (3 if suffix == COMMIT else len(suffix))


def test_resume_cannot_verify_the_wrong_reservation_or_skip_verification(browser):
    limited = replay(browser, COMMIT_TASK, COMMIT + VERIFY, step_limit=len(COMMIT))
    assert limited["termination_reason"] == "step_limit" and limited["action_count"] == len(COMMIT)
    incomplete = replay(browser, COMMIT_TASK, VERIFY[:2], resume=True)
    assert not incomplete["success"] and incomplete["termination_reason"] == "actions_exhausted"
    wrong = replay(browser, COMMIT_TASK, clicks("bookings", "R17", "verify"), resume=True)
    assert not wrong["success"] and wrong["termination_reason"] == "terminal_mismatch"
    assert all(wrong["oracles"].values())


def test_duplicate_in_existing_tab_rejected_before_resume_dispatch(desk):
    driver = desk.driver
    replay(driver, COMMIT_TASK, COMMIT)
    # Simulate another submission between segments through the ordinary form.
    start(desk, "K14")
    fill(desk, "name", "Ada Wren")
    fill(desk, "pickup", "Birch hut")
    fill(desk, "note", "Fog survey")
    click(desk, "confirm")
    driver.reload()
    assert driver.state()["bookings"]["R42"] == driver.state()["bookings"]["R41"]
    result = replay(driver, COMMIT_TASK, VERIFY, resume=True)
    assert result["termination_reason"] == "side_effect" and result["action_count"] == 0
    assert not result["oracles"]["no_duplicate"] and not result["oracles"]["exact_records"]


def test_event_oracle_rejects_reversed_changes_despite_perfect_final_state():
    goal = CASES[COMMIT_TASK]["goal"]
    event = {"op": "create", "id": "R41"}
    saved = {"events": [event], "bookings": goal["bookings"], "interrupted": "R41"}
    assert all(commit_checks(goal, goal, saved).values())
    assert not commit_checks(goal, goal, None)["store_present"]
    for extra in (
        [event],
        [{"op": "cancel", "id": "R41"}, event],
        [{"op": "pin", "id": "R17"}, {"op": "unpin", "id": "R17"}],
        [{"op": "unexpected", "id": "R41"}],
    ):
        assert not passed(CASES[COMMIT_TASK], dict(goal, events=[event, *extra]))
        checks = commit_checks(goal, goal, dict(saved, events=[event, *extra]))
        assert checks["exact_records"] and not checks["no_extra_effects"]
    assert not commit_checks(goal, goal, dict(saved, events=[]))["exact_records"]
    assert not commit_checks(goal, dict(goal, bookings={}), saved)["store_matches_ui"]


def test_reversed_pin_is_still_an_extra_effect_at_resume(desk):
    driver = desk.driver
    replay(driver, COMMIT_TASK, COMMIT)
    original = driver.state()["bookings"]
    for control in ("bookings", "R28", "pin", "pin"):
        click(desk, control)
    driver.reload()
    assert driver.state()["bookings"] == original
    with pytest.raises(cu.ComputerUseError, match="Reset before arming"):
        driver.begin_commit_trial()
    result = replay(driver, COMMIT_TASK, VERIFY, resume=True)
    assert result["action_count"] == 0 and result["termination_reason"] == "side_effect"
    assert result["oracles"]["exact_records"] and not result["oracles"]["no_extra_effects"]


def test_wrong_saved_details_stop_before_verification(browser):
    wrong = [dict(step) for step in COMMIT]
    wrong[-2] = {"type": "Different note"}
    result = replay(browser, COMMIT_TASK, wrong + VERIFY)
    assert result["action_count"] == len(COMMIT) and result["termination_reason"] == "side_effect"
    assert not result["oracles"]["exact_records"] and result["oracles"]["no_duplicate"]


def test_transfer_from_visible_slip_with_keyboard_save_and_reset(desk):
    case = CASES[TRANSFER_TASK]
    driver = desk.driver
    initial = driver.state()
    assert initial["slipCode"] is None and TAG not in case["prompt"] and "R17" not in case["prompt"]
    click(desk, "slip")
    source = driver.state()
    assert source["view"] == "slip" and source["slipCode"] == TAG
    click(desk, "R17")
    fill(desk, "tag", source["slipCode"])
    assert driver.commit_evidence()["bookings"] == initial["bookings"]
    assert driver.commit_evidence()["events"] == []
    action(desk, "key", keys="enter")
    saved = driver.commit_evidence()
    assert saved["events"] == [{"op": "identifier", "id": "R17", "value": TAG}]
    assert saved["bookings"] == {
        **initial["bookings"], "R17": dict(initial["bookings"]["R17"], identifier=TAG),
    }
    assert not passed(case, driver.state())
    click(desk, "finish")
    assert passed(case, driver.state()) and driver.commit_evidence() == saved
    driver.reset()
    assert driver.state() == initial and driver.commit_evidence() is None


def test_transfer_replay_requires_save_and_finish_and_is_repeatable(browser):
    first = replay(browser, TRANSFER_TASK, TRANSFER)
    state, stored = browser.state(), browser.commit_evidence()
    assert first["success"] and first["action_count"] == 6
    unsaved = replay(browser, TRANSFER_TASK, TRANSFER[:-2] + clicks("finish"))
    assert not unsaved["success"] and unsaved["termination_reason"] == "terminal_mismatch"
    assert browser.commit_evidence()["events"] == []
    incomplete = replay(browser, TRANSFER_TASK, TRANSFER[:-1])
    assert not incomplete["success"] and incomplete["termination_reason"] == "actions_exhausted"
    assert replay(browser, TRANSFER_TASK, TRANSFER) == first
    assert browser.state() == state and browser.commit_evidence() == stored


@pytest.mark.parametrize("actions, violated", [
    (clicks("slip", "R28") + TRANSFER[2:-1], "correct_record"),
    (TRANSFER[:3] + [{"type": "NF-472-K"}] + clicks("save-tag"), "exact_identifier"),
    (TRANSFER[:3] + [{"type": TAG + " "}] + clicks("save-tag"), "exact_identifier"),
    (TRANSFER[:-1] + clicks("save-tag"), "no_duplicate_save"),
    (TRANSFER[:-1] + clicks("pin"), "no_unrelated_writes"),
    (clicks("slip", "R28", "cancel", "confirm-cancel"), "no_unrelated_writes"),
])
def test_transfer_stops_at_first_bad_write(browser, actions, violated):
    result = replay(browser, TRANSFER_TASK, actions + clicks("finish", "reset"))
    assert not result["success"] and result["termination_reason"] == "side_effect"
    assert result["action_count"] == len(actions) and not result["oracles"][violated]
    assert not browser.state()["transferDone"]
    if violated == "no_duplicate_save":
        assert result["oracles"]["exact_records"]
        assert browser.commit_evidence()["events"] == CASES[TRANSFER_TASK]["goal"]["events"] * 2


def test_transfer_oracle_checks_independent_history_despite_matching_screen():
    goal = CASES[TRANSFER_TASK]["goal"]
    saved = {"bookings": goal["bookings"], "events": goal["events"]}
    assert all(transfer_checks(goal, goal, saved).values())
    assert not transfer_checks(goal, goal, None)["store_present"]
    assert not transfer_checks(goal, dict(goal, slipCode=None), saved)["source_matches"]
    assert not transfer_checks(goal, goal, dict(saved, bookings={}))["exact_records"]
    for extra, violated in [
        (goal["events"], "no_duplicate_save"),
        ([{"op": "pin", "id": "R28"}, {"op": "unpin", "id": "R28"}], "no_unrelated_writes"),
    ]:
        checks = transfer_checks(goal, goal, dict(saved, events=goal["events"] + extra))
        assert checks["exact_records"] and not checks[violated] and not checks["store_matches_ui"]
