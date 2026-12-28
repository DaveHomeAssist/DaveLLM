"""Opt-in lifecycle limits, exercised with fake providers only."""

import asyncio
import gc
import json
import time
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx

from conftest import TEST_NODE_URL
from test_agent_lifecycle_api import AUTH, MODEL, inventory, new_run


def settled(client, run_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        result = client.get(f"/tools/agent/runs/{run_id}", headers=AUTH).json()
        if result["status"] not in {"created", "running"}:
            return result
        time.sleep(0.02)
    raise AssertionError(f"Run did not settle: {result['status']}")


async def run_and_settle(router, **overrides):
    # Keep creation, background work and polling on one event loop. A synchronous
    # TestClient without a lifespan context closes its portal after each request.
    router.MODEL_INVENTORY["node-test"] = {MODEL}
    request = {"messages": [{"role": "user", "content": "Say done"}],
               "node_id": "node-test", "model": MODEL, **overrides}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=router.app),
                                base_url="http://router.test", headers=AUTH) as client:
        created = await client.post("/tools/agent/runs", json=request)
        assert created.status_code == 200, created.text
        run_id = created.json()["run_id"]
        await asyncio.wait_for(asyncio.gather(*tuple(router.HOST_RUN_TASKS)), timeout=5)
        final = (await client.get(f"/tools/agent/runs/{run_id}")).json()
        assert final["status"] not in {"created", "running"}
        return final


@pytest.mark.parametrize("field,value", [
    ("max_input_tokens", 0), ("max_input_tokens", 262145),
    ("max_input_tokens", True), ("max_input_tokens", 1.5),
    ("total_wall_seconds", 0), ("total_wall_seconds", 901),
    ("total_wall_seconds", True), ("total_wall_seconds", "nan"),
])
def test_invalid_limit_never_creates_run(router_factory, field, value):
    router, client, _ = router_factory(tools=True)
    assert new_run(client, **{field: value}).status_code == 422
    assert router.HARNESS_STORE.run_count == 0


def test_initial_limit_rejects_without_provider_call(router_factory):
    router, client, _ = router_factory(tools=True)
    with respx.mock(assert_all_called=True) as mock:
        inventory(client, mock)
        assert new_run(client, max_input_tokens=1).status_code == 413
    assert router.HARNESS_STORE.run_count == 0


