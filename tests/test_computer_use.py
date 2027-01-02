"""Computer Use runs through the API: approval, Stop, pause, limits, recovery and per-run records."""

import asyncio
import json
import re
import threading
import time

import httpx
import numpy as np
import pytest
import respx

from conftest import TEST_NODE_URL
import davellm_computer_loop as loop
import davellm_computer_use as computer_use
from davellm_computer_use import (
    ActionGate, Frame, MockDriver, MonitorInfo, StoppedError, UnavailableDriver,
    configure_runtime, map_point, run_computer_tool, scale_rgb,
)
from test_api_contracts import AUTH, ollama_chat_json
from test_notion_tools import _persistent_loop


MODEL = "qwen3.5:9b"


def inventory(mock, capabilities=("completion", "vision", "tools")):
    mock.get(f"{TEST_NODE_URL}/api/tags").mock(return_value=httpx.Response(
        200, json={"models": [{"name": MODEL, "model": MODEL}]},
    ))
    mock.post(f"{TEST_NODE_URL}/api/show").mock(return_value=httpx.Response(
        200, json={"capabilities": list(capabilities)},
    ))


def load_computer(router_factory, monkeypatch, driver="mock", clicks="accurate"):
    monkeypatch.setenv("DAVE_ENABLE_COMPUTER_USE", "true")
    monkeypatch.setenv("DAVE_COMPUTER_USE_DRIVER", driver)
    router, client, data = router_factory(tools=True)
    loop.SESSIONS.clear()
    router.CLICK_CHECKS.clear()
    if clicks == "accurate":  # the click check has its own tests
        router.CLICK_CHECKS[(TEST_NODE_URL, MODEL)] = loop.ClickCheck("grid", 4, 4)
    return router, client, data


def call(name, arguments, call_id=None):
    return {"id": call_id or f"call_{time.monotonic_ns()}", "function": {"name": name, "arguments": arguments}}


def reply(*calls, content=""):
    return ollama_chat_json(content, message={"role": "assistant", "content": content, "tool_calls": list(calls)})


CLICK = {"x": 500, "y": 250, "intent": "routine", "target": "Notes"}
ENTER = {"keys": "enter", "intent": "send", "target": "Send"}


class Live:
    """One client, one mock desktop, and a scripted model."""

    def __init__(self, client, mock, replies, delay=0.0):
        self.client, self.mock, self.requests, self.replies, self.delay = client, mock, [], list(replies), delay
        self.answered = 0
        self.may_answer = threading.Event()  # clear it to hold the model's reply back
        self.may_answer.set()
        inventory(mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=self.answer)

    async def answer(self, request):
        self.requests.append(json.loads(request.content))
        await asyncio.sleep(self.delay)
        while not self.may_answer.is_set():
            await asyncio.sleep(0.01)
        self.answered += 1
        return self.replies.pop(0) if self.replies else ollama_chat_json("All done.")

    def start(self, mode="live", status=200, **options):
        response = self.client.post("/computer/runs", headers=AUTH, json={
            "prompt": "Do the task", "node_id": "node-test", "model": MODEL, "mode": mode, **options})
        assert response.status_code == status, response.text
        return response.json() if status != 200 else response.json()["run_id"]

    def get(self, run_id):
        response = self.client.get(f"/computer/runs/{run_id}", headers=AUTH)
        assert response.status_code == 200, response.text
        return response.json()

    def post(self, path, body=None, status=200):
        response = self.client.post(path, headers=AUTH, json=body or {})
        assert response.status_code == status, response.text
        return response.json()

    def wait(self, run_id, *wanted, timeout=8.0):
        deadline, last = time.monotonic() + timeout, None
        while time.monotonic() < deadline:
            last = self.get(run_id)
            if last["status"] in wanted:
                return last
            time.sleep(0.02)
        raise AssertionError(f"wanted {wanted}, got {last['status']}: {last['reason']}")

    def decide(self, run_id, decision="approve", status=200):
        pending = self.get(run_id)["pending"]
        body = {key: pending[key] for key in ("call_id", "digest", "definition_fingerprint", "permission", "nonce")}
        return self.post(f"/computer/runs/{run_id}/decisions", {**body, "decision": decision}, status)

    def events(self, run_id):
        return self.client.get(f"/computer/runs/{run_id}/events", headers=AUTH).json()["events"]

    @property
    def actions(self):
        return computer_use.RUNTIME.driver.actions


@pytest.fixture
def live(router_factory, monkeypatch):
    """Start with `live(replies, ...)`; every run is stopped before the client closes."""
    opened = []
    # The made-up desktop changes at once. Tests of the waiting itself set their own pace.
    monkeypatch.setattr(loop, "SETTLE_LOOK_SECONDS", 0.02)

    def begin(replies=(), delay=0.0, **kwargs):
        router, client, _ = load_computer(router_factory, monkeypatch, **kwargs)
        mock = respx.mock(assert_all_called=False)
        mock.start()
        running = _persistent_loop(client)
        running.__enter__()
        session = Live(client, mock, replies, delay)
        session.router = router
        # What the desktop says is under every point, unless a test says otherwise.
        computer_use.RUNTIME.driver.controls = [{"box": (0, 0, 9999, 9999), "name": "Notes", "role": "button"}]
        opened.append((session, mock, running))
        return session

    yield begin
    for session, mock, running in opened:
        session.client.post("/computer/stop", headers=AUTH)
        time.sleep(0.05)
        running.__exit__(None, None, None)
        mock.stop()


# Coordinates and capture ------------------------------------------------------------------------

def frame_150():
    monitor = MonitorInfo(0, "Primary", 0, 0, 1920, 1080, 144, 1.5, True)
    return Frame(monitor, 1920, 1080, 1280, 720, b"", 0.0)


def test_grid_and_scaled_coordinates_map_and_clamp():
    frame = frame_150()
    assert map_point(0, 0, frame, "grid") == (0, 0)
    assert map_point(500, 500, frame, "grid") == (960, 540)
    assert map_point(1000, 1000, frame, "grid") == (1919, 1079)
    assert map_point(1279, 719, frame, "scaled") == (1918, 1078)
    assert map_point(640, 360, frame, "scaled") == (960, 540)


def test_second_monitor_origin_is_preserved():
    monitor = MonitorInfo(1, "Secondary", 1920, 0, 1280, 720, 96, 1.0, False)
    frame = Frame(monitor, 1280, 720, 1280, 720, b"", 0.0)
    assert map_point(10, 20, frame, "scaled") == (1930, 20)
    assert map_point(0, 0, frame, "grid") == (1920, 0)


def test_scale_rgb_caps_the_long_edge():
    rgb = bytes([10, 20, 30]) * (2000 * 1000)
    scaled, width, height = scale_rgb(rgb, 2000, 1000, 1280)
    assert (width, height) == (1280, 640)
    assert len(scaled) == width * height * 3


def test_mock_driver_records_actions_and_unavailable_driver_never_raises_on_capability():
    driver = MockDriver()
    assert driver.capability()["available"] is True
    assert len(driver.monitors()) == 2
    assert driver.capture(0).png.startswith(b"\x89PNG")
    gate = ActionGate()
    driver.click(10, 20, "left", 1, gate, gate.token())
    assert driver.actions[-1]["x"] == 10
    unavailable = UnavailableDriver("Desktop control is not available on this host")
    assert unavailable.capability()["available"] is False
    with pytest.raises(Exception, match="not available"):
        unavailable.capture()


def test_stop_prevents_later_mock_actions():
    runtime = configure_runtime(True, "mock")
    runtime.capture()
    runtime.driver.hold, runtime.driver.entered = threading.Event(), threading.Event()
    errors = []

    def worker():
        try:
            run_computer_tool("computer.type", {"text": "abcdef"})
        except StoppedError as exc:
            errors.append(str(exc))

    thread = threading.Thread(target=worker)
    thread.start()
    assert runtime.driver.entered.wait(2)
    runtime.stop()
    runtime.driver.hold.set()
    thread.join(2)
    assert thread.is_alive() is False
    assert runtime.driver.typed == ""
    assert errors == ["Computer Use stopped"]


