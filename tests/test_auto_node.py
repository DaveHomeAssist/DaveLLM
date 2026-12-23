"""DLQ-17: Auto node is opt-in, picks among nodes that list the model, and the legacy routes are gone.

DLQ-38: the order Auto ranks those nodes in. Each rank step has a test below in which every later
step favors the node that must lose, so a step that moved down the order would fail its test.
"""

import asyncio
import json

import httpx
import respx

from conftest import TEST_NODE, TEST_NODE_URL
from test_api_contracts import AUTH, MODEL_ID, chat_body
from test_stream_persistence import line

OTHER_URL = "http://other.test:11434"
OTHER = {"id": "node-other", "name": "Other Ollama", "url": OTHER_URL}


def ndjson(*lines):
    return httpx.Response(200, headers={"content-type": "application/x-ndjson"}, content=b"".join(lines))


def two_nodes(router_factory, *, other_lists_model=True):
    router, client, _ = router_factory(nodes=[TEST_NODE, OTHER])
    router.MODEL_INVENTORY["node-test"] = {MODEL_ID}
    router.MODEL_INVENTORY["node-other"] = {MODEL_ID} if other_lists_model else {"something-else"}
    return router, client


def ps(*models):
    return httpx.Response(200, json={"models": [{"name": name, "model": name} for name in models]})


def pick(router, prompt_tokens=0):
    selected = router.get_node_by_id("node-test")
    return asyncio.run(router.pick_auto_node(selected, MODEL_ID, prompt_tokens)).id


def test_auto_prefers_the_node_with_the_model_in_memory(router_factory):
    router, _ = two_nodes(router_factory)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{TEST_NODE_URL}/api/ps").mock(return_value=ps())
        mock.get(f"{OTHER_URL}/api/ps").mock(return_value=ps(MODEL_ID))
        assert pick(router) == "node-other"


def test_then_fewer_replies_in_flight_then_the_profile_limit_then_the_selection(router_factory):
    router, _ = two_nodes(router_factory)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{TEST_NODE_URL}/api/ps").mock(return_value=ps(MODEL_ID))
        mock.get(f"{OTHER_URL}/api/ps").mock(return_value=ps(MODEL_ID))
        assert pick(router) == "node-test"  # a tie keeps the selected node
        router.NODE_ACTIVITY.start(TEST_NODE_URL)
        assert pick(router) == "node-other"
        router.NODE_ACTIVITY.finish(TEST_NODE_URL)
        router.NODE_PROFILES["node-test"] = router.NodeProfile(prompt_token_limit=100)
        assert pick(router, prompt_tokens=5000) == "node-other"
        assert pick(router, prompt_tokens=50) == "node-test"


def test_nodes_that_do_not_list_the_model_or_cannot_answer_never_win(router_factory):
    router, _ = two_nodes(router_factory, other_lists_model=False)
    assert pick(router) == "node-test"
    router.MODEL_INVENTORY["node-other"] = {MODEL_ID}
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{TEST_NODE_URL}/api/ps").mock(return_value=ps(MODEL_ID))
        mock.get(f"{OTHER_URL}/api/ps").mock(side_effect=httpx.ConnectError("down"))
        assert pick(router) == "node-test"


def test_manual_is_the_default_and_auto_reports_the_node_it_used(router_factory):
    router, client = two_nodes(router_factory)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{TEST_NODE_URL}/api/ps").mock(return_value=ps())
        mock.get(f"{OTHER_URL}/api/ps").mock(return_value=ps(MODEL_ID))
        selected = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ndjson(line("Hi"), line("", done=True)))
        other = mock.post(f"{OTHER_URL}/api/chat").mock(return_value=ndjson(line("Yo"), line("", done=True)))

        manual = client.post("/chat/stream", headers=AUTH, json=chat_body("manual"))
        assert manual.status_code == 200 and selected.call_count == 1 and other.call_count == 0
        assert '"node_id"' not in manual.text

        auto = client.post("/chat/stream", headers=AUTH, json=chat_body("auto", node_policy="auto"))
        assert auto.status_code == 200 and other.call_count == 1
        waiting = json.loads(auto.text.split("\n\n")[0][len("data: "):])
        assert waiting["status"] == "waiting" and waiting["node_id"] == "node-other"
        assert router.CONVERSATIONS["auto"]["messages"][-1]["origin"] == {"model": MODEL_ID, "node_id": "node-other"}

    assert client.post("/chat/stream", headers=AUTH, json=chat_body("bad", node_policy="random")).status_code == 422