def test_default_deadline_usage_and_selected_schema_estimate(router_factory):
    router, client, _ = router_factory(tools=True)
    with respx.mock(assert_all_called=True) as mock:
        inventory(client, mock)
        route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=httpx.Response(
            200, json={"message": {"role": "assistant", "content": "done"},
                       "prompt_eval_count": 42, "eval_count": 7, "done": True},
        ))
        created = new_run(client, selected_tools=["system.info"], max_tokens=1024)
        final = settled(client, created.json()["run_id"])
    assert final["status"] == "completed"
    assert final["limits"] == {"max_input_tokens": None, "total_wall_seconds": 900.0}
    payload = json.loads(route.calls.last.request.content)
    assert payload["options"]["num_predict"] == 1024
    assert len(route.calls) == 1
    usage = final["model_usage"][0]
    expected = max(1, len(json.dumps(payload["tools"], ensure_ascii=False, separators=(",", ":"))) // 3)
    assert usage["estimated_input_tokens"] == expected + router.tool_run_message_tokens(payload["messages"])
    assert usage["request_sent"] is True and usage["status"] == "completed"
    assert usage["prompt_tokens"] == 42 and usage["generated_tokens"] == 7
    snapshot = final["snapshot"]
    assert 899 <= (datetime.fromisoformat(snapshot["deadline_at"]) - datetime.fromisoformat(snapshot["created_at"])).total_seconds() <= 900


@pytest.mark.asyncio
async def test_growth_after_tool_result_is_refused_before_second_request(router_factory, tmp_path):
    (tmp_path / "large.txt").write_text("x" * 5000)
    router, _, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    messages = [{"role": "user", "content": "Read large.txt then report"}]
    schemas = [s for s in router.HARNESS_REGISTRY.model_schemas() if s["function"]["name"] == "file.read"]
    # DL-TOOLUX-01 A4: the run also carries its context message, so the first request's estimate includes it.
    sent = router.with_run_context(messages, router.tool_run_context(
        now=datetime.now().astimezone(), roots=router.TOOL_ROOTS,
        node_ids=[item.id for item in router.NODE_CONFIGS], selected_tools=["file.read"],
    ))
    limit = max(1, len(json.dumps(schemas, ensure_ascii=False, separators=(",", ":"))) // 3) + router.tool_run_message_tokens(sent) + 100
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=httpx.Response(
            200, json={"message": {"role": "assistant", "content": "", "tool_calls": [
                {"id": "read_once", "function": {"name": "file.read", "arguments": {"path": str(tmp_path / "large.txt")}}},
            ]}, "done": True},
        ))
        final = await run_and_settle(router, messages=messages, selected_tools=["file.read"],
                                     max_input_tokens=limit)
    assert len(route.calls) == 1
    assert final["status"] == "model_error"
    assert final["terminal_explanation"]["reason_code"] == "input_limit"
    assert final["terminal_explanation"]["source"] == "harness"
    assert final["model_usage"][-1]["request_sent"] is False
    assert final["model_usage"][-1]["estimated_input_tokens"] > limit
    assert final["model_usage"][0]["generated_tokens"] is None
    assert final["snapshot"]["last_content"] != final["terminal_explanation"]["message"]


@pytest.mark.asyncio
async def test_short_deadline_cancels_owned_provider_and_stops_run(router_factory):
    router, _, _ = router_factory(tools=True)
    cancelled = []
    received = []

    async def slow_provider(request):
        received.append(request)
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise
        return httpx.Response(200, json={"message": {"content": "too late"}})

    # RESPX records a route call after its callback returns; cancellation cannot
    # return a response, so count entry to the fake provider instead.
    with respx.mock(assert_all_called=False) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=slow_provider)
        started = time.monotonic()
        final = await run_and_settle(router, total_wall_seconds=1.0, selected_tools=["system.info"])
    assert time.monotonic() - started < 3
    assert final["status"] == "run_expired" and final["reason_code"] == "run_expired"
    assert final["limits"]["total_wall_seconds"] == 1.0
    assert cancelled == [True] and len(received) == 1
    assert final["model_usage"][0]["status"] == "cancelled"
    assert final["snapshot"]["model_inflight"] is False


@pytest.mark.asyncio
async def test_step_limit_still_caps_provider_requests(router_factory):
    router, _, _ = router_factory(tools=True)
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=httpx.Response(
            200, json={"message": {"role": "assistant", "content": "", "tool_calls": [
                {"id": "sys_once", "function": {"name": "system.info", "arguments": {}}},
            ]}, "eval_count": 1, "done": True},
        ))
        final = await run_and_settle(router, step_limit=1, max_input_tokens=4000,
                                     total_wall_seconds=180, selected_tools=["system.info"],
                                     max_tokens=1024)
    assert len(route.calls) == 1 and final["status"] == "step_limit"
    assert final["limits"] == {"max_input_tokens": 4000, "total_wall_seconds": 180.0}


# DLQ-42: the work that follows an approval --------------------------------------------------------

DECISION_FIELDS = ("call_id", "digest", "definition_fingerprint", "permission", "nonce")


class ApprovedWork:
    """A fake node for runs that each write one file once approved, then keep the model busy.

    A run's first model step asks to write the run's own file, which pauses the run for approval.
    The step after the approved write holds until `release` is set, as a model that is still
    answering does. `working` names the runs whose approved write ran and whose next step began.
    """

    def __init__(self, folder):
        self.folder = folder
        self.release = asyncio.Event()
        self.working = []

    def target(self, name):
        return self.folder / f"{name}.txt"

    async def __call__(self, request):
        messages = json.loads(request.content)["messages"]
        name = next(item["content"] for item in reversed(messages) if item["role"] == "user")
        if not any(item["role"] == "tool" for item in messages):
            return httpx.Response(200, json={"message": {"role": "assistant", "content": "", "tool_calls": [
                {"id": f"call_{name}", "function": {"name": "file.write", "arguments": {
                    "path": str(self.target(name)), "content": "approved"}}},
            ]}, "done": True})
        self.working.append(name)
        await self.release.wait()
        return httpx.Response(200, json={"message": {"role": "assistant", "content": f"Wrote {name}."}, "done": True})