# Starting a run ----------------------------------------------------------------------------------

def test_computer_routes_require_auth_and_the_opt_in(router_factory, monkeypatch):
    _, disabled, _ = router_factory(tools=True)
    assert disabled.get("/computer/status").status_code == 401
    assert disabled.post("/computer/stop").status_code == 401
    assert disabled.get("/computer/status", headers=AUTH).json()["enabled"] is False
    assert disabled.post("/computer/runs", headers=AUTH, json={
        "prompt": "look", "node_id": "node-test", "model": MODEL,
    }).status_code == 403

    router, client, _ = load_computer(router_factory, monkeypatch)
    assert "computer.click" in router.HARNESS_REGISTRY.public_catalog()
    ready = client.get("/computer/status", headers=AUTH).json()
    assert ready["enabled"] is True
    assert ready["capability"]["driver"] == "mock"
    assert ready["active_run_id"] is None


@pytest.mark.parametrize("capabilities, missing", [
    (("completion", "vision"), "tools"), (("completion", "tools"), "vision"),
])
def test_a_model_without_both_vision_and_tools_is_refused_before_the_run(router_factory, monkeypatch, capabilities, missing):
    _, client, _ = load_computer(router_factory, monkeypatch)
    with respx.mock(assert_all_called=False) as mock:
        inventory(mock, capabilities)
        chat = mock.post(f"{TEST_NODE_URL}/api/chat")
        denied = client.post("/computer/runs", headers=AUTH, json={
            "prompt": "look", "node_id": "node-test", "model": MODEL, "mode": "observe"})
        assert not chat.called
    assert denied.status_code == 409
    assert missing in denied.json()["detail"] and "qwen3.5" in denied.json()["detail"]
    assert loop.active_session() is None


def test_an_unavailable_desktop_is_refused_in_plain_words(router_factory, monkeypatch):
    _, client, _ = load_computer(router_factory, monkeypatch, driver="unavailable")
    with respx.mock(assert_all_called=False) as mock:
        inventory(mock)
        blocked = client.post("/computer/runs", headers=AUTH, json={
            "prompt": "click", "node_id": "node-test", "model": MODEL, "mode": "step"})
    assert blocked.status_code == 409
    assert "disabled" in blocked.json()["detail"].lower()


def test_only_one_run_holds_the_desktop(live):
    session = live([reply(call("computer.key", ENTER))])
    first = session.start(monitor=0)
    session.wait(first, "waiting_approval")
    refused = session.start(status=409, monitor=1)
    assert "already" in refused["detail"]
    assert session.get(first)["frame"]["monitor"] == 0
    assert computer_use.RUNTIME.gate.stopped is False
    session.post(f"/computer/runs/{first}/stop")
    second = session.start()
    assert session.wait(second, "completed")["history"] == []


def test_stop_pressed_before_the_run_begins_keeps_it_from_beginning(live, monkeypatch):
    session = live([])
    check = session.router._require_computer_model

    async def slow_check(node, model):
        await check(node, model)
        loop.stop_active_session()

    monkeypatch.setattr(session.router, "_require_computer_model", slow_check)
    assert "before it began" in session.start(status=409)["detail"]
    assert loop.active_session() is None and session.requests == []


# Modes and approval --------------------------------------------------------------------------------

def test_observe_run_captures_a_frame_and_completes(live):
    session = live([reply(call("computer.screenshot", {})), ollama_chat_json("The mock desktop is idle.")])
    run_id = session.start("observe")
    final = session.wait(run_id, "completed")
    assert final["summary"] == "The mock desktop is idle."
    assert final["finished"] is True and final["can_continue"] is False
    frame = session.client.get(f"/computer/runs/{run_id}/frame", headers=AUTH)
    assert frame.content.startswith(b"\x89PNG")
    assert any(event["kind"] == "frame" for event in session.events(run_id))


def test_step_mode_asks_for_every_input_and_approval_runs_it(live):
    session = live([reply(call("computer.click", CLICK), content="Open Notes.")])
    run_id = session.start("step")
    waiting = session.wait(run_id, "waiting_approval")
    assert waiting["pending"]["tool_name"] == "computer.click" and session.actions == []
    session.decide(run_id)
    assert session.wait(run_id, "completed")["history"][0]["status"] == "done"
    assert [item["action"] for item in session.actions] == ["click"]


def test_live_auto_runs_a_routine_click_and_asks_before_send(live):
    session = live([reply(call("computer.click", CLICK)), reply(call("computer.key", ENTER))])
    run_id = session.start()
    waiting = session.wait(run_id, "waiting_approval")
    assert [item["action"] for item in session.actions] == ["click"]
    assert waiting["pending"]["consequential"] is True
    assert "Send" in waiting["pending"]["preview"]


@pytest.mark.parametrize("arguments", [
    {"x": 900, "y": 700, "target": "Send"},
    {"x": 900, "y": 700, "target": "Send", "intent": "routine"},
    {"x": 900, "y": 700, "target": "Pay now", "intent": "purchase"},
])
def test_live_auto_never_clicks_send_or_pay_by_itself(live, arguments):
    session = live([reply(call("computer.click", arguments))])
    session.wait(session.start(), "waiting_approval")
    assert session.actions == []


def test_live_auto_asks_when_the_real_control_is_not_what_the_model_said(live):
    session = live([reply(call("computer.click", CLICK))])
    computer_use.RUNTIME.driver.controls = [{"box": (0, 0, 1920, 1080), "name": "Send now", "role": "button"}]
    waiting = session.wait(session.start(), "waiting_approval")
    assert "Send now" in waiting["pending"]["preview"]
    assert session.actions == []


def test_approving_returns_at_once_instead_of_waiting_for_the_next_model_call(live):
    session = live([reply(call("computer.click", CLICK))])
    run_id = session.start("step")
    session.wait(run_id, "waiting_approval")
    before, session.delay = session.answered, 20
    answer = session.decide(run_id)
    assert session.answered == before, "approving waited for the model"
    assert answer["status"] == "running" and answer["pending"] is None


def test_rejecting_ends_the_run_with_a_reason_and_can_continue(live):
    session = live([reply(call("computer.click", CLICK))])
    run_id = session.start("step")
    session.wait(run_id, "waiting_approval")
    session.decide(run_id, "reject")
    ended = session.wait(run_id, "approval_rejected")
    assert ended["reason"] and ended["can_continue"] is True and session.actions == []


def test_a_waiting_approval_is_announced_once(live):
    session = live([reply(call("computer.key", ENTER))])
    run_id = session.start()
    session.wait(run_id, "waiting_approval")
    time.sleep(0.5)
    assert [event["kind"] for event in session.events(run_id)].count("approval") == 1


def test_status_is_running_while_the_next_model_call_runs(live):
    session = live([reply(call("computer.click", CLICK))], delay=0.4)
    run_id = session.start()
    seen = set()
    while (state := session.get(run_id))["status"] != "completed":
        seen.add(state["status"])
        time.sleep(0.02)
    assert seen == {"running"}


def test_typed_text_goes_to_the_app_and_not_to_davellm_after_approve(live):
    session = live([reply(call("computer.type", {"text": "milk", "intent": "routine", "target": "Notes"}))])
    driver = computer_use.RUNTIME.driver
    driver.focused = "Notes"
    run_id = session.start("step")
    session.wait(run_id, "waiting_approval")
    driver.focused = "Live · DaveLLM"
    session.decide(run_id)
    session.wait(run_id, "completed")
    assert (driver.focused, driver.typed) == ("Notes", "milk")


