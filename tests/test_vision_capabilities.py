"""Backlog: "Fix vision capability detection for Ollama models".

/api/tags carries no capabilities, so the router guessed vision support from
model names and called qwen3.5:4b and gemma3:27b text-only. Ollama's
POST /api/show reports "capabilities"; the inventory now uses it first.
"""

import json
from pathlib import Path

import httpx
import respx

from conftest import TEST_NODE_URL
from test_api_contracts import AUTH

TAGS = ["qwen3.5:4b", "gemma3:27b", "vision-helper:latest", "flaky:latest", "old-node:latest"]
SHOW = {
    "qwen3.5:4b": httpx.Response(200, json={"capabilities": ["completion", "vision", "tools", "thinking"]}),
    "gemma3:27b": httpx.Response(200, json={"capabilities": ["completion", "vision"]}),
    # The alias says vision; Ollama says text only.
    "vision-helper:latest": httpx.Response(200, json={"capabilities": ["completion"]}),
    "flaky:latest": httpx.Response(500, text="runner busy"),
    "old-node:latest": httpx.Response(200, json={"modelfile": "FROM x"}),  # predates capabilities
}


def mock_node(mock, show=SHOW):
    mock.get(f"{TEST_NODE_URL}/api/tags").mock(return_value=httpx.Response(
        200, json={"models": [{"name": name, "model": name} for name in TAGS]}))

    def answer(request):
        return show[json.loads(request.content)["model"]]

    return mock.post(f"{TEST_NODE_URL}/api/show").mock(side_effect=answer)


def inventory(client):
    response = client.get("/nodes/node-test/models", headers=AUTH)
    assert response.status_code == 200
    return {model["id"]: (model["vision"], model["capabilities_source"]) for model in response.json()["models"]}