def lifecycle_client(router):
    # One event loop for the requests and the run tasks, as under uvicorn. A request that is
    # cancelled here cancels its handler, which is the most a server does when a client goes away.
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=router.app),
                             base_url="http://router.test", headers=AUTH)


def run_request(name, **overrides):
    return {"messages": [{"role": "user", "content": name}], "node_id": "node-test", "model": MODEL,
            "selected_tools": ["file.write"], **overrides}


async def paused_run(router, client, name, **overrides):
    created = await client.post("/tools/agent/runs", json=run_request(name, **overrides))
    assert created.status_code == 200, created.text
    run_id = created.json()["run_id"]
    await asyncio.wait_for(asyncio.gather(*tuple(router.HOST_RUN_TASKS)), timeout=5)
    paused = (await client.get(f"/tools/agent/runs/{run_id}")).json()
    assert paused["status"] == "approval_required", paused["status"]
    pending = paused["snapshot"]["pending_call"]
    return run_id, {**{key: pending[key] for key in DECISION_FIELDS}, "decision": "approve"}


async def until(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "the condition did not come true in time"
        await asyncio.sleep(0.01)


async def finished(router, client, run_id):
    await asyncio.wait_for(asyncio.gather(*tuple(router.HOST_RUN_TASKS)), timeout=5)
    return (await client.get(f"/tools/agent/runs/{run_id}")).json()


def approval_router(router_factory, tmp_path, answer_seconds):
    router, _, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    router.MODEL_INVENTORY["node-test"] = {MODEL}
    router.DECISION_ANSWER_SECONDS = answer_seconds
    return router, ApprovedWork(tmp_path)


@pytest.mark.asyncio
async def test_a_fifth_run_is_refused_while_four_approved_runs_are_still_working(router_factory, tmp_path):
    router, node = approval_router(router_factory, tmp_path, answer_seconds=0.05)
    names = ["one", "two", "three", "four"]
    assert len(names) == router.MAX_ACTIVE_HARNESS_RUNS
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        async with lifecycle_client(router) as client:
            paused = [await paused_run(router, client, name) for name in names]
            assert not router.HOST_RUN_TASKS, "a run that waits for approval does no work"
            decisions = [asyncio.ensure_future(client.post(f"/tools/agent/runs/{run_id}/decisions", json=body))
                         for run_id, body in paused]
            try:
                await until(lambda: sorted(node.working) == sorted(names))
                fifth = await client.post("/tools/agent/runs", json=run_request("five"))
                refused = fifth.status_code, fifth.json().get("detail")
            finally:
                node.release.set()
                answers = await asyncio.wait_for(asyncio.gather(*decisions), timeout=5)
            assert refused == (429, "Too many active tool runs"), "approved work was not counted"
            assert [answer.status_code for answer in answers] == [200] * 4
            final = [await finished(router, client, run_id) for run_id, _ in paused]
            assert [item["status"] for item in final] == ["completed"] * 4
            assert [node.target(name).read_text() for name in names] == ["approved"] * 4
            # The work has ended, so there is room for a run again.
            assert not router.HOST_RUN_TASKS
            await paused_run(router, client, "six")


@pytest.mark.asyncio
async def test_a_decision_answers_with_the_run_state_while_the_approved_work_goes_on(router_factory, tmp_path):
    router, node = approval_router(router_factory, tmp_path, answer_seconds=0.05)
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        async with lifecycle_client(router) as client:
            run_id, body = await paused_run(router, client, "note")
            paused_version = router.HARNESS.snapshot(run_id).snapshot.optimistic_version
            try:
                answer = await asyncio.wait_for(
                    client.post(f"/tools/agent/runs/{run_id}/decisions", json=body), timeout=3)
                assert answer.status_code == 200, answer.text
                state = answer.json()
                # The decision is applied and spent before the answer leaves; the work goes on behind it.
                assert state["status"] == "running" and state["snapshot"]["pending_call"] is None
                assert state["snapshot"]["executed_call_ids"] == [body["call_id"]]
                assert len(state["snapshot"]["used_decision_ids"]) == 1
                # The page tells an older answer from a newer one by this number, which only grows.
                answered_version = state["snapshot"]["optimistic_version"]
                assert type(answered_version) is int and answered_version > paused_version
                assert len(router.HOST_RUN_TASKS) == 1, "the approved work is a run task"
                replay = await client.post(f"/tools/agent/runs/{run_id}/decisions", json=body)
                assert (replay.status_code, replay.json()["detail"]) == (409, "Run has no pending approval")
                await until(lambda: node.working == ["note"])
            finally:
                node.release.set()
            final = await finished(router, client, run_id)
    assert final["status"] == "completed" and final["snapshot"]["last_content"] == "Wrote note."
    assert final["snapshot"]["optimistic_version"] > answered_version
    assert node.target("note").read_text() == "approved"
    assert len(final["snapshot"]["used_decision_ids"]) == 1


@pytest.mark.asyncio
async def test_a_dropped_decision_request_does_not_cancel_the_approved_work(router_factory, tmp_path):
    # A long answer time keeps the request waiting, so the cancellation below reaches a live request.
    router, node = approval_router(router_factory, tmp_path, answer_seconds=30)
    conversation_id = "conv_dropped_decision"
    router.CONVERSATIONS[conversation_id] = {
        "conversation_id": conversation_id, "user_id": "default", "title": "New Conversation", "messages": [],
    }
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        async with lifecycle_client(router) as client:
            run_id, body = await paused_run(router, client, "note", conversation_id=conversation_id)
            request = asyncio.ensure_future(client.post(f"/tools/agent/runs/{run_id}/decisions", json=body))
            try:
                await until(lambda: node.working == ["note"])
                assert not request.done(), "the request was meant to be waiting when it is dropped"
                request.cancel()
                await asyncio.gather(request, return_exceptions=True)
                assert request.cancelled()
            finally:
                node.release.set()
            final = await finished(router, client, run_id)
    assert final["status"] == "completed", "the approved work ended with the request that started it"
    assert node.target("note").read_text() == "approved"
    # The router recorded the run itself: nobody was left to ask for it.
    assert router.CONVERSATIONS[conversation_id]["messages"] == [
        {"role": "user", "content": "note"}, {"role": "assistant", "content": "Wrote note."},
    ]


@pytest.mark.asyncio
async def test_stop_run_ends_approved_work_and_frees_its_place(router_factory, tmp_path):
    router, node = approval_router(router_factory, tmp_path, answer_seconds=0.05)
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        async with lifecycle_client(router) as client:
            run_id, body = await paused_run(router, client, "stopped")
            try:
                answer = await asyncio.wait_for(
                    client.post(f"/tools/agent/runs/{run_id}/decisions", json=body), timeout=3)
                assert answer.json()["status"] == "running"
                await until(lambda: node.working == ["stopped"])
                stopped = await asyncio.wait_for(client.post(f"/tools/agent/runs/{run_id}/cancel"), timeout=5)
                assert stopped.status_code == 200, stopped.text
                final = await finished(router, client, run_id)
            finally:
                node.release.set()
            assert final["status"] == "cancelled", final["status"]
            # The approved write ran before the stop; the model step after it did not finish.
            assert node.target("stopped").read_text() == "approved"
            assert final["snapshot"]["last_content"] in (None, "")
            assert not router.HOST_RUN_TASKS
            await paused_run(router, client, "next")


@pytest.mark.asyncio
async def test_two_decisions_at_once_apply_one_and_refuse_the_other(router_factory, tmp_path):
    router, node = approval_router(router_factory, tmp_path, answer_seconds=0.05)
    node.release.set()
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        async with lifecycle_client(router) as client:
            run_id, body = await paused_run(router, client, "note")
            # Called as functions, so both reach the route in the same turn of the event loop: the
            # second passes the route's own checks before the first has been applied.
            approve = router.LifecycleDecisionRequest(**body)
            reject = router.LifecycleDecisionRequest(**{**body, "decision": "reject"})
            first, second = await asyncio.gather(
                router.decide_agent_run(run_id, approve, user_id="default"),
                router.decide_agent_run(run_id, reject, user_id="default"),
                return_exceptions=True,
            )
            assert isinstance(first, dict) and first["status"] in {"running", "completed"}, first
            assert isinstance(second, router.HTTPException), second
            assert (second.status_code, second.detail) == (409, "Run has no pending approval")
            final = await finished(router, client, run_id)
    assert final["status"] == "completed" and node.target("note").read_text() == "approved"
    assert len(final["snapshot"]["used_decision_ids"]) == 1


@pytest.mark.asyncio
async def test_a_decision_that_ends_or_pauses_the_run_at_once_answers_with_that_state(router_factory, tmp_path):
    router, node = approval_router(router_factory, tmp_path, answer_seconds=5)
    node.release.set()
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        async with lifecycle_client(router) as client:
            run_id, body = await paused_run(router, client, "quick")
            started = time.monotonic()
            approved = await client.post(f"/tools/agent/runs/{run_id}/decisions", json=body)
            assert approved.json()["status"] == "completed", "work that ends in the answer time is in the answer"
            other_id, other = await paused_run(router, client, "refused")
            rejected = await client.post(f"/tools/agent/runs/{other_id}/decisions",
                                         json={**other, "decision": "reject"})
            assert rejected.json()["status"] == rejected.json()["reason_code"] == "approval_rejected"
            assert time.monotonic() - started < 4, "neither answer waited out the answer time"
            assert not router.HOST_RUN_TASKS and not node.target("refused").exists()


@pytest.mark.asyncio
async def test_approved_work_that_fails_after_the_answer_leaves_a_trace_and_frees_its_place(router_factory, tmp_path):
    router, node = approval_router(router_factory, tmp_path, answer_seconds=0.01)
    reached = asyncio.Event()

    async def failing_decide(_decision):
        await reached.wait()
        raise RuntimeError("the run store refused the write")

    with respx.mock(assert_all_called=False) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        async with lifecycle_client(router) as client:
            run_id, body = await paused_run(router, client, "note")
            router.HARNESS.decide = failing_decide
            answer = await asyncio.wait_for(
                client.post(f"/tools/agent/runs/{run_id}/decisions", json=body), timeout=3)
            assert answer.status_code == 200 and len(router.HOST_RUN_TASKS) == 1
            reached.set()
            await until(lambda: not router.HOST_RUN_TASKS)
            later = (await client.get(f"/tools/agent/runs/{run_id}")).json()
    assert [(item["event"], item["detail"]) for item in router.RECENT_ERRORS] == [("tool_run_task", "RuntimeError")]
    # DLQ-56: the decision was never applied, so the run still waits for one. Its approval ends it
    # when it runs out, and nothing says that the router ended it.
    assert (later["status"], later["terminal_explanation"]) == ("approval_required", None)
    assert later["snapshot"]["pending_call"]["call_id"] == "call_note"


def test_a_router_from_the_fixture_waits_for_approved_work_before_it_answers(router_factory):
    """L21: many tests read the next pause or the end of a run from a decision's answer.

    The router answers after DECISION_ANSWER_SECONDS at the latest, with the run as it is, so at the
    product's one second such a test passes or fails with the speed of the machine. A router from
    the fixture gives the work the time it takes. The tests above set their own, shorter time.
    """
    router, _, _ = router_factory(tools=True)
    assert router.DECISION_ANSWER_SECONDS >= 30, "a slow machine fails tests that read a decision's answer"


# L15: an approval that nobody answers ------------------------------------------------------------

def approval_ends_in(router, monkeypatch, seconds):
    """Pause the next run as if its 300 second approval had begun long enough ago to end in ``seconds``."""
    real = router.HARNESS.clock
    monkeypatch.setattr(router.HARNESS, "clock", lambda: real() - timedelta(seconds=300 - seconds))
    return lambda: monkeypatch.setattr(router.HARNESS, "clock", real)


def run_state(router, run_id):
    # The harness's own record: no request, so nothing but the router itself can have ended the run.
    return router.HARNESS.snapshot(run_id)


@pytest.mark.asyncio
async def test_an_approval_that_runs_out_ends_the_run_with_no_request(router_factory, tmp_path, monkeypatch):
    router, node = approval_router(router_factory, tmp_path, answer_seconds=0.05)
    conversation_id = "conv_unanswered"
    router.CONVERSATIONS[conversation_id] = {
        "conversation_id": conversation_id, "user_id": "default", "title": "New Conversation", "messages": [],
    }
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        async with lifecycle_client(router) as client:
            restore = approval_ends_in(router, monkeypatch, 1.0)
            run_id, _ = await paused_run(router, client, "note", conversation_id=conversation_id)
            restore()
            expires_at = datetime.fromisoformat(run_state(router, run_id).snapshot.pending_call.expires_at)
            await until(lambda: run_state(router, run_id).status != "approval_required")
    ended = run_state(router, run_id)
    assert (ended.status, ended.snapshot.pending_call) == ("run_expired", None)
    late = (datetime.fromisoformat(ended.snapshot.updated_at) - expires_at).total_seconds()
    assert 0 <= late < 3, f"the end time is {late} s after the approval ran out"
    assert not node.target("note").exists()
    # It was recorded as it ended, too.
    assert router.CONVERSATIONS[conversation_id]["tool_activity"]["0"]["status"] == "run_expired"
    await until(lambda: not router.APPROVAL_TIMERS)


@pytest.mark.asyncio
async def test_a_decision_in_time_wins_and_the_next_pause_gets_its_own_time(router_factory, tmp_path, monkeypatch):
    router, node = approval_router(router_factory, tmp_path, answer_seconds=5)
    node.release.set()
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        async with lifecycle_client(router) as client:
            restore = approval_ends_in(router, monkeypatch, 1.5)
            run_id, body = await paused_run(router, client, "note")
            restore()
            assert len(router.APPROVAL_TIMERS) == 1
            assert not router.HOST_RUN_TASKS, "a run that waits for approval holds no place"
            answer = await client.post(f"/tools/agent/runs/{run_id}/decisions", json=body)
            assert answer.json()["status"] == "completed", answer.text
            await until(lambda: not router.APPROVAL_TIMERS)
            assert run_state(router, run_id).status == "completed"
            assert node.target("note").read_text() == "approved"


@pytest.mark.asyncio
async def test_shutdown_leaves_no_approval_timer_behind(router_factory, tmp_path):
    router, node = approval_router(router_factory, tmp_path, answer_seconds=0.05)
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        async with lifecycle_client(router) as client:
            await paused_run(router, client, "note")
            timers = list(router.APPROVAL_TIMERS.values())
            assert len(timers) == 1 and not timers[0].done()
            await router.shutdown_event()
    assert timers[0].done() and not router.APPROVAL_TIMERS


# DLQ-56: a run whose task failed ------------------------------------------------------------------

TASK_FAILED_FIXTURE = Path(__file__).parent / "fixtures" / "davellm" / "run_task_failed.json"
FAULT = "the run store refused the write to /srv/private/runs"
TRACE = [("tool_run_task", "RuntimeError")]


def refuse_one_write(router, monkeypatch, when):
    """Make the run store refuse one write with an error of its own: the first one ``when`` is true for.

    This is a failure put in on purpose. No part of the router raises it by itself, and the harness
    does not expect it, so it ends the run's task and leaves the run in the store as it was.
    """
    real = router.HARNESS_STORE.compare_and_swap
    refused = []

    def swap(run_id, expected_version, snapshot):
        if not refused and when(snapshot):
            refused.append(run_id)
            raise RuntimeError(FAULT)
        return real(run_id, expected_version, snapshot)

    monkeypatch.setattr(router.HARNESS_STORE, "compare_and_swap", swap)
    return refused


def saved_chat(router, conversation_id):
    router.CONVERSATIONS[conversation_id] = {
        "conversation_id": conversation_id, "user_id": "default", "title": "New Conversation", "messages": [],
    }
    return conversation_id


def traces(router):
    return [(item["event"], item["detail"]) for item in router.RECENT_ERRORS]


def ending(run):
    return run["status"], (run["terminal_explanation"] or {}).get("reason_code")


def tool_router(router_factory):
    router, _, _ = router_factory(tools=True)
    router.MODEL_INVENTORY["node-test"] = {MODEL}
    return router


def answer(content="", tool_calls=None):
    message = {"role": "assistant", "content": content, **({"tool_calls": tool_calls} if tool_calls else {})}
    return httpx.Response(200, json={"message": message, "done": True})


@pytest.mark.asyncio
async def test_a_run_whose_task_fails_is_ended_with_a_fixed_cause_and_recorded(router_factory, monkeypatch, caplog):
    router = tool_router(router_factory)
    conversation_id = saved_chat(router, "conv_failed_task")
    # The model answers, and the write that would complete the run is the one that fails.
    refused = refuse_one_write(router, monkeypatch, lambda snapshot: snapshot.status == "completed")
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=answer("Done."))
        async with lifecycle_client(router) as client:
            created = await client.post("/tools/agent/runs", json={
                "messages": [{"role": "user", "content": "Say done"}], "node_id": "node-test", "model": MODEL,
                "conversation_id": conversation_id})
            assert created.status_code == 200, created.text
            run_id = created.json()["run_id"]
            await until(lambda: not router.HOST_RUN_TASKS)
            ended = (await client.get(f"/tools/agent/runs/{run_id}")).json()
            shown = (await client.get(f"/conversations/{conversation_id}")).json()
    assert refused == [run_id]
    fixture = json.loads(TASK_FAILED_FIXTURE.read_text(encoding="utf-8"))
    # The harness's record still held the model step as in progress, so it cannot say that the step ended.
    assert {key: ended[key] for key in fixture["run"]} == fixture["run"]
    assert ended["terminal_explanation"]["message"] == router.RUN_TASK_FAILED
    assert traces(router) == TRACE
    # Recorded like any other ended run: the question, once, with what the run card showed.
    assert [message["role"] for message in shown["messages"]] == ["user"]
    assert shown["tool_activity"]["0"] == fixture["saved_activity"]
    # Nothing that is shown or saved holds the error's own text.
    for told in (ended, shown, router.RECENT_ERRORS, router.CONVERSATIONS[conversation_id]):
        assert FAULT not in json.dumps(told) and "/srv/private" not in json.dumps(told)
    # Nor does the log: the event loop writes a failed task's error there when nobody has read it.
    gc.collect()
    assert "/srv/private" not in caplog.text