@pytest.mark.parametrize("name, args", [("computer.click", CLICK), ("computer.key", ENTER)])
def test_approval_cannot_follow_a_replacement_control_after_refocus(live, name, args):
    session = live([reply(call(name, args)), reply(call("computer.click", CLICK))])
    driver = computer_use.RUNTIME.driver
    driver.focused = "Notes"
    control = {"name": "Notes", "role": "button", "id": "private identity", "bounds": (0, 0, 1200, 600)}
    driver.focused_control = lambda: control
    driver.control_at = lambda x, y: control
    run_id = session.start("step")
    first = session.wait(run_id, "waiting_approval")
    driver.focused = "Live · DaveLLM"
    control["id"] = "replacement"
    session.decide(run_id)
    ended = session.wait(run_id, "error", "completed", "waiting_approval")
    assert [action["action"] for action in driver.actions] == ["focus"]
    assert ended["status"] == "error" and ended["can_continue"] and "review" in ended["reason"]
    assert ended["history"][0]["status"] == "failed" and len(session.requests) == 1
    assert "private identity" not in json.dumps([first, ended, session.events(run_id)])


def test_auto_checks_at_the_last_batch_and_continue_needs_fresh_approval(live):
    session = live([reply(call("computer.click", CLICK)) for _ in range(2)])
    driver = computer_use.RUNTIME.driver
    original = driver._commit

    def replace_before_delivery(*args):
        driver.controls[0]["id"] = "new"
        original(*args)

    driver._commit = replace_before_delivery
    run_id = session.start()
    ended = session.wait(run_id, "error", "completed")
    assert ended["status"] == "error" and not driver.actions
    session.post(f"/computer/runs/{run_id}/continue")
    pending = session.wait(run_id, "waiting_approval", "completed")
    assert pending["pending"] and "review" in pending["pending"]["preview"]
    assert not driver.actions and len(session.requests) == 2
    session.decide(run_id)
    assert session.wait(run_id, "completed")["history"][-1]["status"] == "done"
    assert len(driver.actions) == 1


def test_no_focus_read_in_observe_only_mode(live):
    session = live()
    reads = []
    computer_use.RUNTIME.driver.focused_control = lambda: reads.append(1)
    session.wait(session.start("observe"), "completed")
    assert not reads


def test_unavailable_focus_stops_the_run_even_after_approval(live):
    session = live([reply(call("computer.key", ENTER)), reply(call("computer.click", CLICK))])
    computer_use.RUNTIME.driver.focused_control = lambda: {}
    run_id = session.start()
    session.wait(run_id, "waiting_approval")
    session.decide(run_id)
    ended = session.wait(run_id, "error", "completed")
    assert ended["status"] == "error" and "review" in ended["reason"]
    assert not session.actions and len(session.requests) == 1


def test_an_approval_with_missing_target_evidence_cannot_send_input(live):
    session = live([reply(call("computer.click", CLICK))])
    run_id = session.start("step")
    session.wait(run_id, "waiting_approval")
    computer_use.RUNTIME.log.expected = None
    session.decide(run_id)
    ended = session.wait(run_id, "error", "completed")
    assert ended["status"] == "error" and "review" in ended["reason"]
    assert not session.actions


def test_a_timed_out_control_lookup_cannot_be_approved_later(live, monkeypatch):
    session = live([reply(call("computer.click", CLICK))])
    monkeypatch.setattr(loop, "CONTROL_LOOKUP_SECONDS", 0.05)
    driver = computer_use.RUNTIME.driver
    read = driver.control_at
    driver.control_at = lambda x, y: time.sleep(0.2) or read(x, y)
    run_id = session.start("step")
    session.wait(run_id, "waiting_approval")
    time.sleep(0.25)
    session.decide(run_id)
    ended = session.wait(run_id, "error", "completed")
    assert ended["status"] == "error" and "review" in ended["reason"]
    assert not session.actions and len(session.requests) == 1


# One action for each screenshot -----------------------------------------------------------------

def test_later_actions_in_one_reply_are_dropped_and_the_model_is_told(live):
    session = live([reply(call("computer.click", CLICK), call("computer.click", {**CLICK, "x": 900}), call("computer.key", ENTER))])
    session.wait(session.start(), "completed")
    assert [(item["action"], item["x"]) for item in session.actions] == [("click", 960)]
    assert "first" in session.requests[1]["messages"][-1]["content"]


@pytest.mark.parametrize("sent, wanted", [
    ({"x": "[915, 887]"}, (915, 887)), ({"x": "764, 83", "y": 105}, (764, 83)), ({"x": [69, 247], "y": [247, 69]}, (69, 247)),
    ({"x": "[957, 26]", "y": 957}, (957, 26)), ({"x": "512", "y": "[300]"}, (512, 300)), ({"x": [100, 200, 300, 400]}, (200, 300)),
    ({"x": 5, "y": 6}, (5, 6)),
])
def test_points_that_models_write_as_a_pair_are_understood(sent, wanted):
    fixed = loop.repair_arguments("computer.click", sent)
    assert (fixed["x"], fixed["y"]) == wanted


def test_a_point_that_cannot_be_read_is_left_for_the_schema_to_refuse():
    assert loop.repair_arguments("computer.click", {"x": "left", "y": 4}) == {"x": "left", "y": 4}


def test_another_monitor_is_what_the_model_sees_next(live):
    session = live([reply(call("computer.screenshot", {"monitor": 1}))])
    run_id = session.start("observe")
    assert session.wait(run_id, "completed")["frame"]["monitor"] == 1
    assert "monitor 1" in session.requests[1]["messages"][-1]["content"]


# Stop, pause and expiry -----------------------------------------------------------------------------

def test_stop_needs_no_run_id_and_ends_whatever_is_running(live):
    session = live([reply(call("computer.key", ENTER))])
    run_id = session.start()
    session.wait(run_id, "waiting_approval")
    assert session.client.get("/computer/status", headers=AUTH).json()["active_run_id"] == run_id
    assert session.post("/computer/stop") == {"stopped": [run_id]}
    assert computer_use.RUNTIME.gate.stopped is True
    assert session.get(run_id)["status"] == "stopped"
    assert session.client.get("/computer/status", headers=AUTH).json()["active_run_id"] is None
    assert session.post("/computer/stop") == {"stopped": []}


def test_stop_during_a_model_call_is_immediate(live):
    session = live([reply(call("computer.click", CLICK))], delay=2.0)
    run_id = session.start()
    while not session.requests:
        time.sleep(0.01)
    assert session.post(f"/computer/runs/{run_id}/stop")["status"] == "stopped"
    assert session.answered == 0, "Stop waited for the model"
    time.sleep(2.2)
    assert session.answered == 0 and session.actions == []


def test_a_lapsed_approval_ends_the_run_and_stop_and_approve_still_answer(live, monkeypatch):
    session = live([reply(call("computer.key", ENTER))])
    monkeypatch.setattr(loop, "approval_seconds_left", lambda pending: 0.2)
    run_id = session.start()
    session.wait(run_id, "waiting_approval")
    pending = session.get(run_id)["pending"]
    ended = session.wait(run_id, "approval_expired")
    assert "5 minutes" in ended["reason"] and ended["can_continue"] is True
    body = {key: pending[key] for key in ("call_id", "digest", "definition_fingerprint", "permission", "nonce")}
    session.post(f"/computer/runs/{run_id}/decisions", {**body, "decision": "approve"}, status=409)
    session.post(f"/computer/runs/{run_id}/stop")
    assert session.actions == []
    session.wait(session.start(), "completed")


def test_a_pause_longer_than_the_time_limit_does_not_end_the_run(live):
    # Whatever was chosen before the pause is looked at again: you may have used the PC meanwhile.
    session = live([reply(call("computer.click", CLICK)), reply(call("computer.click", CLICK))])
    session.may_answer.clear()  # the reply comes after the pause, however slow the machine is
    run_id = session.start(total_wall_seconds=5.0)  # room for a busy machine
    while not session.requests:  # a pause before this holds the question itself
        time.sleep(0.01)
    session.post(f"/computer/runs/{run_id}/pause")
    session.may_answer.set()
    time.sleep(5.4)
    assert session.get(run_id)["status"] == "paused"
    assert session.actions == []
    session.post(f"/computer/runs/{run_id}/resume")
    session.wait(run_id, "completed")
    assert session.actions and len(session.requests) >= 2


