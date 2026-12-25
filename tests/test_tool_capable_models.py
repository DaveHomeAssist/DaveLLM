"""DLQ-32: a tool run on a model that cannot call tools is refused before any node call.

Ollama checks a request that carries tools against the model's capability list and answers HTTP 400
when the list has no "tools" entry. The router reads the same list for the inventory (DLQ-31), so it
refuses first, with one fixed message the user can act on. A model whose list the router could not
read is unknown, not unable: it runs as before, and a refusal from the node reads the same message.
"""
import json
from pathlib import Path

import httpx
import pytest
import respx

from conftest import TEST_NODE_URL
from test_agent_lifecycle_api import AUTH, new_run, settled
from test_tool_ux import call, conversation, reply

REFUSAL_FIXTURE = Path(__file__).parent / "fixtures" / "davellm" / "node_refused_tools.json"
NOT_OFFERED_FIXTURE = Path(__file__).parent / "fixtures" / "davellm" / "tool_not_offered.json"
TOOLS_MODEL, PLAIN_MODEL, UNDESCRIBED_MODEL = "tools-model:latest", "plain-model:latest", "undescribed:latest"
SHOW = {
    TOOLS_MODEL: httpx.Response(200, json={"capabilities": ["completion", "tools"]}),
    PLAIN_MODEL: httpx.Response(200, json={"capabilities": ["completion", "vision"]}),
    UNDESCRIBED_MODEL: httpx.Response(500, text="runner busy"),
}
DONE = httpx.Response(200, json={"message": {"role": "assistant", "content": "Done."}, "done": True})
# What Ollama 0.20 answers when a request carries tools and the model's template has none.
REFUSAL = httpx.Response(400, json={"error": f"registry.ollama.ai/library/{UNDESCRIBED_MODEL} does not support tools"})


def described_inventory(client, mock):
    """Build the node's inventory through the real route, so the router has read each model's list."""
    mock.get(f"{TEST_NODE_URL}/api/tags").mock(return_value=httpx.Response(
        200, json={"models": [{"name": name, "model": name} for name in SHOW]}))
    mock.post(f"{TEST_NODE_URL}/api/show").mock(side_effect=lambda request: SHOW[json.loads(request.content)["model"]])
    listed = client.get("/nodes/node-test/models", headers=AUTH)
    assert listed.status_code == 200
    return {model["id"]: model["capabilities"] for model in listed.json()["models"]}


def legacy_run(client, model):
    return client.post("/tools/agent/run", headers=AUTH, json={
        "messages": [{"role": "user", "content": "Say done"}], "node_id": "node-test", "model": model,
    })


@pytest.fixture
def tool_router(router_factory):
    router, client, _ = router_factory(tools=True)
    with respx.mock(assert_all_called=False) as mock:
        capabilities = described_inventory(client, mock)
        assert capabilities == {TOOLS_MODEL: ["completion", "tools"], PLAIN_MODEL: ["completion", "vision"],
                                UNDESCRIBED_MODEL: None}
        yield router, client, mock


def test_a_run_on_a_model_without_tools_is_refused_before_any_node_call(tool_router):
    router, client, mock = tool_router
    chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=DONE)
    refused = new_run(client, model=PLAIN_MODEL)
    assert refused.status_code == 422
    assert refused.json()["detail"] == router.MODEL_WITHOUT_TOOLS
    assert chat.call_count == 0
    # Nothing was started, so nothing is left to stop, expire or record.
    assert router.HARNESS_STORE.run_count == 0
    assert not router.HOST_RUN_BINDINGS


def test_the_legacy_run_route_refuses_the_same_way(tool_router):
    router, client, mock = tool_router
    chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=DONE)
    refused = legacy_run(client, PLAIN_MODEL)
    assert refused.status_code == 422
    assert refused.json()["detail"] == router.MODEL_WITHOUT_TOOLS
    assert chat.call_count == 0


