"""Computer Use mapping, drivers, stop gate, and live-run API."""

import json
import threading
import time

import httpx
import pytest
import respx

from conftest import TEST_API_KEY, TEST_NODE_URL
import davellm_computer_use as computer_use
from davellm_computer_use import (
    ActionGate, Frame, MockDriver, MonitorInfo, StoppedError, UnavailableDriver,
    classify_action, configure_runtime, map_point, run_computer_tool, scale_rgb,
)
from test_api_contracts import AUTH, ollama_chat_json
from test_notion_tools import _persistent_loop


VISION = "llava:latest"


def inventory(mock, vision=True):
    mock.get(f"{TEST_NODE_URL}/api/tags").mock(return_value=httpx.Response(
        200, json={"models": [{"name": VISION, "model": VISION}]},
    ))
    mock.post(f"{TEST_NODE_URL}/api/show").mock(return_value=httpx.Response(
        200, json={"capabilities": ["completion", "vision"] if vision else ["completion"]},
    ))


def load_computer(router_factory, monkeypatch, **kwargs):
    monkeypatch.setenv("DAVE_ENABLE_COMPUTER_USE", "true")
    monkeypatch.setenv("DAVE_COMPUTER_USE_DRIVER", "mock")
    return router_factory(tools=True, **kwargs)


def frame_150():
    monitor = MonitorInfo(0, "Primary", 0, 0, 1920, 1080, 144, 1.5, True)
    return Frame(monitor, 1920, 1080, 1280, 720, b"", 0.0)


def test_scaled_normalized_and_screen_coordinates_map_and_clamp():
    frame = frame_150()
    assert map_point(0, 0, frame, "scaled") == (0, 0)
    assert map_point(1279, 719, frame, "scaled") == (1918, 1078)
    assert map_point(640, 360, frame, "scaled") == (960, 540)
    assert map_point(0.5, 0.5, frame, "normalized") == (960, 540)
    assert map_point(-40, 4000, frame, "screen") == (0, 1079)
    assert map_point(9999, -8, frame, "scaled") == (1919, 0)


def test_second_monitor_origin_is_preserved():
    monitor = MonitorInfo(1, "Secondary", 1920, 0, 1280, 720, 96, 1.0, False)
    frame = Frame(monitor, 1280, 720, 1280, 720, b"", 0.0)
    assert map_point(10, 20, frame, "scaled") == (1930, 20)
    assert map_point(0, 0, frame, "normalized") == (1920, 0)


def test_scale_rgb_caps_the_long_edge():
    rgb = bytes([10, 20, 30]) * (2000 * 1000)
    scaled, width, height = scale_rgb(rgb, 2000, 1000, 1280)
    assert (width, height) == (1280, 640)
    assert len(scaled) == width * height * 3


def test_consequential_actions_are_classified_for_approval():
    assert classify_action("computer.click", {"x": 1, "y": 2, "intent": "routine"})["consequential"] is False
    assert classify_action("computer.click", {"x": 1, "y": 2, "intent": "send", "target": "Send"})["consequential"] is True
    assert classify_action("computer.key", {"keys": "Alt+F4"})["consequential"] is True
    assert classify_action("computer.key", {"keys": "win+r"})["consequential"] is True
    assert classify_action("computer.key", {"keys": "Shift+Delete"})["consequential"] is True
    assert classify_action("computer.key", {"keys": "Enter"})["consequential"] is True
    assert classify_action("computer.key", {"keys": "ctrl+c"})["consequential"] is False
    assert classify_action("computer.type", {"text": "hello", "submit": True})["consequential"] is True
    preview = classify_action("computer.click", {"x": 4, "y": 5, "intent": "submit", "target": "Checkout"})["preview"]
    assert "Checkout" in preview and "Approval required" in preview


def test_mock_driver_records_actions_and_unavailable_driver_never_raises_on_capability():
    driver = MockDriver()
    cap = driver.capability()
    assert cap["available"] is True and cap["dpi_aware"] is True
    assert len(driver.monitors()) == 2
    frame = driver.capture(0)
    assert frame.png.startswith(b"\x89PNG")
    gate = ActionGate()
    token = gate.token()
    driver.click(10, 20, "left", 1, gate, token)
    assert driver.actions[-1]["x"] == 10
    unavailable = UnavailableDriver("Desktop control is not available on this host")
    assert unavailable.capability()["available"] is False
    with pytest.raises(Exception, match="not available"):
        unavailable.capture()