def test_an_approval_that_lapses_during_a_pause_is_asked_again_after_resume(live, monkeypatch):
    session = live([reply(call("computer.key", ENTER)), reply(call("computer.key", ENTER))])
    waits = iter([0.2])
    monkeypatch.setattr(loop, "approval_seconds_left", lambda pending: next(waits, 300.0))
    run_id = session.start()
    session.wait(run_id, "waiting_approval")
    session.post(f"/computer/runs/{run_id}/pause")
    time.sleep(0.4)
    assert session.get(run_id)["status"] == "paused"
    session.post(f"/computer/runs/{run_id}/resume")
    session.wait(run_id, "waiting_approval")
    assert len(session.requests) == 2, "the model should look again before it asks again"


# Limits, failures and Continue -------------------------------------------------------------------------

def test_there_is_no_step_or_time_limit_unless_you_set_one(live):
    session = live([reply(call("computer.click", {**CLICK, "x": index})) for index in range(40)])
    final = session.wait(session.start(), "completed", timeout=90)
    assert len(session.actions) == 40 and len(final["history"]) == 40


def test_a_run_at_its_step_limit_says_so_and_continues_the_same_run(live):
    session = live([reply(call("computer.click", CLICK)), reply(call("computer.click", {**CLICK, "x": 100}))])
    run_id = session.start(step_limit=1)
    ended = session.wait(run_id, "step_limit")
    assert "limit" in ended["reason"] and ended["can_continue"] is True
    session.post(f"/computer/runs/{run_id}/continue")
    session.wait(run_id, "step_limit")
    session.post(f"/computer/runs/{run_id}/continue")
    final = session.wait(run_id, "completed")
    assert [item["screen_x"] for item in final["history"]] == [960, 192]
    contents = [message["content"] for message in session.requests[-1]["messages"]]
    assert any("Do the task" in text for text in contents), "a continued run still knows its task"


def test_a_time_limit_ends_the_run_with_its_own_reason(live):
    session = live([], delay=1.0)
    run_id = session.start(total_wall_seconds=0.3)
    assert "time limit" in session.wait(run_id, "time_limit")["reason"]


def test_a_failed_model_call_says_what_happened(live):
    session = live([httpx.Response(500, json={"error": "boom"})])
    ended = session.wait(session.start(), "model_error")
    assert ended["finished"] is True and "model" in ended["reason"].lower()


def test_an_empty_answer_is_a_failure_not_a_success(live):
    session = live([ollama_chat_json(""), ollama_chat_json("")])
    assert "nothing" in session.wait(session.start(), "model_error")["reason"]


def test_a_locked_screen_ends_the_run_with_that_reason(live):
    session = live([])

    def locked(_monitor=None):
        raise computer_use.ComputerUseError(computer_use.SCREEN_UNAVAILABLE)

    computer_use.RUNTIME.driver.capture = locked
    assert session.wait(session.start(), "error")["reason"] == computer_use.SCREEN_UNAVAILABLE


def test_an_earlier_run_keeps_its_own_record(live):
    session = live([ollama_chat_json("Nothing to do."), reply(call("computer.click", CLICK))])
    first = session.start(monitor=0)
    session.wait(first, "completed")
    second = session.start(monitor=1)
    session.wait(second, "completed")
    assert session.get(first)["history"] == [] and session.get(first)["frame"]["monitor"] == 0
    assert len(session.get(second)["history"]) == 1


def test_long_runs_keep_the_task_and_drop_the_oldest_steps():
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "the task"}]
    for index in range(50):
        messages += [{"role": "assistant", "content": "", "tool_calls": [{"id": str(index)}]},
                     {"role": "tool", "content": "x" * 400, "tool_call_id": str(index)}]
    kept = loop.trim_history(messages, 5000)
    assert kept[:2] == messages[:2] and kept[-1] == messages[-1]
    assert kept[2]["role"] == "assistant", "a tool result never loses the call it answers"
    assert len(json.dumps(kept)) < 7000


# Click check ----------------------------------------------------------------------------------------------

def test_the_practice_picture_looks_like_a_window_and_shows_each_target_once(monkeypatch):
    """Four squares on an empty page let through models that miss by 200 pixels on a real screen."""
    monkeypatch.setattr(loop, "encode_png", lambda rgb, width, height: rgb)
    width, height = loop.PRACTICE_SIZE
    image = np.frombuffer(loop.practice_png(), dtype=np.uint8).reshape(height, width, 3)
    reach = loop.PRACTICE_REACH
    for name, (x, y) in loop.PRACTICE_TARGETS.items():
        same = (image == loop.PRACTICE_COLORS[name]).all(axis=2)
        assert same[y - reach:y + reach, x - reach:x + reach].all() and same.sum() == (2 * reach) ** 2, name
    assert len(np.unique(image.reshape(-1, 3), axis=0)) >= len(loop.PRACTICE_TARGETS) + 6


def aim(scale, offset=0):
    """A model that points at the practice targets on the given scale, `offset` pixels to the right."""
    width, height = loop.PRACTICE_SIZE

    def answer(name):
        x, y = loop.PRACTICE_TARGETS[name]
        x += offset
        point = (x * 1000 / width, y * 1000 / height) if scale == "grid" else (x, y)
        return reply(call("computer.click", {"x": point[0], "y": point[1], "intent": "routine", "target": name}))

    return [answer(name) for name in loop.PRACTICE_TARGETS]


def test_an_accurate_model_is_checked_once_then_clicks_by_itself(live):
    session = live([*aim("grid"), reply(call("computer.click", CLICK))], clicks="unchecked")
    final = session.wait(session.start(), "completed")
    assert final["click_check"] == {"space": "grid", "hits": 4, "targets": 4, "asks": False}
    assert [item["action"] for item in session.actions] == ["click"]
    count = len(session.requests)
    session.wait(session.start(), "completed")
    assert len(session.requests) == count + 1


def test_a_model_that_answers_in_pixels_is_read_in_pixels(live):
    session = live([*aim("scaled"), reply(call("computer.click", {**CLICK, "x": 640, "y": 360}))], clicks="unchecked")
    final = session.wait(session.start(), "completed")
    assert final["click_check"]["space"] == "scaled"
    assert (session.actions[0]["x"], session.actions[0]["y"]) == (960, 540)


def test_a_model_that_misses_asks_before_every_click(live):
    session = live([*aim("grid", offset=120), reply(call("computer.click", CLICK))], clicks="unchecked")
    run_id = session.start()
    waiting = session.wait(run_id, "waiting_approval")
    assert waiting["click_check"]["asks"] is True
    assert "missed" in waiting["pending"]["preview"]
    assert session.actions == []


def test_stop_works_during_the_click_check(live):
    session = live(aim("grid"), delay=0.4, clicks="unchecked")
    run_id = session.start()
    assert session.get(run_id)["status"] == "checking"
    session.post("/computer/stop")
    assert session.get(run_id)["status"] == "stopped"
    time.sleep(0.6)
    assert len(session.requests) <= 2 and session.actions == []


def test_a_chat_tool_run_cannot_touch_the_desktop(router_factory, monkeypatch):
    router, _, _ = load_computer(router_factory, monkeypatch)
    answer = router.HARNESS_REGISTRY.get("computer.click").handler({"x": 1, "y": 1})
    assert "Live view" in answer["error"]
    assert computer_use.RUNTIME.driver.actions == []


def test_dropping_onto_a_risky_control_asks(live):
    session = live([reply(call("computer.drag", {"x": 100, "y": 100, "x2": 900, "y2": 900, "intent": "routine", "target": "notes.txt"}))])
    computer_use.RUNTIME.driver.controls = [{"box": (1500, 800, 1920, 1080), "name": "Recycle Bin", "role": "list item"}]
    assert "Recycle Bin" in session.wait(session.start(), "waiting_approval")["pending"]["preview"]


def test_an_app_that_does_not_answer_is_asked_about(live, monkeypatch):
    session = live([reply(call("computer.click", CLICK))])
    monkeypatch.setattr(loop, "CONTROL_LOOKUP_SECONDS", 0.05)
    monkeypatch.setattr(computer_use.RUNTIME.driver, "control_at", lambda x, y: time.sleep(0.4) or {"name": "", "role": ""})
    assert "not answering" in session.wait(session.start(), "waiting_approval")["pending"]["preview"]


