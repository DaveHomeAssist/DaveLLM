"""Computer Use mapping, drivers, stop gate, and live-run API."""

import ctypes
from ctypes import wintypes
import json
import threading
import time
import uuid

import httpx
import pytest
import respx

from conftest import TEST_API_KEY, TEST_NODE_URL
import davellm_computer_use as computer_use
from davellm_computer_use import (
    ActionGate, Frame, MockDriver, MonitorInfo, StoppedError, UnavailableDriver,
    WindowsDriver, ComputerUseError,
    classify_action, configure_runtime, map_point, normalize_combo, run_computer_tool, scale_rgb, typed_units,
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
    assert map_point(500, 1000, frame, "permille") == (960, 1079)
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


TEXT = {"role": "text", "label": "Search"}


@pytest.mark.parametrize("name, arguments, element, asks", [
    # What the model claims never removes a reason to ask.
    ("computer.click", {"x": 1, "y": 2, "intent": "routine"}, None, True),
    ("computer.click", {"x": 1, "y": 2, "intent": "routine"}, {"role": "button", "label": "Send"}, True),
    ("computer.click", {"x": 1, "y": 2, "intent": "routine", "target": "Send"}, TEXT, True),
    ("computer.click", {"x": 1, "y": 2, "intent": "purchase"}, TEXT, True),
    ("computer.click", {"x": 1, "y": 2, "button": "right"}, TEXT, True),
    ("computer.click", {"x": 1, "y": 2, "intent": "routine"}, {"role": "password field", "label": ""}, True),
    ("computer.click", {"x": 1, "y": 2}, TEXT, False),
    ("computer.click", {"x": 1, "y": 2}, {"role": "menu", "label": "File"}, False),
    ("computer.type", {"text": "hello"}, TEXT, False),
    ("computer.type", {"text": "hello"}, None, True),
    ("computer.type", {"text": "hello\r"}, TEXT, True),
    ("computer.type", {"text": "a\nb"}, TEXT, True),
    ("computer.type", {"text": "hello", "submit": True}, TEXT, True),
    ("computer.drag", {"x": 1, "y": 2, "x2": 3, "y2": 4}, None, True),
    ("computer.scroll", {"x": 1, "y": 2, "dy": -3}, None, False),
    ("computer.move", {"x": 1, "y": 2}, None, False),
])
def test_only_the_computer_can_clear_an_action(name, arguments, element, asks):
    assert classify_action(name, arguments, element)["consequential"] is asks


@pytest.mark.parametrize("keys, asks", [
    ("Tab", False), ("shift+tab", False), ("Escape", False), ("down", False), ("ctrl+a", False), ("cmd+f", False),
    ("Enter", True), ("shift+enter", True), ("ctrl+shift+enter", True), ("space", True), ("delete", True),
    ("Alt+F4", True), ("win+r", True), ("win+l", True), ("Shift+Delete", True), ("ctrl+shift+esc", True),
    ("escape+shift+ctrl", True), ("shift+.", True), ("ctrl+c", True), ("cmd+q", True), ("a", True),
])
def test_only_listed_hotkeys_run_without_approval(keys, asks):
    assert classify_action("computer.key", {"keys": keys}, TEXT)["consequential"] is asks


def test_preview_separates_what_the_screen_says_from_what_the_model_says():
    preview = classify_action(
        "computer.click", {"x": 4, "y": 5, "intent": "submit", "target": "Checkout"}, {"role": "button", "label": "Pay now"},
    )["preview"]
    assert preview.startswith("Approval required") and "button 'Pay now'" in preview
    assert "the model calls it 'Checkout'" in preview


@pytest.mark.parametrize("keys, combo", [
    ("ctrl+-", ("ctrl", "-")), ("ctrl--", ("ctrl", "-")), ("ctrl++", ("ctrl", "+")), ("-", ("-",)), ("+", ("+",)),
    ("Ctrl-C", ("ctrl", "c")), ("Command+Shift+Return", ("win", "shift", "enter")), ("page-up", ("page-up",)),
])
def test_combos_split_without_losing_plus_and_minus(keys, combo):
    assert normalize_combo(keys) == combo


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
        if last["status"] in wanted:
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


def call(name, arguments):
    return ollama_chat_json("", message={"role": "assistant", "content": "", "tool_calls": [
        {"id": f"call_{uuid.uuid4().hex}", "function": {"name": name, "arguments": arguments}}]})


class Live:
    """A Live run against the mock desktop, with the model's replies scripted."""

    def __init__(self, client, mock, replies):
        self.client, self.sent = client, []
        replies = list(replies)

        def chat(request):
            self.sent.append(json.loads(request.content))
            return replies.pop(0) if replies else ollama_chat_json("Done.")
        inventory(mock)
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=chat)

    def post(self, path, body=None):
        return self.client.post(path, headers=AUTH, json=body)

    def begin(self, mode="live", expect=200, **extra):
        response = self.post("/computer/runs", {
            "prompt": "Do it", "node_id": "node-test", "model": VISION, "mode": mode, **extra})
        assert response.status_code == expect, response.text
        return response.json().get("run_id")

    def wait(self, run_id, *wanted):
        return wait_status(self.client, run_id, set(wanted))

    def decide(self, run, decision="approve"):
        fields = ("call_id", "digest", "definition_fingerprint", "permission", "nonce")
        return self.post(f"/computer/runs/{run['run_id']}/decisions",
                         {name: run["pending"][name] for name in fields} | {"decision": decision})