def test_stop_prevents_later_mock_actions():
    runtime = configure_runtime(True, "mock")
    runtime.capture()
    hold = threading.Event()
    entered = threading.Event()
    runtime.driver.hold = hold
    runtime.driver.entered = entered
    errors = []

    def worker():
        try:
            run_computer_tool("computer.type", {"text": "abcdef"})
        except StoppedError as exc:
            errors.append(str(exc))
        except Exception as exc:  # pragma: no cover
            errors.append(type(exc).__name__)

    thread = threading.Thread(target=worker)
    thread.start()
    assert entered.wait(2)
    runtime.stop()
    hold.set()
    thread.join(2)
    assert thread.is_alive() is False
    assert runtime.driver.typed == ""
    assert errors == ["Computer Use stopped"]


def test_computer_routes_require_auth_and_the_opt_in(router_factory, monkeypatch):
    _, disabled, _ = router_factory(tools=True)
    assert disabled.get("/computer/status").status_code == 401
    status = disabled.get("/computer/status", headers=AUTH).json()
    assert status["enabled"] is False
    assert disabled.post("/computer/runs", headers=AUTH, json={
        "prompt": "look", "node_id": "node-test", "model": VISION,
    }).status_code == 403

    router, client, _ = load_computer(router_factory, monkeypatch)
    assert "computer.click" in router.HARNESS_REGISTRY.public_catalog()
    ready = client.get("/computer/status", headers=AUTH).json()
    assert ready["enabled"] is True
    assert ready["capability"]["available"] is True
    assert ready["capability"]["driver"] == "mock"


def test_preflight_errors_are_plain_sentences(router_factory, monkeypatch):
    _, client, _ = load_computer(router_factory, monkeypatch)
    with respx.mock(assert_all_called=False) as mock:
        inventory(mock, vision=False)
        denied = client.post("/computer/runs", headers=AUTH, json={
            "prompt": "look around", "node_id": "node-test", "model": VISION, "mode": "observe",
        })
    assert denied.status_code == 409
    assert denied.json()["detail"] == "Select a vision-capable model before starting Computer Use."

    monkeypatch.setenv("DAVE_ENABLE_COMPUTER_USE", "true")
    monkeypatch.setenv("DAVE_COMPUTER_USE_DRIVER", "unavailable")
    router, client, _ = router_factory(tools=True)
    with respx.mock(assert_all_called=False) as mock:
        inventory(mock, vision=True)
        blocked = client.post("/computer/runs", headers=AUTH, json={
            "prompt": "click", "node_id": "node-test", "model": VISION, "mode": "step",
        })
    assert blocked.status_code == 409
    assert "not available" in blocked.json()["detail"].lower() or "disabled" in blocked.json()["detail"].lower()


def wait_status(client, run_id, wanted, timeout=8.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = client.get(f"/computer/runs/{run_id}", headers=AUTH).json()
        if last["status"] in wanted or last.get("harness_status") in wanted:
            return last
        time.sleep(0.02)
    raise AssertionError(f"run stayed {last}")


def test_observe_run_captures_a_frame_and_completes(router_factory, monkeypatch):
    _, client, _ = load_computer(router_factory, monkeypatch)
    replies = [
        ollama_chat_json("", message={"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_shot", "function": {"name": "computer.screenshot", "arguments": {}}},
        ]}),
        ollama_chat_json("The mock desktop is idle."),
    ]

    def chat(_request):
        return replies.pop(0)

    with respx.mock(assert_all_called=False) as mock, _persistent_loop(client):
        inventory(mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=chat)
        created = client.post("/computer/runs", headers=AUTH, json={
            "prompt": "Describe the screen", "node_id": "node-test", "model": VISION, "mode": "observe",
        })
        assert created.status_code == 200, created.text
        run_id = created.json()["run_id"]
        final = wait_status(client, run_id, {"completed"})
        assert final["status"] == "completed"
        frame = client.get(f"/computer/runs/{run_id}/frame", headers=AUTH)
        assert frame.status_code == 200
        assert frame.content.startswith(b"\x89PNG")
        events = client.get(f"/computer/runs/{run_id}/events", headers=AUTH).json()["events"]
        assert any(event["kind"] == "frame" for event in events)
        assert final["history"]