@pytest.mark.parametrize("answer", ["late", "none"])
def test_an_approved_click_is_not_sent_when_its_window_could_not_be_read(live, monkeypatch, answer):
    """Without knowing the window, nothing would keep the click out of DaveLLM's own page."""
    session = live([reply(call("computer.click", CLICK))])
    monkeypatch.setattr(loop, "CONTROL_LOOKUP_SECONDS", 0.05)
    release, asked = threading.Event(), []

    def window_at(x, y):
        asked.append(1)
        if len(asked) == 1:
            if answer == "none":
                raise computer_use.ComputerUseError("no answer")
            release.wait(5)
        return {"id": "1", "title": "Live · DaveLLM", "active": True}

    monkeypatch.setattr(computer_use.RUNTIME.driver, "window_at", window_at)
    if answer == "none":
        monkeypatch.setattr(computer_use.RUNTIME.driver, "control_at", lambda x, y: {"name": "", "role": ""})
    run_id = session.start("step")
    session.wait(run_id, "waiting_approval")
    session.decide(run_id)
    ended = session.wait(run_id, "completed")
    release.set()
    assert session.actions == []
    assert ended["history"][0]["status"] == "failed" and "which window" in ended["history"][0]["result"]


def test_continue_gives_a_run_that_kept_failing_a_new_start(live):
    off = {**CLICK, "x": 4000}
    session = live([reply(call("computer.click", item)) for item in (off, off, off, CLICK)])
    run_id = session.start(error_budget=2)
    session.wait(run_id, "error_budget")
    session.post(f"/computer/runs/{run_id}/continue")
    ended = session.wait(run_id, "completed")
    assert [item["status"] for item in ended["history"]] == ["failed", "failed", "failed", "done"]


def test_failing_actions_in_a_row_end_the_run_and_a_success_starts_the_count_again(live):
    off = {**CLICK, "x": 4000}
    session = live([reply(call("computer.click", item)) for item in (off, CLICK, off, off, CLICK)])
    ended = session.wait(session.start(error_budget=2), "error_budget")
    assert [item["status"] for item in ended["history"]] == ["failed", "done", "failed", "failed"]
    assert "2 actions in a row" in ended["reason"]


@pytest.mark.parametrize("offset, asks", [(14, False), (20, True)])
def test_a_pixel_past_the_edge_of_a_practice_square_is_not_a_miss_but_twenty_is(live, offset, asks):
    session = live(aim("grid", offset), clicks="unchecked")
    run_id = session.start()
    assert session.wait(run_id, "completed")["click_check"]["asks"] is asks


@pytest.mark.parametrize("control, asks", [
    ({"name": "", "role": ""}, True), ({"name": "Inbox - Mail", "role": "document"}, True), ({"name": "", "role": "button"}, True),
    ({"name": "Notes", "role": "button"}, False), ({"name": "", "role": "text field"}, False),
])
def test_live_auto_clicks_unasked_only_where_the_desktop_confirms_the_control(live, control, asks):
    """The model's own label is not proof: an icon it calls Notes may be Send."""
    session = live([reply(call("computer.click", CLICK))])
    computer_use.RUNTIME.driver.controls = [{"box": (0, 0, 9999, 9999), **control}]
    run_id = session.start()
    ended = session.wait(run_id, "waiting_approval" if asks else "completed")
    assert len(session.actions) == (0 if asks else 1)
    if asks:
        assert "could not confirm what is there" in ended["pending"]["preview"]


# A click that lands beside the control it names ----------------------------------------------------------

SEND = {"x": 500, "y": 540, "intent": "send", "target": "the Send button"}


def missed(session):
    """What the model was told instead of an approval, one per miss."""
    return [item["content"] for item in session.requests[-1]["messages"]
            if item["role"] == "tool" and "Not sent: your point is beside" in item["content"]]


def place(left, top, right, bottom, name="Send", role="button"):
    """A control on the made-up desktop, in points of the picture (0 to 1000)."""
    monitor = computer_use.RUNTIME.driver.monitors()[0]
    x, y = monitor.width / 1000, monitor.height / 1000
    computer_use.RUNTIME.driver.controls.insert(
        0, {"box": (round(left * x), round(top * y), round(right * x), round(bottom * y)), "name": name, "role": role})


def test_a_click_just_below_its_control_is_not_sent_and_the_model_learns_where_the_control_is(live):
    session = live([reply(call("computer.click", SEND)), reply(call("computer.click", {**SEND, "y": 500}))])
    computer_use.RUNTIME.driver.controls = []
    place(460, 480, 540, 520)
    run_id = session.start()
    ended = session.wait(run_id, "waiting_approval")
    assert "could not confirm" not in ended["pending"]["preview"], "it asks about the button, not about the miss"
    assert session.actions == []
    (note,) = missed(session)
    x, y = (int(value) for value in re.search(r"x (\d+), y (\d+)", note).groups())
    assert abs(x - 500) <= 5 and abs(y - 500) <= 5
    assert [item["kind"] for item in session.events(run_id)].count("approval") == 1
    session.decide(run_id)
    session.wait(run_id, "completed")
    assert len(session.actions) == 1


@pytest.mark.parametrize("right, x", [(600, 375), (500, 500)])  # inside the close-up, and where the control goes on past its edge
def test_a_miss_in_a_close_up_is_told_in_points_of_the_whole_screen_that_comes_next(live, right, x):
    region = {"x": 400, "y": 450, "x2": right, "y2": 550}
    session = live([reply(call("computer.zoom", region)), reply(call("computer.click", {**SEND, "x": x, "y": 900})),
                    reply(call("computer.click", {**SEND, "y": 500}))])
    computer_use.RUNTIME.driver.controls = []
    place(460, 480, 540, 520)
    ended = session.wait(session.start(), "waiting_approval")
    (note,) = missed(session)
    assert "on the screenshot of the whole screen" in note
    x, y = (int(value) for value in re.search(r"x (\d+), y (\d+)", note).groups())
    assert 460 < x < 540 and 480 < y < 520
    # Send still asks, and about the button itself
    assert "could not confirm" not in ended["pending"]["preview"] and session.actions == []


@pytest.mark.parametrize("name, role, box", [
    ("Send later", "button", (460, 480, 540, 520)),  # another button
    ("Send", "text", (460, 480, 540, 520)),  # words, not a control
    ("Send", "button", (460, 100, 540, 140)),  # too far away to be a slip
])
def test_only_the_named_control_close_by_counts_as_a_miss(live, name, role, box):
    session = live([reply(call("computer.click", SEND))])
    computer_use.RUNTIME.driver.controls = []
    place(*box, name=name, role=role)
    ended = session.wait(session.start(), "waiting_approval")
    assert "could not confirm what is there" in ended["pending"]["preview"]
    assert missed(session) == [] and session.actions == []


def test_a_slip_onto_another_control_is_a_miss_too(live):
    session = live([reply(call("computer.click", SEND)), ])
    computer_use.RUNTIME.driver.controls = []
    place(460, 520, 540, 560, name="Delete")
    place(460, 480, 540, 520)
    session.wait(session.start(), "completed")
    assert len(missed(session)) == 1 and session.actions == []


def test_a_model_that_keeps_missing_asks_the_person(live):
    session = live([reply(call("computer.click", SEND)) for _ in range(3)])
    computer_use.RUNTIME.driver.controls = []
    place(460, 480, 540, 520)
    ended = session.wait(session.start(), "waiting_approval")
    assert "could not confirm what is there" in ended["pending"]["preview"]
    assert len(missed(session)) == loop.MISS_LIMIT == 2 and session.actions == []


@pytest.mark.parametrize("wide, high", [(13, 200), (200, 13)])
def test_a_strip_of_13_pixels_is_found_wherever_it_lies_near_a_miss(wide, high):
    runtime = computer_use.ComputerRuntime(computer_use.MockDriver())
    runtime.capture()
    frame, missed_at = runtime.frame_for(SEND), runtime.point(SEND)
    for away in range(-96, 84):
        left, top = (missed_at[0] + away, missed_at[1] - 100) if wide == 13 else (missed_at[0] - 100, missed_at[1] + away)
        runtime.driver.controls = [{"box": (left, top, left + wide, top + high), "name": "Send", "role": "button"}]
        place = runtime.nearby(SEND)
        assert place, away
        x, y = computer_use.map_point(*place, frame)
        assert left <= x < left + wide and top <= y < top + high, away