def test_ollama_capabilities_decide_vision_support_over_model_names(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_node(mock)
        models = inventory(client)
    assert models == {
        "qwen3.5:4b": (True, "ollama"),
        "gemma3:27b": (True, "ollama"),
        "vision-helper:latest": (False, "ollama"),
        # Lookup failures keep the name guess and say so, and never break the inventory.
        "flaky:latest": (False, "name"),
        "old-node:latest": (False, "name"),
    }


def test_a_timed_out_lookup_keeps_the_inventory_and_the_name_guess(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock.get(f"{TEST_NODE_URL}/api/tags").mock(return_value=httpx.Response(
            200, json={"models": [{"name": "llava-vision:7b"}, {"name": "plain:1b"}]}))
        mock.post(f"{TEST_NODE_URL}/api/show").mock(side_effect=httpx.ReadTimeout("slow"))
        models = inventory(client)
    assert models == {"llava-vision:7b": (True, "name"), "plain:1b": (False, "name")}


def test_lookups_are_cached_and_bounded(router_factory, monkeypatch):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        show = mock_node(mock)
        inventory(client)
        first = show.call_count
        inventory(client)
        # Only failed lookups are retried on the next refresh.
        assert show.call_count - first == 2
    assert first == len(TAGS)

    router.SHOW_CAPABILITIES_CACHE.clear()
    monkeypatch.setattr(router, "SHOW_LOOKUP_LIMIT", 2)
    with respx.mock(assert_all_called=True) as mock:
        show = mock_node(mock)
        models = inventory(client)
    assert show.call_count == 2
    assert [source for _, source in models.values()][2:] == ["name", "name", "name"]


# DLQ-31: the inventory carries what Ollama says each model can do, not only vision.
DETAIL_TAGS = ["gpt-oss:20b", "qwen3.5:4b", "llama3:latest", "flaky:latest", "old-node:latest", "odd:latest",
               "thinker:8b"]
DETAIL_SHOW = {
    "gpt-oss:20b": httpx.Response(200, json={
        "capabilities": ["completion", "tools", "thinking"],
        "thinking": {"values": ["low", "medium", "high"], "default": "medium"},
        "details": {"family": "gptoss", "parameter_size": "20.9B", "quantization_level": "Q4_K_M"},
        "model_info": {"general.architecture": "gptoss", "gptoss.context_length": 131072},
    }),
    "qwen3.5:4b": httpx.Response(200, json={
        "capabilities": ["Completion", "Vision", "Tools", "Thinking"],
        "thinking": {"values": [False, True], "default": True},
        "details": {"parameter_size": "4.0B", "quantization_level": "Q4_K_M"},
        "model_info": {"general.architecture": "qwen35", "qwen35.context_length": 262144},
    }),
    "llama3:latest": httpx.Response(200, json={
        "capabilities": ["completion"],
        "details": {"parameter_size": "8.0B", "quantization_level": "Q4_0"},
        "model_info": {"general.architecture": "llama", "llama.context_length": 8192},
    }),
    "flaky:latest": httpx.Response(500, text="runner busy"),
    "old-node:latest": httpx.Response(200, json={"modelfile": "FROM x"}),  # predates capabilities
    # DLQ-33: the thinking capability with no listed values, as Ollama sent it before it listed them.
    "thinker:8b": httpx.Response(200, json={
        "capabilities": ["completion", "thinking"],
        "details": {"parameter_size": "8.2B", "quantization_level": "Q4_K_M"},
        "model_info": {"general.architecture": "qwen3", "qwen3.context_length": 40960},
    }),
    # A node is not trusted to send well formed details: wrong types are dropped one by one.
    "odd:latest": httpx.Response(200, json={
        "capabilities": ["completion", "tools"],
        "thinking": {"values": "high", "default": 3},
        "details": {"parameter_size": 7, "quantization_level": ["Q4"]},
        "model_info": {"general.architecture": "odd", "odd.context_length": "big"},
    }),
}
UNKNOWN = {"capabilities": None, "thinking": None, "context_length": None, "quantization": None}


def mock_detail_node(mock, tags=DETAIL_TAGS, show=DETAIL_SHOW):
    mock.get(f"{TEST_NODE_URL}/api/tags").mock(return_value=httpx.Response(
        200, json={"models": [{"name": name, "model": name} for name in tags]}))

    def answer(request):
        return show[json.loads(request.content)["model"]]

    return mock.post(f"{TEST_NODE_URL}/api/show").mock(side_effect=answer)


def details(client):
    response = client.get("/nodes/node-test/models", headers=AUTH)
    assert response.status_code == 200
    return {model["id"]: {key: model[key] for key in UNKNOWN} for model in response.json()["models"]}


def test_the_inventory_lists_what_ollama_says_each_model_can_do(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_detail_node(mock)
        models = details(client)
    assert models["gpt-oss:20b"] == {
        "capabilities": ["completion", "tools", "thinking"],
        "thinking": {"values": ["low", "medium", "high"], "default": "medium"},
        "context_length": 131072, "quantization": "Q4_K_M",
    }
    assert models["qwen3.5:4b"] == {
        "capabilities": ["completion", "vision", "tools", "thinking"],
        "thinking": {"values": [False, True], "default": True},
        "context_length": 262144, "quantization": "Q4_K_M",
    }
    # Known and plain: the list is there and holds neither tools nor thinking.
    assert models["llama3:latest"] == {
        "capabilities": ["completion"], "thinking": None,
        "context_length": 8192, "quantization": "Q4_0",
    }


# The app tests read this file instead of a copy typed there, so the router and the app are held to one
# answer: tests/test_model_capabilities_ui.mjs builds the marks from it, tests/test_thinking_control.mjs
# builds the Thinking control's options from it, and tests/browser_console.cjs shows one of its entries.
# Change it only together with them.
INVENTORY_FIXTURE = Path(__file__).parent / "fixtures" / "davellm" / "model_inventory.json"


def test_the_inventory_answer_the_app_tests_read_is_what_the_route_returns(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_detail_node(mock)
        response = client.get("/nodes/node-test/models", headers=AUTH)
    assert response.status_code == 200
    assert response.json() == json.loads(INVENTORY_FIXTURE.read_text(encoding="utf-8"))


def test_a_lookup_that_failed_reads_unknown_and_never_cannot(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_detail_node(mock)
        response = client.get("/nodes/node-test/models", headers=AUTH)
    models = {model["id"]: model for model in response.json()["models"]}
    for model_id in ("flaky:latest", "old-node:latest"):
        assert {key: models[model_id][key] for key in UNKNOWN} == UNKNOWN
        # The fields the app already reads keep their meaning.
        assert models[model_id]["vision"] is False
        assert models[model_id]["capabilities_source"] == "name"
    assert models["gpt-oss:20b"]["vision"] is False
    assert models["gpt-oss:20b"]["capabilities_source"] == "ollama"
    assert models["qwen3.5:4b"]["vision"] is True


def test_details_a_node_sends_in_the_wrong_shape_are_dropped(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_detail_node(mock)
        models = details(client)
    assert models["odd:latest"] == {**UNKNOWN, "capabilities": ["completion", "tools"]}


def test_thinking_values_must_be_all_switches_or_all_named_levels(router_factory):
    router, _, _ = router_factory()
    assert router.show_details({"thinking": {"values": [False], "default": False}})["thinking"] == {
        "values": [False], "default": False}
    assert router.show_details({"thinking": {"values": ["low", "high"], "default": "low"}})["thinking"] == {
        "values": ["low", "high"], "default": "low"}
    for bad in (
        {"values": [], "default": True},
        {"values": [True, "high"], "default": True},
        {"values": ["low", 2], "default": "low"},
        {"values": ["low"] * 9, "default": "low"},
        {"values": ["x" * 33], "default": "x" * 33},
        {"values": [" low"], "default": " low"},
        {"values": "high", "default": "high"},
        ["low", "high"],
    ):
        assert router.show_details({"thinking": bad})["thinking"] is None, bad
    # The values are what the control offers. A default of another kind is dropped on its own.
    for default in (None, 1, True, "x" * 33):
        assert router.show_details({"thinking": {"values": ["low", "high"], "default": default}})["thinking"] == {
            "values": ["low", "high"], "default": None}, default
    assert router.show_details({"thinking": {"values": [False, True], "default": "on"}})["thinking"] == {
        "values": [False, True], "default": None}
    assert router.show_details({"thinking": {"values": [False, True]}})["thinking"] == {
        "values": [False, True], "default": None}


def test_context_size_comes_from_the_model_architecture_and_must_be_a_plain_count(router_factory):
    router, _, _ = router_factory()
    info = lambda **extra: {"model_info": {"general.architecture": "gemma4", **extra}}  # noqa: E731
    assert router.show_details(info(**{"gemma4.context_length": 131072}))["context_length"] == 131072
    for bad in (True, 0, -1, 1.5, "131072", 10**9 + 1):
        assert router.show_details(info(**{"gemma4.context_length": bad}))["context_length"] is None, bad
    # Another architecture's key is not this model's context size.
    assert router.show_details(info(**{"llama.context_length": 4096}))["context_length"] is None
    assert router.show_details({"model_info": {"gemma4.context_length": 4096}})["context_length"] is None
    assert router.show_details("nonsense") == {"thinking": None, "context_length": None, "quantization": None}


def test_details_are_cached_with_the_capabilities(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        show = mock_detail_node(mock)
        first = details(client)
        calls = show.call_count
        second = details(client)
        # Only the two lookups that failed are tried again.
        assert show.call_count - calls == 2
    assert calls == len(DETAIL_TAGS)
    assert second == first
    assert second["gpt-oss:20b"]["thinking"] == {"values": ["low", "medium", "high"], "default": "medium"}


def test_models_past_the_lookup_limit_read_unknown(router_factory, monkeypatch):
    router, client, _ = router_factory()
    monkeypatch.setattr(router, "SHOW_LOOKUP_LIMIT", 1)
    with respx.mock(assert_all_called=True) as mock:
        show = mock_detail_node(mock)
        models = details(client)
    assert show.call_count == 1
    assert models["gpt-oss:20b"]["capabilities"] == ["completion", "tools", "thinking"]
    assert all(models[model_id] == UNKNOWN for model_id in DETAIL_TAGS[1:])


def test_the_image_thinking_default_still_reads_the_cached_capabilities(router_factory):
    router, client, _ = router_factory()
    with respx.mock(assert_all_called=True) as mock:
        mock_detail_node(mock)
        details(client)
    node = router.NODE_CONFIGS[0]
    assert router.chat_thinking(node, "qwen3.5:4b", images=True, requested=None) is False
    assert router.chat_thinking(node, "llama3:latest", images=True, requested=None) is None
    assert router.chat_thinking(node, "flaky:latest", images=True, requested=None) is None
