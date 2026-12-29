"""How a test tells the testing shell which of its tests waits, runs or is over, while it goes on.

The shell names a file in DAVE_TEST_LIVE. A test adds one line of JSON to it for every change:
{"name": "add-note", "state": "waiting"}, where state is waiting, running, passed, failed or skipped.
pytest does so with `-p scripts.live_tests`, Node with scripts/live_tests.mjs, and a script with teller().
Without DAVE_TEST_LIVE nothing is written.
"""

from __future__ import annotations

import contextlib
import json
import os
from typing import Any, Callable

VARIABLE = "DAVE_TEST_LIVE"


def teller() -> Callable[[str, str], None]:
    """tell(name, state). It takes the variable out of the environment, so that nothing this test starts writes as well."""
    path = os.environ.pop(VARIABLE, "")

    def tell(name: str, state: str) -> None:
        if path:
            with contextlib.suppress(OSError), open(path, "a", encoding="utf-8") as file:  # the list never costs a test
                file.write(json.dumps({"name": name, "state": state}) + "\n")

    return tell


# The pytest plugin --------------------------------------------------------------------------------

_tell: Callable[[str, str], None] = lambda name, state: None


def pytest_configure(config: Any) -> None:
    global _tell
    _tell = teller()


def pytest_collection_finish(session: Any) -> None:
    for item in session.items:
        _tell(item.nodeid, "waiting")


def pytest_runtest_logstart(nodeid: str) -> None:
    _tell(nodeid, "running")


def pytest_runtest_logreport(report: Any) -> None:
    if report.when == "call" or report.outcome != "passed":
        _tell(report.nodeid, report.outcome)