def test_a_slow_app_cannot_hold_up_the_search_for_a_missed_control(live, monkeypatch):
    session = live([reply(call("computer.click", SEND))])
    monkeypatch.setattr(loop, "CONTROL_LOOKUP_SECONDS", 0.3)
    monkeypatch.setattr(computer_use, "NEARBY_SECONDS", 0.2)
    monkeypatch.setattr(computer_use.RUNTIME.driver, "control_at", lambda x, y: time.sleep(0.05) or {"name": "", "role": ""})
    began = time.monotonic()
    session.wait(session.start(), "waiting_approval")
    assert time.monotonic() - began < 3


# Actions that change nothing on the screen ---------------------------------------------------------------

QUIET = "Nothing on the screen changed"


def screen_shows(monkeypatch, draw):
    """Paint the mock desktop: `draw(driver)` gives boxes of the screenshot and their colors. The pointer is not drawn."""
    driver = computer_use.RUNTIME.driver

    def capture(monitor_id=None, region=None):
        monitor = driver._monitor(monitor_id)
        image = np.full((720, 1280, 3), 20, dtype=np.uint8)
        for (left, top, right, bottom), color in draw(driver):
            image[top:bottom, left:right] = color
        rgb = image.tobytes()
        return Frame(monitor, monitor.width, monitor.height, 1280, 720, computer_use.encode_png(rgb, 1280, 720), time.time(), rgb)

    monkeypatch.setattr(driver, "capture", capture)
    monkeypatch.setattr(loop, "SETTLE_SECONDS", 0.05)
    monkeypatch.setattr(loop, "STILL_SECONDS", 0.05)
    return driver


def clicks(count):
    return [reply(call("computer.click", CLICK)) for _ in range(count)]


def told(session):
    """What the model read beside each screenshot."""
    return [next(item["content"] for item in reversed(request["messages"]) if item.get("images")) for request in session.requests]


def test_a_click_that_changes_nothing_is_reported_then_ends_the_run(live, monkeypatch):
    session = live(clicks(12))
    screen_shows(monkeypatch, lambda driver: [])
    ended = session.wait(session.start(), "no_progress")
    assert len(session.actions) == loop.NO_PROGRESS_LIMIT == 5
    assert "5 actions in a row" in ended["reason"] and ended["can_continue"] is True
    assert [QUIET in text for text in told(session)] == [False, True, True, True, True]


@pytest.mark.parametrize("role, more, field", [
    ("text field", {}, True), ("button", {}, False), ("text field", {"count": 2}, False), ("text field", {"button": "right"}, False),
])
def test_a_click_on_a_field_that_was_already_active_is_not_called_a_failure(live, monkeypatch, role, more, field):
    """The model of December 24 clicked an active field four times, told each time to try another way, and never typed."""
    session = live([reply(call("computer.click", {**CLICK, **more}))])
    computer_use.RUNTIME.driver.controls = [{"box": (0, 0, 9999, 9999), "name": "Notes", "role": role}]
    screen_shows(monkeypatch, lambda driver: [])
    session.wait(session.start(), "completed")
    note = told(session)[1]
    assert QUIET in note
    assert ("computer.type" in note) is field
    assert ("Try another control" in note) is not field


def test_an_action_that_changes_the_screen_is_not_reported_and_starts_the_count_again(live, monkeypatch):
    session = live(clicks(12))
    # A small box, like a check mark, appears with the fifth click and stays.
    screen_shows(monkeypatch, lambda driver: [((600, 300, 612, 312), 250)] if len(driver.actions) >= 5 else [])
    session.wait(session.start(), "no_progress")
    assert len(session.actions) == 10
    assert QUIET not in told(session)[5]


def test_clicking_between_the_same_two_screens_ends_the_run(live, monkeypatch):
    """A menu that opens and closes, or a text cursor that blinks, is not progress."""
    session = live(clicks(12))
    screen_shows(monkeypatch, lambda driver: [((600, 300, 602, 320), 250)] if len(driver.actions) % 2 else [])
    session.wait(session.start(), "no_progress")
    assert len(session.actions) == 6
    assert not any(QUIET in text for text in told(session)), "each click did change the screen"


def test_an_app_that_answers_a_moment_later_is_not_reported_as_unchanged(live, monkeypatch):
    session = live(clicks(1))
    clicked = []

    def draw(driver):
        if driver.actions and not clicked:
            clicked.append(time.monotonic())
        return [((600, 300, 700, 400), 250)] if clicked and time.monotonic() - clicked[0] > 0.3 else []

    screen_shows(monkeypatch, draw)
    monkeypatch.setattr(loop, "SETTLE_SECONDS", 5.0)
    session.wait(session.start(), "completed")
    assert QUIET not in told(session)[1]


def test_looking_and_waiting_are_not_counted(live, monkeypatch):
    session = live([reply(call("computer.active_window", {})) for _ in range(8)])
    screen_shows(monkeypatch, lambda driver: [])
    session.wait(session.start(), "completed")
    assert not any(QUIET in text for text in told(session))


@pytest.mark.parametrize("own, status", [(True, "no_progress"), (False, "completed")])
def test_only_davellms_own_window_may_redraw_without_counting_as_a_change(live, monkeypatch, own, status):
    """The Live view beside the app shows a clock and the newest screenshot, so it changes on every step."""
    session = live(clicks(7))
    driver = screen_shows(monkeypatch, lambda driver: [((900, 100, 1200, 600), 30 + 5 * len(driver.actions))])
    title = "Live · DaveLLM" if own else "Notes"
    monkeypatch.setattr(driver, "window_at", lambda x, y: {"id": "9", "title": title} if x >= 1300 else driver.active_window())
    session.wait(session.start(), status)


def test_a_window_that_closes_over_davellm_is_a_change(live, monkeypatch):
    session = live(clicks(1))
    driver = screen_shows(monkeypatch, lambda driver: [] if driver.actions else [((900, 100, 1200, 600), 250)])
    monkeypatch.setattr(driver, "window_at", lambda x, y: {"id": "9", "title": "Live · DaveLLM"} if x >= 1300 else driver.active_window())
    listed = driver.windows()
    monkeypatch.setattr(driver, "windows", lambda: listed[:1] if driver.actions else listed)
    session.wait(session.start(), "completed")
    assert QUIET not in told(session)[1]


def test_continue_starts_the_count_again(live, monkeypatch):
    session = live(clicks(12))
    screen_shows(monkeypatch, lambda driver: [])
    run_id = session.start()
    session.wait(run_id, "no_progress")
    session.post(f"/computer/runs/{run_id}/continue")
    session.wait(run_id, "no_progress")
    assert len(session.actions) == 10
    assert loop.get_session(run_id).looks == [], "a finished run keeps no spare screenshots"


def test_resume_starts_the_count_again(live, monkeypatch):
    session = live(clicks(12), delay=0.15)
    screen_shows(monkeypatch, lambda driver: [])
    run_id = session.start()
    while len(session.actions) < 3:
        time.sleep(0.02)
    session.post(f"/computer/runs/{run_id}/pause")
    time.sleep(0.4)
    sent = len(session.actions)
    session.post(f"/computer/runs/{run_id}/resume")
    session.wait(run_id, "no_progress")
    assert len(session.actions) == sent + 5


def test_a_change_right_beside_davellms_window_still_counts(live, monkeypatch):
    """A check mark in the app touches a redrawing DaveLLM window: neither may hide the other."""
    session = live([reply(call("computer.click", {**CLICK, "x": 900}))])
    # Both boxes meet at x = 900, inside one comparison tile, and DaveLLM's own pixels come first in it.
    driver = screen_shows(monkeypatch, lambda driver: [
        ((880, 100, 900, 112), 30 + 50 * len(driver.actions)), ((900, 104, 908, 112), 90 + 50 * len(driver.actions)),
    ])
    monkeypatch.setattr(driver, "window_at", lambda x, y: {"id": "9", "title": "Live · DaveLLM"} if x < 1350 else driver.active_window())
    final = session.wait(session.start(), "completed")
    assert [item["status"] for item in final["history"]] == ["done"]
    assert QUIET not in told(session)[1]