@pytest.mark.asyncio
async def test_a_run_that_fails_between_two_steps_ends_as_cancelled_and_keeps_the_step_that_ran(
        router_factory, monkeypatch):
    router = tool_router(router_factory)
    conversation_id = saved_chat(router, "conv_failed_between")
    # The first step's call runs and is saved; the write that begins the second model step fails.
    refuse_one_write(router, monkeypatch, lambda snapshot: snapshot.model_inflight and snapshot.steps == 2)
    with respx.mock(assert_all_called=True) as mock:
        chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=answer(tool_calls=[
            {"id": "call_info", "type": "function", "function": {"name": "system.info", "arguments": {}}}]))
        async with lifecycle_client(router) as client:
            created = await client.post("/tools/agent/runs", json={
                "messages": [{"role": "user", "content": "Which system is this?"}], "node_id": "node-test",
                "model": MODEL, "selected_tools": ["system.info"], "conversation_id": conversation_id})
            assert created.status_code == 200, created.text
            run_id = created.json()["run_id"]
            await until(lambda: not router.HOST_RUN_TASKS)
            ended = (await client.get(f"/tools/agent/runs/{run_id}")).json()
    # Nothing was in progress in the harness's record, so the run ends as stopped.
    assert ending(ended) == ("cancelled", "run_task_failed")
    assert ended["snapshot"]["executed_call_ids"] == ["call_info"] and chat.call_count == 1
    saved = router.CONVERSATIONS[conversation_id]["tool_activity"]["0"]
    assert [(step["name"], step["status"]) for step in saved["calls"]] == [("system.info", "success")]
    assert (saved["status"], saved["reason_code"], saved["message"]) == (
        "cancelled", "run_task_failed", router.RUN_TASK_FAILED)
    assert traces(router) == TRACE


