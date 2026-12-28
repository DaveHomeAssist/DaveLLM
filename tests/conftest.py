import importlib
import json
import os
import shutil
import sys
from contextlib import ExitStack

import httpx
import pytest
from fastapi.testclient import TestClient

from hostile_fs import build_hostile_tree
from hostile_git import build_hostile_git
from machine_guard import hold_to_this_machine


TEST_API_KEY = "test-only-api-key"
TEST_NODE_URL = "http://ollama.test:11434"
TEST_NODE = {"id": "node-test", "name": "Test Ollama", "url": TEST_NODE_URL}
# L21: how long a test router waits for approved work before it answers a decision. The product
# answers after one second at the latest with the run as it is, which the page then follows. Many
# tests read the next pause or the end of a run from that answer, so at one second they would pass
# or fail with the speed of the machine. Tests of the limit itself set a shorter time of their own.
TEST_DECISION_ANSWER_SECONDS = 30.0


def ollama_chat_json(content, **extra):
    """A native, non-stream `POST /api/chat` reply carrying `content`."""
    return httpx.Response(
        200,
        json={
            "model": "m",
            "created_at": "t",
            "message": {"role": "assistant", "content": content},
            "done": True,
            "done_reason": "stop",
            "total_duration": 1,
            "eval_count": 1,
            **extra,
        },
    )


def ollama_chat_ndjson(*lines):
    """A native streamed `POST /api/chat` reply; each dict becomes one NDJSON line."""
    return httpx.Response(
        200,
        content="\n".join(json.dumps(line) for line in lines) + "\n",
        headers={"content-type": "application/x-ndjson"},
    )


@pytest.fixture(autouse=True)
def this_machine_only(monkeypatch):
    """DLQ-81: fail a test that reaches for another machine; see tests/machine_guard.py."""
    refused = hold_to_this_machine(monkeypatch)
    yield refused
    assert not refused, f"the test reached for another machine: {sorted(set(refused))}"


@pytest.fixture(autouse=True)
def no_operator_notion(monkeypatch):
    """A shell's Notion secret or page list must never reach a test; tests set their own."""
    for name in ("DAVE_ENABLE_NOTION_TOOLS", "DAVE_NOTION_TOKEN", "DAVE_NOTION_PAGES"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def hostile_tree(tmp_path):
    """Planted secrets, escaping symlinks, and awkward files; see tests/hostile_fs.py."""
    return build_hostile_tree(tmp_path / "hostile")


@pytest.fixture
def hostile_git(tmp_path):
    """Hostile Git repositories and planted programs; see tests/hostile_git.py.

    Every test that uses it also proves that no planted program ever ran.
    """
    tree = build_hostile_git(tmp_path / "hostile-git")
    yield tree
    assert tree.fired() == [], f"a read-only Git tool ran planted programs: {tree.fired()}"


@pytest.fixture
def background_git(monkeypatch, tmp_path):
    """Report the maintenance or gc processes Git starts while the test runs.

    A shim first on PATH turns on trace2 for every Git process, and Git's own children inherit it.
    Auto-maintenance can outlive the command that started it, so a setup that starts one has not
    finished when it returns.
    """
    real, shim, trace = shutil.which("git"), tmp_path / "git-shim", tmp_path / "git-trace2.jsonl"
    shim.mkdir()
    (shim / "git").write_text(f"#!/bin/sh\nGIT_TRACE2_EVENT='{trace}' exec '{real}' \"$@\"\n")
    (shim / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim}{os.pathsep}{os.environ['PATH']}")

    def started():
        events = [json.loads(line) for line in trace.read_text().splitlines()] if trace.exists() else []
        assert any(event["event"] == "start" and event["argv"][1:2] == ["commit"] for event in events), \
            "the trace shim saw no git commit"
        return [event["argv"] for event in events
                if event["event"] == "child_start" and event["argv"][1:2] in (["maintenance"], ["gc"])]

    return started


@pytest.fixture
def router_factory(monkeypatch, tmp_path):
    import davellm_storage

    # Production holds these until process exit. A pytest worker imports many
    # routers in one process, including imports that fail after taking a lock.
    owned = {}
    clients = []

    def load(*, api_key=TEST_API_KEY, tools=False, tool_roots=None, shell=False, nodes=None):
        data_dir = tmp_path / f"data-{len(clients)}"
        monkeypatch.setenv("DAVE_DATA_DIR", str(data_dir))
        monkeypatch.setenv("DAVE_NODES", json.dumps(nodes or [TEST_NODE]))
        if api_key is None:
            monkeypatch.delenv("DAVE_API_KEY", raising=False)
        else:
            monkeypatch.setenv("DAVE_API_KEY", api_key)
        monkeypatch.setenv("DAVE_ENABLE_TOOLS", "true" if tools else "false")
        monkeypatch.setenv("DAVE_ENABLE_SHELL_TOOL", "true" if shell else "false")
        monkeypatch.setenv("DAVE_TOOL_ROOTS", json.dumps(tool_roots or []))

        sys.modules.pop("app", None)
        folder = data_dir.resolve()
        already_held = folder in davellm_storage._HELD
        try:
            router = importlib.import_module("app")
        finally:
            if not already_held and folder in davellm_storage._HELD:
                owned[folder] = davellm_storage._HELD[folder]
        router.DECISION_ANSWER_SECONDS = TEST_DECISION_ANSWER_SECONDS
        client = TestClient(router.app)
        clients.append(client)
        return router, client, data_dir

    def release_locks():
        for folder, handle in owned.items():
            if davellm_storage._HELD.get(folder) == handle:
                os.close(davellm_storage._HELD.pop(folder))

    with ExitStack() as cleanup:
        cleanup.callback(release_locks)
        cleanup.callback(sys.modules.pop, "app", None)
        try:
            yield load
        finally:
            for client in reversed(clients):
                cleanup.callback(client.close)