# Waiting for what an action was meant to do --------------------------------------------------------------

def opens(monkeypatch, driver, title, after):
    """A window called `title` comes to the front `after` seconds after the first input."""
    began = []

    def windows():
        if driver.actions and not began:
            began.append(time.monotonic())
        shown = bool(began) and time.monotonic() - began[0] >= after
        return [{"id": "1", "title": "DaveLLM Mock Window", "active": not shown}] + (
            [{"id": "7", "title": title, "active": True}] if shown else [])

    monkeypatch.setattr(driver, "windows", windows)
    return lambda: bool(began) and time.monotonic() - began[0] >= after


def test_the_next_picture_waits_for_the_window_the_action_should_open(live, monkeypatch):
    """The screen changes at once and is still again long before the dialog comes, which fooled a still-screen wait."""
    session = live([reply(call("computer.click", {**CLICK, "expect_window": "save as"}))])
    shown = []
    driver = screen_shows(monkeypatch, lambda driver: (
        [((600, 300, 700, 400), 250)] if shown and shown[0]() else [((10, 10, 40, 40), 90)] if driver.actions else []))
    shown.append(opens(monkeypatch, driver, "Save As", 0.9))
    final = session.wait(session.start(), "completed")
    text = told(session)[1]
    assert "What you expected happened" in text and "Save As" in text
    assert QUIET not in text
    record = final["history"][0]
    assert record["expected"]["status"] == "met" and 0.6 < record["expected"]["seconds"] < 3
    sent = session.requests[1]["messages"]
    looks = loop.get_session(final["run_id"]).log.frame
    assert np.frombuffer(looks.rgb, dtype=np.uint8).reshape(720, 1280, 3)[350, 650, 0] == 250, "the picture shows the dialog"
    assert sum(bool(item.get("images")) for item in sent) == 1


def test_an_expected_result_that_never_comes_is_said_with_what_was_there_instead(live, monkeypatch):
    session = live([reply(call("computer.click", {**CLICK, "expect_window": "Save As"}))])
    screen_shows(monkeypatch, lambda driver: [((10, 10, 40, 40), 90)] if driver.actions else [])
    monkeypatch.setattr(loop, "EXPECT_SECONDS", 0.3)
    final = session.wait(session.start(), "completed")
    text = told(session)[1]
    assert "did not happen" in text and "Save As" in text and "DaveLLM Mock Window" in text
    assert final["history"][0]["expected"]["status"] == "timed_out"
    assert final["history"][0]["status"] == "done", "the click itself was sent"


def test_a_result_that_was_already_true_proves_nothing(live, monkeypatch):
    session = live([reply(call("computer.click", {**CLICK, "expect_window": "Mock Window"}))])
    screen_shows(monkeypatch, lambda driver: [((10, 10, 40, 40), 90)] if driver.actions else [])
    final = session.wait(session.start(), "completed")
    assert final["history"][0]["expected"]["status"] == "already"
    assert "already true before" in told(session)[1] and "happened" not in told(session)[1]


def test_without_a_named_result_the_picture_waits_until_the_screen_stops_changing(live, monkeypatch):
    session = live(clicks(1))
    began = []

    def draw(driver):
        if driver.actions and not began:
            began.append(time.monotonic())
        width = min(8, int((time.monotonic() - began[0]) * 20)) if began else 0  # still growing for 0.4 seconds
        return [((600, 300, 600 + 40 * width + 1, 400), 250)] if began else []

    screen_shows(monkeypatch, draw)
    monkeypatch.setattr(loop, "STILL_SECONDS", 5.0)
    monkeypatch.setattr(loop, "SETTLE_LOOK_SECONDS", 0.2)
    final = session.wait(session.start(), "completed")
    picture = np.frombuffer(loop.get_session(final["run_id"]).log.frame.rgb, dtype=np.uint8).reshape(720, 1280, 3)
    assert picture[350, 915, 0] == 250
    assert final["history"][0]["expected"] is None


def test_a_screen_that_never_stops_changing_does_not_hold_the_run(live, monkeypatch):
    session = live(clicks(1))
    pictures = iter(range(1_000_000))  # not the clock: on Windows it can stand still between two pictures
    screen_shows(monkeypatch, lambda driver: [((600, 300, 700, 400), next(pictures) % 250)])
    began = time.monotonic()
    monkeypatch.setattr(loop, "STILL_SECONDS", 0.6)
    session.wait(session.start(), "completed")
    assert 0.5 < time.monotonic() - began < 4


def test_stop_ends_the_wait_for_a_result_at_once(live, monkeypatch):
    session = live([reply(call("computer.click", {**CLICK, "expect_window": "Save As"}))])
    screen_shows(monkeypatch, lambda driver: [])
    monkeypatch.setattr(loop, "EXPECT_SECONDS", 30.0)
    run_id = session.start()
    while not session.actions:
        time.sleep(0.02)
    time.sleep(0.3)
    began = time.monotonic()
    session.post("/computer/stop")
    assert session.get(run_id)["status"] == "stopped"
    assert time.monotonic() - began < 1
    time.sleep(0.4)
    assert len(session.requests) == 1


def test_a_pause_while_waiting_for_a_result_holds_the_model_and_resume_looks_again(live, monkeypatch):
    session = live([reply(call("computer.click", {**CLICK, "expect_window": "Save As"}))])
    screen_shows(monkeypatch, lambda driver: [])
    monkeypatch.setattr(loop, "EXPECT_SECONDS", 1.5)
    run_id = session.start()
    while not session.actions:
        time.sleep(0.02)
    time.sleep(0.2)
    session.post(f"/computer/runs/{run_id}/pause")
    time.sleep(2.0)
    assert len(session.requests) == 1, "no model call while paused"
    session.post(f"/computer/runs/{run_id}/resume")
    final = session.wait(run_id, "completed")
    assert final["history"][0]["expected"]["status"] == "interrupted"
    assert QUIET not in told(session)[1]


# Close-ups -------------------------------------------------------------------------------------------------

ZOOM = {"x": 250, "y": 500, "x2": 500, "y2": 750}


def pictures(session):
    return [next(item["images"][0] for item in reversed(request["messages"]) if item.get("images")) for request in session.requests]


def test_the_model_sees_the_close_up_next_and_clicks_through_it(live):
    session = live([reply(call("computer.zoom", ZOOM)), reply(call("computer.click", CLICK))])
    final = session.wait(session.start(), "completed")
    assert "close-up" in told(session)[1] and "close-up" not in told(session)[2]
    assert pictures(session)[0] != pictures(session)[1]
    # x 500 of 1000 in a close-up of 480 to 960, and y 250 of one from 540 to 810.
    assert [(item["x"], item["y"]) for item in session.actions] == [(720, 608)]
    assert [item["action"] for item in final["history"]] == ["computer.zoom", "computer.click"]
    assert final["frame"]["region"] is None


def test_a_point_can_name_the_full_screenshot_before_the_close_up(live):
    session = live([reply(call("computer.zoom", ZOOM)), reply(call("computer.click", {**CLICK, "screenshot": 1}))])
    session.wait(session.start(), "completed")
    assert [(item["x"], item["y"]) for item in session.actions] == [(960, 270)]


def test_a_point_on_a_screenshot_from_before_the_last_look_is_refused(live):
    session = live([reply(call("computer.scroll", {"x": 5, "y": 5, "dy": 1})), reply(call("computer.click", {**CLICK, "screenshot": 1}))])
    final = session.wait(session.start(), "completed")
    assert len(session.actions) == 1
    assert "no longer" in final["history"][1]["result"]