def test_step_mode_pauses_for_a_click_and_stop_is_immediate(router_factory, monkeypatch):
    _, client, _ = load_computer(router_factory, monkeypatch)
    replies = [
        ollama_chat_json("", message={"role": "assistant", "content": "Click the idle area.", "tool_calls": [
            {"id": "call_click", "function": {"name": "computer.click", "arguments": {"x": 40, "y": 50, "intent": "routine"}}},
        ]}),
        ollama_chat_json("Clicked."),
    ]

    def chat(_request):
        return replies.pop(0) if replies else ollama_chat_json("done")

    with respx.mock(assert_all_called=False) as mock, _persistent_loop(client):
        inventory(mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=chat)
        created = client.post("/computer/runs", headers=AUTH, json={
            "prompt": "Click once", "node_id": "node-test", "model": VISION, "mode": "step",
        })
        assert created.status_code == 200, created.text
        run_id = created.json()["run_id"]
        pending = wait_status(client, run_id, {"waiting_approval", "approval_required"})
        assert pending["pending"]["tool_name"] == "computer.click"
        assert pending["pending"]["arguments"]["x"] == 40
        stopped = client.post(f"/computer/runs/{run_id}/stop", headers=AUTH)
        assert stopped.status_code == 200
        assert stopped.json()["status"] == "stopped"
        assert computer_use.RUNTIME.driver.actions == []


def test_live_auto_runs_a_routine_click_and_pauses_for_enter(router_factory, monkeypatch):
    _, client, _ = load_computer(router_factory, monkeypatch)
    replies = [
        ollama_chat_json("", message={"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_click", "function": {"name": "computer.click", "arguments": {"x": 12, "y": 18, "intent": "routine"}}},
        ]}),
        ollama_chat_json("", message={"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_enter", "function": {"name": "computer.key", "arguments": {"keys": "Enter", "intent": "submit", "target": "Send"}}},
        ]}),
        ollama_chat_json("Waiting to send."),
    ]

    def chat(_request):
        return replies.pop(0) if replies else ollama_chat_json("done")

    with respx.mock(assert_all_called=False) as mock, _persistent_loop(client):
        inventory(mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=chat)
        created = client.post("/computer/runs", headers=AUTH, json={
            "prompt": "Click then send", "node_id": "node-test", "model": VISION, "mode": "live",
        })
        assert created.status_code == 200, created.text
        run_id = created.json()["run_id"]
        deadline = time.monotonic() + 8
        pending = None
        while time.monotonic() < deadline:
            pending = client.get(f"/computer/runs/{run_id}", headers=AUTH).json()
            call = pending.get("pending") or {}
            if call.get("tool_name") == "computer.key":
                break
            time.sleep(0.02)
        assert pending and pending.get("pending", {}).get("tool_name") == "computer.key"
        assert pending["pending"]["consequential"] is True
        assert "Send" in pending["pending"]["preview"]
        assert any(action["action"] == "click" for action in computer_use.RUNTIME.driver.actions)
        client.post(f"/computer/runs/{run_id}/stop", headers=AUTH)


def test_pause_and_resume_round_trip(router_factory, monkeypatch):
    _, client, _ = load_computer(router_factory, monkeypatch)
    replies = [
        ollama_chat_json("", message={"role": "assistant", "content": "Click once.", "tool_calls": [
            {"id": "call_click", "function": {"name": "computer.click", "arguments": {"x": 8, "y": 9, "intent": "routine"}}},
        ]}),
        ollama_chat_json("Paused and resumed."),
    ]

    def chat(_request):
        return replies.pop(0) if replies else ollama_chat_json("done")

    with respx.mock(assert_all_called=False) as mock, _persistent_loop(client):
        inventory(mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=chat)
        created = client.post("/computer/runs", headers=AUTH, json={
            "prompt": "Click once", "node_id": "node-test", "model": VISION, "mode": "step",
        })
        run_id = created.json()["run_id"]
        wait_status(client, run_id, {"waiting_approval", "approval_required"})
        paused = client.post(f"/computer/runs/{run_id}/pause", headers=AUTH).json()
        assert paused["status"] == "paused"
        resumed = client.post(f"/computer/runs/{run_id}/resume", headers=AUTH).json()
        assert resumed["paused"] is False
        client.post(f"/computer/runs/{run_id}/stop", headers=AUTH)