def test_the_refusal_says_what_to_do_and_names_no_model_or_node(tool_router):
    router, _, _ = tool_router
    message = router.MODEL_WITHOUT_TOOLS
    assert "cannot use tools" in message and "plain" in message
    for private in (PLAIN_MODEL, "node-test", TEST_NODE_URL, "registry.ollama.ai"):
        assert private not in message


def test_a_model_that_lists_tools_runs(tool_router):
    router, client, mock = tool_router
    chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=DONE)
    created = new_run(client, model=TOOLS_MODEL)
    assert created.status_code == 200, created.text
    assert settled(client, created.json()["run_id"])["status"] == "completed"
    assert legacy_run(client, TOOLS_MODEL).json()["status"] == "completed"
    assert chat.call_count == 2


def test_a_model_the_node_did_not_describe_runs_as_before(tool_router):
    router, client, mock = tool_router
    chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=DONE)
    created = new_run(client, model=UNDESCRIBED_MODEL)
    assert created.status_code == 200, created.text
    final = settled(client, created.json()["run_id"])
    assert final["status"] == "completed"
    assert final["terminal_explanation"] is None
    assert legacy_run(client, UNDESCRIBED_MODEL).json()["status"] == "completed"
    assert chat.call_count == 2


def test_a_node_refusal_for_missing_tool_support_reads_the_same_message(tool_router):
    router, client, mock = tool_router
    chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=REFUSAL)
    created = new_run(client, model=UNDESCRIBED_MODEL)
    assert created.status_code == 200, created.text
    final = settled(client, created.json()["run_id"])
    # The run keeps its existing status; the cause is a labelled harness report, not a model reply.
    assert final["status"] == "model_error"
    assert final["terminal_explanation"] == {
        "source": "harness", "reason_code": "model_without_tools",
        "message": router.MODEL_WITHOUT_TOOLS, "tool_errors": [],
    }
    assert final["model_usage"][-1]["status"] == "tools_unsupported"
    assert final["snapshot"]["last_content"] != router.MODEL_WITHOUT_TOOLS
    # One refused request: the router does not ask again.
    assert chat.call_count == 1


def test_the_saved_activity_keeps_the_cause_of_a_node_refusal(tool_router):
    """After a reload the chat shows the saved summary, so the cause is saved with it (finding L13)."""
    router, client, mock = tool_router
    refused, failed = conversation(client), conversation(client)
    mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
        REFUSAL, httpx.Response(500, json={"error": "model runner has unexpectedly stopped"}),
    ])
    for conversation_id in (refused, failed):
        settled(client, new_run(client, model=UNDESCRIBED_MODEL, conversation_id=conversation_id).json()["run_id"])
    saved = router.load_conversations()
    assert saved[refused]["tool_activity"]["0"] == {
        "status": "model_error", "calls": [],
        "reason_code": "model_without_tools", "message": router.MODEL_WITHOUT_TOOLS,
    }
    # Any other model error is saved as before.
    assert saved[failed]["tool_activity"]["0"] == {"status": "model_error", "calls": []}
    # The question is kept. The cause is display data beside it, never a chat turn a model reads back.
    assert [message["role"] for message in saved[refused]["messages"]] == ["user"]
    assert router.MODEL_WITHOUT_TOOLS not in json.dumps(saved[refused]["messages"])


def test_the_refusal_the_app_tests_read_is_what_the_routes_return(tool_router):
    """The app tests take the run and the saved activity from this file, so the routes are held to it."""
    router, client, mock = tool_router
    mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=REFUSAL)
    conversation_id = conversation(client)
    final = settled(client, new_run(client, model=UNDESCRIBED_MODEL, conversation_id=conversation_id).json()["run_id"])
    fixture = json.loads(REFUSAL_FIXTURE.read_text(encoding="utf-8"))
    assert {key: final[key] for key in fixture["run"]} == fixture["run"]
    shown = client.get(f"/conversations/{conversation_id}", headers=AUTH).json()
    assert shown["tool_activity"]["0"] == fixture["saved_activity"]
    assert fixture["saved_activity"]["message"] == router.MODEL_WITHOUT_TOOLS