@pytest.mark.asyncio
async def test_approved_work_that_fails_ends_its_run_and_the_decision_answers_with_that_end(
        router_factory, tmp_path, monkeypatch):
    router, node = approval_router(router_factory, tmp_path, answer_seconds=5)
    node.release.set()
    with respx.mock(assert_all_called=True) as mock:
        mock.post(f"{TEST_NODE_URL}/api/chat").mock(side_effect=node)
        async with lifecycle_client(router) as client:
            run_id, body = await paused_run(router, client, "note")
            refuse_one_write(router, monkeypatch, lambda snapshot: snapshot.status == "completed")
            decided = await client.post(f"/tools/agent/runs/{run_id}/decisions", json=body)
            await until(lambda: not router.HOST_RUN_TASKS)
            later = (await client.get(f"/tools/agent/runs/{run_id}")).json()
    # The answer is the run as it ended, and never the error.
    assert decided.status_code == 200, decided.text
    assert FAULT not in decided.text
    for told in (decided.json(), later):
        assert told["status"] == "cancellation_failed"
        assert told["terminal_explanation"] == {
            "source": "harness", "reason_code": "run_task_failed", "message": router.RUN_TASK_FAILED,
            "tool_errors": []}
    # The approved write ran before the failure, and the run's record says so.
    assert node.target("note").read_text() == "approved"
    assert later["snapshot"]["executed_call_ids"] == ["call_note"]
    assert traces(router) == TRACE