@pytest.fixture
def live(router_factory, monkeypatch):
    router, client, _ = load_computer(router_factory, monkeypatch)
    with respx.mock(assert_all_called=False) as mock, _persistent_loop(client):
        def make(*replies):
            session = Live(client, mock, replies)
            session.router, session.driver = router, computer_use.RUNTIME.driver
            return session
        yield make
        client.post("/computer/stop", headers=AUTH)


def test_live_auto_runs_confirmed_text_work_and_pauses_for_enter(live):
    run = live(call("computer.click", {"x": 12, "y": 18}), call("computer.type", {"text": "hi"}),
               call("computer.key", {"keys": "Enter", "target": "Send"}))
    run.driver.element = run.driver.focus_element = TEXT
    pending = run.wait(run.begin(), "waiting_approval")
    assert [item["action"] for item in run.driver.actions] == ["click", "type", "type"]
    assert pending["pending"]["tool_name"] == "computer.key" and pending["pending"]["consequential"] is True


@pytest.mark.parametrize("reply", [
    call("computer.click", {"x": 10, "y": 10, "target": "Send", "intent": "routine"}),
    call("computer.type", {"text": "hello\r"}),
    call("computer.key", {"keys": "shift+."}),
])
def test_live_auto_never_takes_the_models_word_for_it(live, reply):
    run = live(reply)
    pending = run.wait(run.begin(), "waiting_approval")
    assert pending["pending"]["consequential"] is True and run.driver.actions == []


def test_auto_approval_is_checked_again_as_the_action_runs(live):
    run = live(call("computer.click", {"x": 12, "y": 18}))
    looks = [TEXT, {"role": "button", "label": "Send"}]
    run.driver.element_at = lambda x, y: looks.pop(0) if len(looks) > 1 else looks[0]
    run.wait(run.begin(), "completed")
    assert run.driver.actions == []
    assert "no longer one that runs without approval" in json.dumps(run.sent[-1]["messages"])


def test_the_card_shows_the_waiting_click_not_the_last_action(live):
    run = live(call("computer.move", {"x": 5, "y": 5}), call("computer.click", {"x": 700, "y": 400}))
    pending = run.wait(run.begin(), "waiting_approval")
    assert (pending["overlay"]["frame_x"], pending["overlay"]["frame_y"]) == (5, 5)
    assert pending["pending"]["points"] == [{"frame_x": 700, "frame_y": 400}]


def test_a_waiting_run_adds_one_event_not_a_stream_of_them(live):
    run = live(call("computer.click", {"x": 7, "y": 4}))
    run_id = run.begin("step")
    run.wait(run_id, "waiting_approval")
    time.sleep(0.8)
    events = run.client.get(f"/computer/runs/{run_id}/events", headers=AUTH).json()["events"]
    assert [event["kind"] for event in events].count("approval") == 1


def test_one_run_owns_the_desktop_and_the_next_starts_clean(live):
    click = {"x": 7, "y": 4}
    run = live(*(call("computer.click", click) for _ in range(2)))
    first = run.wait(run.begin("step"), "waiting_approval")
    run.begin("live", expect=409, monitor=1)
    assert run.decide(first).status_code == 200
    assert run.driver.actions[0]["x"] < 1920  # still the first run's monitor
    run.post("/computer/stop")
    second = run.wait(run.begin("step"), "waiting_approval", "completed")
    assert second["history"] == []
    old = run.client.get(f"/computer/runs/{first['run_id']}", headers=AUTH).json()
    assert old["status"] == "stopped" and len(old["history"]) == 1


