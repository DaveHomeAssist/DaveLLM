"""DLQ-45: what was retired stays gone, and what replaces it is there."""
import importlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import TEST_API_KEY

ROOT = Path(__file__).resolve().parents[1]
AUTH = {"X-API-Key": TEST_API_KEY}


@pytest.mark.parametrize("path", ["/tools/agent/run", "/tools/agent/resume", "/models/download"])
def test_a_retired_route_is_not_served(router_factory, path):
    router, client, _ = router_factory(tools=True)
    assert path not in {getattr(route, "path", None) for route in router.app.routes}
    # The static mount answers for a path that no route has: 404 for a read, 405 for a write.
    assert client.post(path, headers=AUTH, json={}).status_code in {404, 405}
    assert client.get(path, headers=AUTH).status_code == 404


def test_the_routes_that_replace_them_are_served(router_factory):
    router, _, _ = router_factory(tools=True)
    paths = {getattr(route, "path", None) for route in router.app.routes}
    assert {
        "/tools/agent/runs", "/tools/agent/runs/{run_id}", "/tools/agent/runs/{run_id}/decisions",
        "/nodes/{node_id}/models/warm",
    } <= paths


def test_the_migration_notes_name_every_retired_route():
    guide = (ROOT / "INTEGRATION.md").read_text(encoding="utf-8")
    section = guide.split("### Retired routes", 1)[1].split("\n### ", 1)[0]
    for path in ("/tools/agent/run`", "/tools/agent/resume`", "/models/download`"):
        assert path in section


def test_a_router_with_no_nodes_named_lists_none(router_factory, monkeypatch):
    """Two made up nodes used to stand in, and looked like a real inventory that was down."""
    router_factory()  # sets a data folder of its own and the key
    monkeypatch.delenv("DAVE_NODES")
    monkeypatch.delitem(sys.modules, "app")
    router = importlib.import_module("app")
    with TestClient(router.app) as client:
        listed = client.get("/nodes", headers=AUTH)
        assert client.get("/health").status_code == 200
    assert listed.status_code == 200 and listed.json() == []