def test_zoom_needs_no_approval_and_works_in_observe_mode(live):
    session = live([reply(call("computer.zoom", ZOOM))])
    final = session.wait(session.start(mode="observe"), "completed")
    assert final["history"][0]["status"] == "done"
    assert final["frame"]["region"] == {"x": 480, "y": 540, "width": 480, "height": 270}
    assert session.actions == []


def test_a_close_up_does_not_hide_that_the_action_after_it_changed_nothing(live, monkeypatch):
    session = live([reply(call("computer.zoom", ZOOM)), *clicks(1)])
    screen_shows(monkeypatch, lambda driver: [])
    session.wait(session.start(), "completed")
    assert [QUIET in text for text in told(session)] == [False, False, True]


def test_resume_after_a_close_up_shows_the_whole_screen(live):
    session = live([reply(call("computer.zoom", ZOOM)), reply(call("computer.key", ENTER))])
    run_id = session.start()
    session.wait(run_id, "waiting_approval")
    session.post(f"/computer/runs/{run_id}/pause")
    session.post(f"/computer/runs/{run_id}/resume")
    session.wait(run_id, "completed")
    assert "close-up" in told(session)[1] and "close-up" not in told(session)[2]


def test_a_click_outside_a_close_up_is_not_drawn_on_it(live):
    session = live([reply(call("computer.click", {**CLICK, "x": 10, "y": 10})), reply(call("computer.zoom", ZOOM))])
    final = session.wait(session.start(), "completed")
    assert final["frame"]["region"] and "frame_x" not in final["overlay"]


def test_a_close_up_written_as_one_box_is_understood():
    assert loop.repair_arguments("computer.zoom", {"x": "[250, 500, 500, 750]"}) == ZOOM


def test_a_pause_during_the_first_look_holds_the_model_call(live, monkeypatch):
    session = live()
    driver, take = computer_use.RUNTIME.driver, computer_use.RUNTIME.driver.capture
    looking, go = threading.Event(), threading.Event()

    def capture(*args):
        looking.set()
        go.wait(5)
        return take(*args)

    monkeypatch.setattr(driver, "capture", capture)
    run_id = session.start()
    assert looking.wait(5)
    session.post(f"/computer/runs/{run_id}/pause")
    go.set()
    time.sleep(0.4)
    assert session.requests == []
    session.post(f"/computer/runs/{run_id}/resume")
    session.wait(run_id, "completed")
    assert len(session.requests) == 1


def test_the_history_leaves_room_for_the_tool_list_and_a_picture(live):
    session = live()
    run_id = session.start(max_tokens=2048)
    session.wait(run_id, "completed")
    tools = len(json.dumps(session.requests[0]["tools"])) // 3
    picture = 1280 * 800 // (28 * 28)
    history = loop.get_session(run_id).history_chars // 3
    assert tools + picture + history + 2048 <= session.router.chat_num_ctx(MODEL)


def test_the_model_is_told_that_typing_sends_nothing_by_itself(router_factory, monkeypatch):
    """Without this, qwen3.6 labelled plain typing "send" and Live Auto asked before every word (12 of 12 tries)."""
    router, _client, _ = load_computer(router_factory, monkeypatch)
    tools = {item["function"]["name"]: item["function"] for item in router.HARNESS_REGISTRY.model_schemas()}
    typing = tools["computer.type"]
    assert "sends nothing" in typing["description"]
    assert "routine unless submit is true" in typing["parameters"]["properties"]["intent"]["description"]
    assert "includes typing into a field" in loop.system_prompt()


def test_the_model_is_told_that_typing_adds_to_what_a_field_already_holds():
    """On December 26, 2026 a model saved "Doors at 7Show at 8" in 5 of 5 runs without this, and in 3 of 13 with it."""
    told = loop.system_prompt()
    assert "Typed text is added to what a field already holds." in told
    assert "select all of it first" in told


# Answers with nothing in them ----------------------------------------------------------------------------

def blank(done_reason="stop", thinking="", **extra):
    return ollama_chat_json("", done_reason=done_reason, **extra) if not thinking else ollama_chat_json(
        "", done_reason=done_reason, message={"role": "assistant", "content": "", "thinking": thinking}, **extra)


@pytest.mark.parametrize("done_reason, sentence", [("stop", "answered with nothing, twice"), ("length", "reached its output limit")])
def test_an_empty_answer_leaves_its_reason_but_never_the_reasoning(live, done_reason, sentence):
    session = live([blank(), blank(done_reason, "SECRET PLAN", eval_count=2048, prompt_eval_count=5000)])
    run_id = session.start()
    ended = session.wait(run_id, "model_error")
    assert sentence in ended["reason"]
    assert ended["empty_replies"] == [
        {"step": 1, "wrote_call": False, "done_reason": "stop", "prompt_tokens": None, "generated_tokens": 1, "thinking_chars": 0},
        {"step": 1, "wrote_call": False, "done_reason": done_reason, "prompt_tokens": 5000, "generated_tokens": 2048,
         "thinking_chars": 11},
    ]
    assert "SECRET" not in json.dumps(ended) + json.dumps(session.events(run_id))


THOUGHT = {"thinking": "x" * 7000}


def thinks(live, replies, capabilities=("completion", "vision", "tools", "thinking"), **show):
    session = live(replies)
    session.mock.post(f"{TEST_NODE_URL}/api/show").mock(return_value=httpx.Response(
        200, json={"capabilities": list(capabilities), **show}))
    return session


def test_a_model_that_thinks_past_its_output_limit_is_asked_again_without_thinking(live):
    """Seen on December 24: 2048 tokens of thinking, no action, twice in a row."""
    session = thinks(live, [blank("length", **THOUGHT), reply(call("computer.click", CLICK)), ollama_chat_json("All done.")])
    ended = session.wait(session.start(), "completed")
    assert [request.get("think") for request in session.requests] == [None, False, None], "only the second try"
    assert len(session.actions) == 1 and len(ended["empty_replies"]) == 1


@pytest.mark.parametrize("first, capabilities", [
    (blank("stop", **THOUGHT), ("completion", "vision", "tools", "thinking")),  # it did not run out of room
    (blank("length"), ("completion", "vision", "tools", "thinking")),  # it did not think
    (blank("length", **THOUGHT), ("completion", "vision", "tools")),  # it lists no thinking, so it may refuse the setting
])
def test_the_second_try_leaves_thinking_alone_otherwise(live, first, capabilities):
    session = thinks(live, [first, ollama_chat_json("All done.")], capabilities)
    session.wait(session.start(), "completed")
    assert [request.get("think") for request in session.requests] == [None, None]


def test_one_empty_answer_is_kept_and_the_run_goes_on(live):
    session = live([blank("length"), ollama_chat_json("All done.")])
    ended = session.wait(session.start(), "completed")
    assert [item["done_reason"] for item in ended["empty_replies"]] == ["length"]


# Names that ask whatever the model called the click ------------------------------------------------------

def asks(name, role="button", target=None):
    given = {"target": target or name, "intent": "routine"}
    return computer_use.classify_action("computer.click", given, {"name": name, "role": role})["consequential"]


@pytest.mark.parametrize("name", [
    "Clear all", "Clear", "Clear history", "Go live", "GO", "Go", "Fire", "Fire cue 12", "Take", "Cut", "Black out", "Blackout",
    "Fade to black", "Record", "Start recording", "Stop recording", "Start streaming", "Stop stream", "Stop show", "End show",
    "Stop all", "Panic",
])
def test_a_control_that_wipes_or_goes_on_air_asks_though_the_model_calls_it_routine(name):
    """On December 24 a model called a click on Clear all routine in 5 of 5 tries, and Go live in 1 of 5."""
    assert asks(name)
    assert computer_use.classify_action("computer.click", {"target": f"the {name} button", "intent": "routine"})["consequential"]


@pytest.mark.parametrize("name", [
    "Clear search", "Clear filters", "Clear the selection", "Go to page 4", "Go back", "Cut list", "Shortcut", "Records",
    "Recording settings", "Fireplace", "Live view", "Night mode", "Stop sign", "Next", "Settings",
])
def test_plain_controls_with_similar_names_do_not_ask(name):
    assert not asks(name)