def test_stop_without_a_run_id_after_a_reload(live):
    run = live(call("computer.click", {"x": 7, "y": 4}))
    run_id = run.begin("step")
    run.wait(run_id, "waiting_approval")
    assert run.client.get("/computer/active", headers=AUTH).json()["run"]["run_id"] == run_id
    assert run.client.post("/computer/stop").status_code == 401
    assert run.post("/computer/stop").json()["run"]["status"] == "stopped"
    assert run.client.get("/computer/active", headers=AUTH).json()["run"] is None
    assert run.driver.actions == [] and computer_use.RUNTIME.gate.stopped


def test_holding_escape_stops_the_run(live):
    run = live(call("computer.click", {"x": 7, "y": 4}))
    run_id = run.begin("step")
    run.wait(run_id, "waiting_approval")
    run.driver.stop_key = True
    run.wait(run_id, "stopped")
    assert computer_use.RUNTIME.gate.stopped


@pytest.mark.parametrize("action", ["stop", "decide", "nothing"])
def test_a_lapsed_approval_ends_the_run_plainly(live, monkeypatch, action):
    run = live(call("computer.click", {"x": 7, "y": 4}))
    run_id = run.begin("step")
    pending = run.wait(run_id, "waiting_approval")
    real, later = run.router.datetime, run.router.timedelta(seconds=400)

    class Later(real):
        @classmethod
        def now(cls, tz=None):
            return real.now(tz) + later
    clock = run.router.HARNESS.clock
    monkeypatch.setattr(run.router.HARNESS, "clock", lambda: clock() + later)
    monkeypatch.setattr(run.router, "datetime", Later)
    if action == "stop":
        assert run.post(f"/computer/runs/{run_id}/stop").status_code == 200
    elif action == "decide":
        assert run.decide(pending).status_code == 409
    ended = run.wait(run_id, "failed", "stopped")
    assert ended["harness_status"] == "run_expired" and run.driver.actions == []


def test_a_failed_run_says_so(live):
    run = live(httpx.Response(500, json={"error": "boom"}))
    ended = run.wait(run.begin(), "failed")
    assert ended["error"]


def test_the_model_sees_the_monitor_it_asked_for(live):
    run = live(call("computer.screenshot", {"monitor": 1}), call("computer.move", {"x": 10, "y": 20}))
    run.wait(run.begin(), "completed")
    assert "monitor 0" in run.sent[0]["messages"][-1]["content"]
    assert "monitor 1" in run.sent[1]["messages"][-1]["content"]
    assert run.driver.actions == [{"action": "move", "x": 1930, "y": 20}]


def test_a_changed_screen_refuses_the_click(live):
    run = live(call("computer.click", {"x": 7, "y": 4}))
    pending = run.wait(run.begin("step"), "waiting_approval")
    run.driver.color = (240, 240, 240)
    run.decide(pending)
    assert run.driver.actions == []
    assert "The screen changed" in json.dumps(run.sent[-1]["messages"])


def test_approved_keys_go_to_the_window_they_were_approved_for(live):
    run = live(call("computer.key", {"keys": "Enter"}))
    run.driver.focused = "Notes"
    pending = run.wait(run.begin("step"), "waiting_approval")
    assert pending["pending"]["window"] == "Notes"
    run.driver.focused = "DaveLLM Mock Window"  # pressing Approve brings DaveLLM forward
    run.decide(pending)
    assert [item["action"] for item in run.driver.actions] == ["focus", "key"]
    assert run.driver.focused == "Notes"


def test_desktop_tools_stay_out_of_ordinary_tool_runs(live):
    run = live(call("computer.windows", {}))
    assert not [name for name in run.client.get("/tools", headers=AUTH).json()["tools"] if name.startswith("computer.")]
    body = {"node_id": "node-test", "model": VISION, "messages": [{"role": "user", "content": "hi"}]}
    assert run.post("/tools/agent/runs", body | {"selected_tools": ["computer.windows"]}).status_code == 400
    assert run.post("/tools/agent/runs", body).status_code == 200
    deadline = time.monotonic() + 5
    while len(run.sent) < 2 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not [tool for tool in run.sent[0]["tools"] if tool["function"]["name"].startswith("computer.")]
    assert "only work inside a Live run" in json.dumps(run.sent[1]["messages"])
    direct = run.post("/tools/execute", {"tool_name": "computer.windows", "parameters": {}})
    assert "Mock Window" not in direct.text