def test_legacy_route_decision_endpoints_are_gone(router_factory):
    _, client, _ = router_factory()
    for path in ("/route/decision", "/route/decision/cascade"):
        assert client.post(path, headers=AUTH, json={"prompt": "hi"}).status_code in (404, 405)


# DLQ-38: the rank order, one test for each step -------------------------------------------

THIRD_URL = "http://third.test:11434"
THIRD = {"id": "node-third", "name": "Third Ollama", "url": THIRD_URL}
DOWN = object()


def profiled(node, **profile):
    return {**node, "profile": profile}


def cluster(router_factory, *nodes):
    """A router whose nodes all list the model; profiles come in through ``DAVE_NODES`` as they do live."""
    router, client, _ = router_factory(nodes=list(nodes))
    for node in nodes:
        router.MODEL_INVENTORY[node["id"]] = {MODEL_ID}
    return router, client


def memory_checks(mock, residency):
    """Each node's ``/api/ps``: True holds the model, False answers without it, DOWN does not answer."""
    for url, state in residency.items():
        route = mock.get(f"{url}/api/ps")
        if state is DOWN:
            route.mock(side_effect=httpx.ConnectError("down"))
        else:
            route.mock(return_value=ps(MODEL_ID) if state else ps())


def auto_pick(router, residency, prompt_tokens=0):
    with respx.mock(assert_all_called=False) as mock:
        memory_checks(mock, residency)
        return pick(router, prompt_tokens)


def test_a_node_that_did_not_answer_the_memory_check_loses_to_one_that_did(router_factory):
    # Every later step favors the silent node: it is the selection, a GPU node, idle and within its limit.
    router, _ = cluster(
        router_factory, profiled(TEST_NODE, compute="gpu"),
        profiled(OTHER, compute="cpu", prompt_token_limit=100),
    )
    router.NODE_ACTIVITY.start(OTHER_URL)
    assert auto_pick(router, {TEST_NODE_URL: DOWN, OTHER_URL: False}, prompt_tokens=5000) == "node-other"


def test_a_gpu_profile_wins_over_a_cpu_profile_before_memory_load_and_prompt_size(router_factory):
    # The CPU node is the selection, holds the model, is idle and within its limit. The GPU node has none of that.
    router, _ = cluster(
        router_factory, profiled(TEST_NODE, compute="cpu"),
        profiled(OTHER, compute="gpu", prompt_token_limit=100),
    )
    router.NODE_ACTIVITY.start(OTHER_URL)
    assert auto_pick(router, {TEST_NODE_URL: True, OTHER_URL: False}, prompt_tokens=5000) == "node-other"


def test_a_gpu_node_that_did_not_answer_sets_no_cpu_node_back(router_factory):
    # The only GPU node is silent, so memory decides between the CPU node and the node with no profile.
    router, _ = cluster(router_factory, profiled(TEST_NODE, compute="cpu"), OTHER, profiled(THIRD, compute="gpu"))
    assert auto_pick(router, {TEST_NODE_URL: True, OTHER_URL: False, THIRD_URL: DOWN}) == "node-test"
    assert auto_pick(router, {TEST_NODE_URL: False, OTHER_URL: True, THIRD_URL: DOWN}) == "node-other"


def test_a_node_with_no_compute_in_its_profile_is_not_moved_by_the_gpu_step(router_factory):
    router, _ = cluster(router_factory, profiled(TEST_NODE, compute="cpu"), OTHER)
    assert auto_pick(router, {TEST_NODE_URL: True, OTHER_URL: False}) == "node-test"
    assert auto_pick(router, {TEST_NODE_URL: False, OTHER_URL: True}) == "node-other"
    router, _ = cluster(router_factory, profiled(TEST_NODE, prompt_token_limit=9000), profiled(OTHER, compute="gpu"))
    assert auto_pick(router, {TEST_NODE_URL: True, OTHER_URL: False}) == "node-test"
    assert auto_pick(router, {TEST_NODE_URL: False, OTHER_URL: True}) == "node-other"


def test_the_model_in_memory_wins_before_load_and_prompt_size(router_factory):
    # Same compute on both. The node without the model is the selection, idle and within its limit.
    router, _ = cluster(
        router_factory, profiled(TEST_NODE, compute="gpu"),
        profiled(OTHER, compute="gpu", prompt_token_limit=100),
    )
    router.NODE_ACTIVITY.start(OTHER_URL)
    assert auto_pick(router, {TEST_NODE_URL: False, OTHER_URL: True}, prompt_tokens=5000) == "node-other"


