"""DLQ-40: the Python packages this repository names are pinned, and the test run is quiet.

An unpinned requirement lets an upstream release turn main red with no commit.
`docs/OPERATIONS.md` (Dependency pins) says how and when to raise a pin.
"""

from __future__ import annotations

import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
REQUIREMENT_FILES = ("requirements.txt", "requirements-dev.txt", "requirements-toolrunner.txt")
# The runner libraries are optional: a router does not need them and their tests skip without them.
OPTIONAL_FILES = ("requirements-toolrunner.txt",)
PINNED = re.compile(r"(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)==(?P<version>[0-9][A-Za-z0-9.!+_-]*)")


def requirement_lines(name: str) -> list[str]:
    lines = []
    for raw in (ROOT / name).read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            lines.append(line)
    return lines


def pins(name: str) -> dict[str, str]:
    found = {}
    for line in requirement_lines(name):
        match = PINNED.fullmatch(line)
        if match:
            found[match["name"]] = match["version"]
    return found


def test_the_pin_check_covers_every_requirements_file():
    assert sorted(path.name for path in ROOT.glob("requirements*.txt")) == sorted(REQUIREMENT_FILES)


@pytest.mark.parametrize("name", REQUIREMENT_FILES)
def test_every_requirement_names_one_exact_version(name):
    lines = requirement_lines(name)
    assert lines, f"{name} names no package"
    assert [line for line in lines if not PINNED.fullmatch(line)] == []


def test_no_package_is_pinned_twice():
    names = [package.lower() for name in REQUIREMENT_FILES for package in pins(name)]
    assert sorted(names) == sorted(set(names))


@pytest.mark.parametrize("name", REQUIREMENT_FILES)
def test_the_tests_run_on_the_pinned_versions(name):
    """A green run says nothing about the pins unless it ran on them."""
    wrong = {}
    for package, version in pins(name).items():
        try:
            installed = metadata.version(package)
        except metadata.PackageNotFoundError:
            if name in OPTIONAL_FILES:
                continue
            installed = "not installed"
        if installed != version:
            wrong[package] = f"pinned {version}, installed {installed}"
    assert wrong == {}, (
        "Install the pinned versions first: python -m pip install -r requirements.txt "
        "-r requirements-dev.txt -r requirements-toolrunner.txt"
    )


def test_the_test_client_does_not_warn_about_its_http_library():
    """Starlette's test client warns when it has to fall back to httpx."""
    code = (
        "import warnings\n"
        "with warnings.catch_warnings(record=True) as caught:\n"
        "    warnings.simplefilter('always')\n"
        "    import fastapi.testclient\n"
        "for item in caught:\n"
        "    if 'testclient' in str(item.message):\n"
        "        print(item.category.__name__, item.message)\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]
    assert result.stdout == ""


def test_async_fixtures_have_a_stated_loop_scope(pytestconfig):
    """pytest-asyncio warns on every run while this setting is left out."""
    assert pytestconfig.getini("asyncio_default_fixture_loop_scope") == "function"