@pytest.mark.parametrize("model, space", [
    ("qwen3.5:9b", "permille"), ("qwen3-vl:8b", "permille"), ("hf.co/x/Qwen3-VL-8B", "permille"),
    ("qwen2.5vl:7b", "scaled"), ("llava:latest", "scaled"), ("llama3.2-vision", "scaled"),
])
def test_coordinate_units_follow_the_model(model, space):
    from davellm_computer_loop import coordinate_space, system_prompt
    assert coordinate_space(model) == space
    assert ("0 to 1000" in system_prompt(space, "mac")) is (space == "permille")


class FakeUser32:
    """Records what the Windows driver would send, with a US layout for punctuation."""

    def __init__(self):
        self.log, self.after = [], None

    def GetSystemMetrics(self, index):
        return {76: 0, 77: 0, 78: 1920, 79: 1080}[index]

    def GetForegroundWindow(self):
        return 1

    def GetWindowThreadProcessId(self, _window, _process):
        return 1

    def GetKeyboardLayout(self, _thread):
        return 0x04090409

    def VkKeyScanExW(self, character, _layout):
        return {".": 0xBE, "?": 0x1BF, "[": 0xDB, ",": 0xBC}.get(character, -1)

    def SendInput(self, count, inputs, _size):
        for item in inputs:
            if item.type == 1:
                key = item.union.ki
                self.log.append(("up" if key.dwFlags & 2 else "down", key.wVk or key.wScan))
            else:
                buttons = item.union.mi.dwFlags & 0x1E
                self.log.append({0: "move", 2: "press", 4: "release", 8: "press", 16: "release"}[buttons])
        if self.after:
            self.after(self.log)
        return count


@pytest.fixture
def windows():
    driver = WindowsDriver.__new__(WindowsDriver)
    driver._ctypes, driver._wintypes, driver.user32 = ctypes, wintypes, FakeUser32()
    driver._define_structs()
    return driver


@pytest.mark.parametrize("keys, sent", [
    (".", [0xBE]), ("[", [0xDB]), (",", [0xBC]), ("shift+.", [0x10, 0xBE]), ("?", [0x10, 0xBF]),
    ("ctrl+c", [0x11, 0x43]), ("delete", [0x2E]),
])
def test_windows_punctuation_uses_the_layout_not_its_character_code(windows, keys, sent):
    gate = ActionGate()
    windows.key(normalize_combo(keys), gate, gate.token())
    assert windows.user32.log == [("down", key) for key in sent] + [("up", key) for key in reversed(sent)]
    with pytest.raises(ComputerUseError, match="not supported"):
        windows.key(("\u00a7",), gate, gate.token())


@pytest.mark.parametrize("stop_after", range(1, 5))
@pytest.mark.parametrize("action", ["key", "click", "drag"])
def test_windows_stop_never_leaves_anything_held(windows, action, stop_after):
    gate = ActionGate()
    token = gate.token()
    windows.user32.after = lambda log: gate.stop() if len(log) >= stop_after else None
    try:
        if action == "key":
            windows.key(("ctrl", "shift", "c"), gate, token)
        elif action == "click":
            windows.click(5, 5, "left", 2, gate, token)
        else:
            windows.drag(5, 5, 90, 90, gate, token)
    except StoppedError:
        pass
    log = windows.user32.log
    buttons = [item for item in log if item in {"press", "release"}]
    assert not buttons or buttons[-1] == "release"
    down = {key for kind, key in (item for item in log if isinstance(item, tuple)) if kind == "down"}
    assert down <= {key for kind, key in (item for item in log if isinstance(item, tuple)) if kind == "up"}


def test_windows_types_emoji_and_line_breaks(windows):
    gate = ActionGate()
    windows.type_text("\U0001F600\n", gate, gate.token())
    assert windows.user32.log == [("down", 0xD83D), ("up", 0xD83D), ("down", 0xDE00), ("up", 0xDE00),
                                  ("down", 0x0D), ("up", 0x0D)]


def test_typed_text_refuses_control_characters():
    assert typed_units("a\r\nb\t") == ["a", "enter", "b", "tab"]
    with pytest.raises(ComputerUseError):
        typed_units("a\x1b")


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