def test_fewer_replies_in_flight_wins_before_prompt_size(router_factory):
    # Both hold the model. The busy node is the selection and within its limit.
    router, _ = cluster(
        router_factory, profiled(TEST_NODE, compute="gpu"),
        profiled(OTHER, compute="gpu", prompt_token_limit=100),
    )
    router.NODE_ACTIVITY.start(TEST_NODE_URL)
    assert auto_pick(router, {TEST_NODE_URL: True, OTHER_URL: True}, prompt_tokens=5000) == "node-other"


def test_a_prompt_within_the_node_limit_wins_before_the_selection(router_factory):
    router, _ = cluster(
        router_factory, profiled(TEST_NODE, compute="gpu", prompt_token_limit=100),
        profiled(OTHER, compute="gpu"),
    )
    assert auto_pick(router, {TEST_NODE_URL: True, OTHER_URL: True}, prompt_tokens=5000) == "node-other"
    assert auto_pick(router, {TEST_NODE_URL: True, OTHER_URL: True}, prompt_tokens=50) == "node-test"


def test_a_tie_on_every_step_keeps_the_selection(router_factory):
    router, _ = cluster(router_factory, profiled(TEST_NODE, compute="gpu"), profiled(OTHER, compute="gpu"))
    assert auto_pick(router, {TEST_NODE_URL: True, OTHER_URL: True}) == "node-test"
    assert auto_pick(router, {TEST_NODE_URL: False, OTHER_URL: False}) == "node-test"


def test_when_no_node_answers_the_memory_check_the_selection_stays(router_factory):
    # A GPU profile says nothing about a node being up, so a silent GPU node does not take the reply.
    router, _ = cluster(router_factory, profiled(TEST_NODE, compute="cpu"), profiled(OTHER, compute="gpu"))
    assert auto_pick(router, {TEST_NODE_URL: DOWN, OTHER_URL: DOWN}) == "node-test"
    assert auto_pick(router, {TEST_NODE_URL: True, OTHER_URL: DOWN}) == "node-test"


def test_auto_asks_each_candidate_for_its_loaded_models_and_nothing_else(router_factory):
    router, _ = cluster(router_factory, profiled(TEST_NODE, compute="cpu"), profiled(OTHER, compute="gpu"), THIRD)
    router.MODEL_INVENTORY["node-third"] = {"something-else"}  # not a candidate: it is not asked at all
    with respx.mock(assert_all_called=False) as mock:
        memory_checks(mock, {TEST_NODE_URL: True, OTHER_URL: False})
        anything_else = mock.route().mock(return_value=httpx.Response(500))
        pick(router)
        asked = sorted((call.request.method, str(call.request.url)) for call in mock.calls)
    assert not anything_else.called
    assert asked == sorted([("GET", f"{TEST_NODE_URL}/api/ps"), ("GET", f"{OTHER_URL}/api/ps")])
    assert router.MODEL_INVENTORY["node-third"] == {"something-else"}


def test_auto_sends_the_reply_to_a_gpu_node_while_the_cpu_node_holds_the_model(router_factory):
    """The live case of 2026-12-22: the CPU node held the model in memory and two GPU nodes listed it."""
    router, client = cluster(
        router_factory, profiled(TEST_NODE, compute="cpu", prompt_token_limit=1300),
        profiled(OTHER, compute="gpu"), profiled(THIRD, compute="gpu"),
    )
    with respx.mock(assert_all_called=False) as mock:
        memory_checks(mock, {TEST_NODE_URL: True, OTHER_URL: False, THIRD_URL: False})
        cpu = mock.post(f"{TEST_NODE_URL}/api/chat").mock(return_value=ndjson(line("Slow"), line("", done=True)))
        gpu = mock.post(f"{OTHER_URL}/api/chat").mock(return_value=ndjson(line("Fast"), line("", done=True)))
        third = mock.post(f"{THIRD_URL}/api/chat").mock(return_value=ndjson(line("Third"), line("", done=True)))

        auto = client.post("/chat/stream", headers=AUTH, json=chat_body("auto-gpu", node_policy="auto"))
        assert auto.status_code == 200
        assert (cpu.call_count, gpu.call_count, third.call_count) == (0, 1, 0)
        assert json.loads(gpu.calls[0].request.content)["model"] == MODEL_ID  # Auto never changes the model
        waiting = json.loads(auto.text.split("\n\n")[0][len("data: "):])
        assert waiting["status"] == "waiting" and waiting["node_id"] == "node-other"
        assert router.CONVERSATIONS["auto-gpu"]["messages"][-1]["origin"] == {"model": MODEL_ID, "node_id": "node-other"}

        manual = client.post("/chat/stream", headers=AUTH, json=chat_body("manual-cpu"))
        assert manual.status_code == 200
        assert (cpu.call_count, gpu.call_count, third.call_count) == (1, 1, 0)  # Manual still uses the selection
