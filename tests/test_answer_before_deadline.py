"""DLQ-114: a run that has tool results answers from them before its time is up.

On 2026-12-25 a run made six good web searches and then expired during its seventh model step, so
its reader got no answer. The fake node here stands in for that slow model; no real node is asked.
"""

import asyncio
import json

import httpx
import pytest
import respx

from conftest import TEST_NODE_URL
from davellm_run_context import ANSWER_NOW, answer_reserve, has_tool_results
from test_agent_run_limits import DECISION_FIELDS, run_and_settle
from test_agent_lifecycle_api import AUTH, MODEL


def reply(content="", *calls):
    message = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = [{"id": f"call_{i}_{name}", "function": {"name": name, "arguments": arguments}}
                                 for i, (name, arguments) in enumerate(calls)]
    return httpx.Response(200, json={"message": message, "done": True})


def always_late(run_seconds, step_seconds):
    """A reserve larger than any limit: the first step after a tool result is already inside it."""
    return 10_000.0


class Node:
    """Answers each request with the next step: a response, or seconds to wait and then a response."""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.requests = []
        self.cancelled = 0

    async def __call__(self, request):
        self.requests.append(json.loads(request.content))
        wait, response = self.steps.pop(0)
        try:
            await asyncio.sleep(wait)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        return response

    def told_to_answer(self, index):
        body = self.requests[index]
        return not body.get("tools") and body["messages"][-1] == {"role": "system", "content": ANSWER_NOW}


async def run_with(router, node, **overrides):
    with respx.mock(assert_all_called=False) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        return await run_and_settle(router, **{"selected_tools": ["system.info"], **overrides})


@pytest.mark.asyncio
async def test_a_step_that_would_use_up_the_run_is_stopped_for_an_answer(router_factory):
    router, _, _ = router_factory(tools=True)
    node = Node((0, reply("", ("system.info", {}))), (30, reply("too late")), (0, reply("From what I found: done.")))
    final = await run_with(router, node, total_wall_seconds=4.0)

    assert final["status"] == "completed"
    assert final["snapshot"]["last_content"] == "From what I found: done."
    assert node.cancelled == 1 and len(node.requests) == 3
    assert node.requests[1]["tools"] and node.told_to_answer(2)
    assert any(message["role"] == "tool" for message in node.requests[2]["messages"])
    assert [usage["status"] for usage in final["model_usage"]] == ["completed", "cancelled", "completed"]
    assert ANSWER_NOW not in json.dumps(final["snapshot"]["transcript"])  # said to the model, never kept


@pytest.mark.asyncio
async def test_a_step_that_starts_late_is_asked_for_the_answer_at_once(router_factory):
    router, _, _ = router_factory(tools=True)
    router.answer_reserve = always_late
    node = Node((0, reply("", ("system.info", {}))), (0, reply("Answer.")))
    final = await run_with(router, node)
    assert final["status"] == "completed" and final["snapshot"]["last_content"] == "Answer."
    assert len(node.requests) == 2 and node.cancelled == 0 and node.told_to_answer(1)


@pytest.mark.asyncio
async def test_a_run_with_time_left_keeps_its_tools(router_factory):
    router, _, _ = router_factory(tools=True)
    node = Node((0, reply("", ("system.info", {}))), (0, reply("Answer.")))
    final = await run_with(router, node)
    assert final["status"] == "completed" and node.requests[1]["tools"]
    assert ANSWER_NOW not in json.dumps(node.requests)


@pytest.mark.asyncio
async def test_a_run_with_no_results_still_expires(router_factory):
    router, _, _ = router_factory(tools=True)
    node = Node((30, reply("too late")))
    final = await run_with(router, node, total_wall_seconds=1.0)
    assert final["status"] == "run_expired" and len(node.requests) == 1


@pytest.mark.parametrize("late_call", [
    reply("", ("system.info", {})),
    reply("", ("file.write", {"path": "x", "content": "x"})),
    reply(json.dumps({"name": "system.info", "arguments": {}})),
    reply("<tool_call>{\"name\": \"system.info\", \"arguments\": {}}</tool_call>"),
], ids=["offered", "not-offered", "json-text", "markup"])
@pytest.mark.asyncio
async def test_a_tool_call_in_place_of_the_answer_never_runs(router_factory, late_call):
    router, _, _ = router_factory(tools=True)
    router.answer_reserve = always_late
    node = Node((0, reply("", ("system.info", {}))), (0, late_call), (0, reply("Answer.")))
    final = await run_with(router, node)
    assert final["status"] == "completed" and final["snapshot"]["last_content"] == "Answer."
    assert final["snapshot"]["tool_calls"] == 1
    assert len(node.requests) == 3 and node.told_to_answer(1) and node.told_to_answer(2)


@pytest.mark.asyncio
async def test_the_limit_of_one_model_step_leaves_time_for_the_answer_too(router_factory):
    router, _, _ = router_factory(tools=True)
    router.HARNESS.model_timeout_seconds = 4.0
    node = Node((0, reply("", ("system.info", {}))), (30, reply("too late")), (0, reply("Answer.")))
    final = await run_with(router, node)
    assert final["status"] == "completed" and node.cancelled == 1 and node.told_to_answer(2)


@pytest.mark.asyncio
async def test_time_spent_on_an_approval_does_not_hurry_the_answer(router_factory, tmp_path):
    router, _, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    router.MODEL_INVENTORY["node-test"] = {MODEL}
    node = Node((0, reply("", ("file.write", {"path": str(tmp_path / "a.txt"), "content": "a"}))), (0, reply("Wrote it.")))
    with respx.mock(assert_all_called=False) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=router.app),
                                     base_url="http://router.test", headers=AUTH) as client:
            run_id = (await client.post("/tools/agent/runs", json={
                "messages": [{"role": "user", "content": "Write it"}], "node_id": "node-test", "model": MODEL,
                "selected_tools": ["file.write"], "total_wall_seconds": 5.0})).json()["run_id"]
            await asyncio.wait_for(asyncio.gather(*tuple(router.HOST_RUN_TASKS)), timeout=5)
            await asyncio.sleep(3.5)  # without credit for the wait, less than the reserve of 2 s would be left
            pending = (await client.get(f"/tools/agent/runs/{run_id}")).json()["snapshot"]["pending_call"]
            decided = await client.post(f"/tools/agent/runs/{run_id}/decisions", json={
                **{name: pending[name] for name in DECISION_FIELDS}, "decision": "approve"})
    assert decided.json()["status"] == "completed", decided.text
    assert node.requests[1]["tools"]


def test_the_reserve_is_four_minutes_and_less_for_a_shorter_limit():
    assert answer_reserve(900, 600) == 240
    assert answer_reserve(300, 600) == 120
    assert answer_reserve(900, 100) == 40


def test_results_of_an_earlier_question_do_not_count():
    old = [{"role": "user", "content": "a"}, {"role": "tool", "content": "{}"}]
    assert has_tool_results(old)
    assert not has_tool_results([*old, {"role": "user", "content": "b"}])
