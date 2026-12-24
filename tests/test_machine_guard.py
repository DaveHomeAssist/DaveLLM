"""DLQ-81: the tests and the test browsers stay on the test machine."""

import re
import socket
from pathlib import Path

import httpx
import pytest

TESTS = Path(__file__).resolve().parent


@pytest.mark.parametrize("reach", [
    lambda: socket.getaddrinfo("ollama.test", 11434),
    lambda: socket.create_connection(("192.0.2.1", 80), timeout=1),
    lambda: socket.socket(socket.AF_INET, socket.SOCK_STREAM).connect_ex(("198.51.100.1", 80)),
    lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", ("203.0.113.1", 53)),
    lambda: httpx.get("http://ollama.test:11434/api/tags"),
])
def test_another_machine_is_refused_and_written_down(this_machine_only, reach):
    with pytest.raises((OSError, httpx.ConnectError)):
        reach()
    assert this_machine_only, "nothing was written down"
    this_machine_only.clear()  # reaching out was the point here


def test_this_machine_is_not_refused(this_machine_only):
    with socket.create_server(("127.0.0.1", 0)) as server:
        socket.create_connection(server.getsockname(), timeout=1).close()
    socket.getaddrinfo("localhost", 80)
    assert this_machine_only == []


def test_a_shells_proxy_settings_do_not_reach_a_test(monkeypatch):
    import os
    assert [name for name in os.environ if name.lower().endswith("_proxy")] == []


def test_every_browser_fixture_starts_its_browser_through_the_helper():
    fixtures = [path for path in TESTS.glob("browser_*.cjs") if re.search(r"\bchromium\b", path.read_text(encoding="utf-8"))]
    assert len(fixtures) >= 9, "the browser fixtures were not found"
    for path in fixtures:
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"chromium\s*\.\s*launch", source), f"{path.name} starts a browser of its own"
        assert "launchHeld(chromium" in source and "./held_browser.cjs" in source, path.name
