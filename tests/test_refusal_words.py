"""DLQ-74: the answers a page words for its reader when the router refuses a request as not valid.

`tests/fixtures/davellm/refused_422.json` holds one answer of a real route for each refusal below.
The page tests feed them to `httpErrorMessage`, so change the file only together with its readers.
"""
import json
from pathlib import Path

from test_api_contracts import AUTH
from test_comfy_image_generation import fake_comfy, image_router  # noqa: F401  (pytest fixtures)
from test_thinking_control import CAPABLE, LEVELS, ask, thinking_router  # noqa: F401
from test_tool_capable_models import PLAIN_MODEL, new_run, tool_router  # noqa: F401

FIXTURE = Path(__file__).parent / "fixtures" / "davellm" / "refused_422.json"


def held(name):
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["answers"][name]


def answer(response):
    return {"status": response.status_code, "body": response.json()}


def test_the_stored_thinking_refusals_are_what_the_chat_routes_send(thinking_router):  # noqa: F811
    router, client, mock = thinking_router
    response, _, _ = ask(router, client, mock, "/chat/stream", LEVELS, think="max")
    assert answer(response) == held("thinking_not_listed")
    router.SHOW_CAPABILITIES_CACHE.clear()  # a router that holds no list for the model
    response, _, _ = ask(router, client, mock, "/chat/stream", LEVELS, think="low")
    assert answer(response) == held("thinking_levels_unknown")


def test_the_stored_tool_refusal_is_what_the_run_route_sends(tool_router):  # noqa: F811
    _, client, _ = tool_router
    assert answer(new_run(client, model=PLAIN_MODEL)) == held("model_without_tools")


def test_the_stored_image_refusal_is_what_the_image_route_sends(image_router):  # noqa: F811
    _, client, _, _ = image_router
    response = client.post("/image/jobs", headers=AUTH, json={
        "prompt": "A lighting plot", "mode": "inpaint", "source_image": "data:image/png;base64,iVBORw0KGgo=",
    })
    assert answer(response) == held("image_without_mask")


def test_the_stored_field_list_is_what_the_chat_route_sends(router_factory):
    _, client, _ = router_factory()
    response = client.post("/chat/stream", headers=AUTH, json={"prompt": "Hello"})
    assert answer(response) == held("field_list")