def test_the_legacy_route_maps_a_node_refusal_to_the_same_422(tool_router):
    router, client, mock = tool_router
    chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=REFUSAL)
    refused = legacy_run(client, UNDESCRIBED_MODEL)
    assert refused.status_code == 422
    assert refused.json()["detail"] == router.MODEL_WITHOUT_TOOLS
    assert chat.call_count == 1


def test_a_refusal_after_a_tool_ran_keeps_the_transcript_on_the_legacy_route(tool_router):
    """A 422 would hide work already done, so only a refusal of the first request becomes one."""
    router, client, mock = tool_router
    chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
        reply(tool_calls=[call("call_info", "system.info", {})]), REFUSAL,
    ])
    ended = legacy_run(client, UNDESCRIBED_MODEL)
    assert ended.status_code == 200, ended.text
    assert ended.json()["status"] == "model_error"
    ran = [message for message in ended.json()["transcript"] if message["role"] == "tool"]
    assert [json.loads(message["content"])["status"] for message in ran] == ["success"]
    assert chat.call_count == 2


@pytest.mark.parametrize("answer", [
    httpx.Response(400, json={"error": "invalid options: num_ctx"}),
    httpx.Response(500, json={"error": "model runner has unexpectedly stopped"}),
    httpx.Response(400, text="does not support tools"),  # not Ollama's JSON error shape
])
def test_any_other_node_error_stays_a_plain_model_error(tool_router, answer):
    router, client, mock = tool_router
    mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=answer)
    created = new_run(client, model=UNDESCRIBED_MODEL)
    assert created.status_code == 200, created.text
    final = settled(client, created.json()["run_id"])
    assert final["status"] == "model_error"
    assert final["terminal_explanation"] is None
    assert final["model_usage"][-1]["status"] == "error"
    legacy = legacy_run(client, UNDESCRIBED_MODEL)
    assert legacy.status_code == 200 and legacy.json()["status"] == "model_error"


def test_a_later_inventory_that_lists_tools_lifts_the_refusal(tool_router, monkeypatch):
    """The refusal follows what the router last read from Ollama, so a model pulled again with a tool
    template runs once the inventory has been read again."""
    router, client, mock = tool_router
    mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=DONE)
    assert new_run(client, model=PLAIN_MODEL).status_code == 422
    monkeypatch.setitem(SHOW, PLAIN_MODEL, httpx.Response(200, json={"capabilities": ["completion", "tools"]}))
    monkeypatch.setattr(router, "SHOW_CACHE_SECONDS", 0.0)
    assert client.get("/nodes/node-test/models", headers=AUTH).status_code == 200
    created = new_run(client, model=PLAIN_MODEL)
    assert created.status_code == 200, created.text
    assert settled(client, created.json()["run_id"])["status"] == "completed"


# L13, second case: the model called a tool that was not offered -----------------------------------

def test_a_call_to_a_tool_that_was_not_offered_ends_the_run_with_its_own_reason(tool_router):
    router, client, mock = tool_router
    chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=reply(
        tool_calls=[call("call_private", "calc.eval", {"expression": "secret argument"})]))
    conversation_id = conversation(client)
    final = settled(client, new_run(
        client, model=TOOLS_MODEL, selected_tools=["system.info"], conversation_id=conversation_id).json()["run_id"])
    fixture = json.loads(NOT_OFFERED_FIXTURE.read_text(encoding="utf-8"))
    assert {key: final[key] for key in fixture["run"]} == fixture["run"]
    assert final["terminal_explanation"]["message"] == router.TOOL_NOT_OFFERED
    assert final["model_usage"][-1]["status"] == "tool_not_offered"
    # Refused: nothing ran, and the router did not ask again.
    assert final["snapshot"]["executed_call_ids"] == [] and chat.call_count == 1
    shown = client.get(f"/conversations/{conversation_id}", headers=AUTH).json()
    assert shown["tool_activity"]["0"] == fixture["saved_activity"]
    assert [message["role"] for message in shown["messages"]] == ["user"]
    # Neither the name the model chose nor its argument is in what is shown or saved.
    for told in (final["terminal_explanation"], shown["tool_activity"]):
        assert "calc.eval" not in json.dumps(told) and "secret argument" not in json.dumps(told)