@pytest.mark.asyncio
async def test_a_run_that_could_not_be_started_leaves_a_trace_and_nothing_else(router_factory, monkeypatch):
    router = tool_router(router_factory)
    conversation_id = saved_chat(router, "conv_not_started")

    async def failing_start(_request):
        raise RuntimeError(FAULT)

    monkeypatch.setattr(router.HARNESS, "start", failing_start)
    async with lifecycle_client(router) as client:
        refusal = await client.post("/tools/agent/runs", json={
            "messages": [{"role": "user", "content": "Say done"}], "node_id": "node-test", "model": MODEL,
            "conversation_id": conversation_id})
        await until(lambda: not router.HOST_RUN_TASKS)
    assert (refusal.status_code, refusal.json()) == (500, {"detail": "Run could not be started"})
    assert traces(router) == TRACE
    # No run was handed out, so there is none to read and no question to save.
    assert not router.HOST_RUN_BINDINGS and router.HARNESS_STORE.run_count == 0
    assert router.CONVERSATIONS[conversation_id]["messages"] == []


@pytest.mark.asyncio
async def test_a_run_that_fails_in_its_first_turn_after_it_was_stored_is_answered_as_an_ended_run(
        router_factory, monkeypatch):
    router = tool_router(router_factory)
    conversation_id = saved_chat(router, "conv_failed_first_turn")
    # The run is stored and running; the write that begins its first model step fails.
    refuse_one_write(router, monkeypatch, lambda snapshot: snapshot.model_inflight and snapshot.steps == 1)
    with respx.mock(assert_all_called=False) as mock:
        chat = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=answer("Done."))
        async with lifecycle_client(router) as client:
            created = await client.post("/tools/agent/runs", json={
                "messages": [{"role": "user", "content": "Say done"}], "node_id": "node-test", "model": MODEL,
                "conversation_id": conversation_id})
            await until(lambda: not router.HOST_RUN_TASKS)
    assert created.status_code == 200, created.text
    ended = created.json()
    assert ending(ended) == ("cancelled", "run_task_failed")
    assert chat.call_count == 0, "no model was asked"
    assert [message["role"] for message in router.CONVERSATIONS[conversation_id]["messages"]] == ["user"]
    assert traces(router) == TRACE