def test_the_reason_keeps_the_calls_that_ran_before_it(tool_router):
    router, client, mock = tool_router
    mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
        reply(tool_calls=[call("call_info", "system.info", {})]),
        reply(tool_calls=[call("call_calc", "calc.eval", {"expression": "1+1"})]),
    ])
    conversation_id = conversation(client)
    final = settled(client, new_run(
        client, model=TOOLS_MODEL, selected_tools=["system.info"], conversation_id=conversation_id).json()["run_id"])
    assert final["status"] == "model_error"
    assert final["terminal_explanation"]["reason_code"] == "tool_not_offered"
    assert final["snapshot"]["executed_call_ids"] == ["call_info"]
    saved = router.load_conversations()[conversation_id]["tool_activity"]["0"]
    assert [step["name"] for step in saved["calls"]] == ["system.info"]
    assert saved["reason_code"] == "tool_not_offered"


OTHER_CALL = {"tool": "file.read", "arguments": {"path": "README.md"}}


@pytest.mark.parametrize("message", [
    {"content": json.dumps(OTHER_CALL)},
    {"content": json.dumps({"name": "file.read", "arguments": json.dumps(OTHER_CALL["arguments"])})},
    {"content": "```json\n" + json.dumps(OTHER_CALL) + "\n```"},
    {"content": json.dumps(OTHER_CALL), "tool_calls": []},
    {"content": json.dumps(OTHER_CALL), "tool_calls": None},
], ids=["tool", "name", "fenced", "empty_tool_calls", "null_tool_calls"])
def test_a_call_written_as_json_is_held_to_the_offered_tools(tool_router, message):
    router, client, mock = tool_router
    chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
        httpx.Response(200, json={"message": {"role": "assistant", **message}, "done": True}), DONE])
    final = settled(client, new_run(client, model=TOOLS_MODEL, selected_tools=["system.info"]).json()["run_id"])
    assert final["terminal_explanation"]["reason_code"] == "tool_not_offered"
    assert final["snapshot"]["executed_call_ids"] == [] and chat.call_count == 1


def test_the_offered_tools_are_checked_on_the_message_the_harness_runs(tool_router):
    """DaveHarness reads ``choices`` before ``message``, so the check has to as well."""
    router, client, mock = tool_router
    mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[httpx.Response(200, json={
        "message": {"role": "assistant", "content": "Done."},
        "choices": [{"message": {"role": "assistant", "content": json.dumps(OTHER_CALL)}}],
    }), DONE])
    final = settled(client, new_run(client, model=TOOLS_MODEL, selected_tools=["system.info"]).json()["run_id"])
    assert final["terminal_explanation"]["reason_code"] == "tool_not_offered"
    assert final["snapshot"]["executed_call_ids"] == []


def test_an_offered_tool_called_as_json_still_runs(tool_router):
    router, client, mock = tool_router
    mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
        reply(content=json.dumps({"tool": "system.info", "arguments": {}})), DONE])
    final = settled(client, new_run(client, model=TOOLS_MODEL, selected_tools=["system.info"]).json()["run_id"])
    assert final["status"] == "completed" and len(final["snapshot"]["executed_call_ids"]) == 1


def test_a_json_answer_that_names_no_registered_tool_does_not_end_the_run(tool_router):
    router, client, mock = tool_router
    mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=[
        reply(content=json.dumps({"name": "Ada", "role": "engineer"})), DONE])
    final = settled(client, new_run(client, model=TOOLS_MODEL, selected_tools=["system.info"]).json()["run_id"])
    assert final["status"] == "completed" and final["terminal_explanation"] is None
    assert [step["status"] for step in final["model_usage"]] == ["completed", "completed"]
