"""Runtime data and personal sample files stay out of version control (DLQ-27).

A checkout can be its own data folder (`DAVE_DATA_DIR` defaults to the current directory), so
every file the router writes there has to be ignored, or a routine commit can publish it.

No tracked file outside the tests holds a node's tailnet address either (DLQ-60), in either address
family, or a machine's name under the tailnet's domain (DLQ-87).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import TEST_API_KEY

AUTH = {"X-API-Key": TEST_API_KEY}
ROOT = Path(__file__).resolve().parents[1]
PROJECTS_EXAMPLE = ROOT / "docs" / "examples" / "dave_projects.example.json"

# The runtime persistence paths CLAUDE.md lists under `DAVE_DATA_DIR`, plus the image store.
RUNTIME_DATA = (
    "dave_conversations.json",
    "dave_projects.json",
    "dave_settings.json",
    "dave_router.lock",
    "dave_project_context.db",
    "dave_vectors.db",
    "feedback.db",
    "performance.db",
    "cost_log.jsonl",
    "run_journal.jsonl",
    "run_journal.jsonl.1",
    "project_uploads/example.txt",
    "images/example.png",
)

# Personal sample files that were tracked until DLQ-27. They hold no runtime role.
PERSONAL_SAMPLES = ("about_me.md", "dave.json", "dave_projects.json")

# DLQ-60: a tailnet gives its machines addresses from 100.64.0.0/10. One of them in a tracked file is
# published with the repository, so documents, scripts and source name a placeholder instead. The tests
# are left out, because some of them need a made up address from that range.
TAILNET_RANGE = b"100.64.0.0/10"
TAILNET_ADDRESS = re.compile(
    rb"(?<![0-9.])100\.(?:6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])(?:\.[0-9]{1,3}){2}(?!\.?[0-9])"
)
# DLQ-87: the same network's IPv6 range, and a machine's name under its domain. A placeholder such as
# <machine>.<tailnet>.ts.net holds no name, and so is allowed, as are the range's and the domain's own names.
TAILNET_IPV6_RANGE = b"fd7a:115c:a1e0::/48"
TAILNET_PATTERNS = (
    TAILNET_ADDRESS,
    re.compile(rb"(?<![0-9a-f:])fd7a:115c:a1e0:[0-9a-f:]+", re.IGNORECASE),
    re.compile(rb"[A-Za-z0-9-]\.ts\.net(?![A-Za-z0-9-]|\.[A-Za-z0-9])", re.IGNORECASE),
)


def tailnet_address_lines(data: bytes) -> list[int]:
    """The lines of `data` that hold a tailnet address or a machine's name in the tailnet."""
    named = data.replace(TAILNET_RANGE, b"").replace(TAILNET_IPV6_RANGE, b"")
    return sorted({named.count(b"\n", 0, found.start()) + 1
                   for pattern in TAILNET_PATTERNS for found in pattern.finditer(named)})


def git(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(ROOT), *arguments], capture_output=True, text=True, check=False, timeout=30,
    )


@pytest.fixture(scope="module")
def checkout() -> None:
    """These checks read Git's own answer, so they need a Git checkout of this repository."""
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    inside = git("rev-parse", "--is-inside-work-tree")
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        pytest.skip("not a Git checkout")
    if Path(git("rev-parse", "--show-toplevel").stdout.strip()).resolve() != ROOT:
        pytest.skip("the tests are not at the top of their own Git checkout")


@pytest.mark.parametrize("name", RUNTIME_DATA)
def test_git_ignores_runtime_data(checkout, name):
    ignored = git("check-ignore", "--quiet", "--no-index", name)

    assert ignored.returncode == 0, f"{name} is runtime data and .gitignore does not cover it"


@pytest.mark.parametrize("name", PERSONAL_SAMPLES)
def test_git_ignores_the_personal_sample_names(checkout, name):
    ignored = git("check-ignore", "--quiet", "--no-index", name)

    assert ignored.returncode == 0, f"{name} could be committed again"


def test_no_runtime_data_or_personal_sample_is_tracked(checkout):
    names = sorted(set(RUNTIME_DATA) | set(PERSONAL_SAMPLES))

    tracked = git("ls-files", "--", *names)

    assert tracked.returncode == 0
    assert tracked.stdout.split() == []


@pytest.mark.parametrize("text, lines", [
    (b"--target Walter http://100.64.0.2:11434/api/tags healthy", [1]),
    (b"the node at 100.127.255.254.", [1]),
    (b"first\nsecond 100.100.0.3\n", [2]),
    (b"100.64.0.0/10 is the range and 100.64.0.9 is in it", [1]),
    (b"one\ntwo http://100.64.0.2:11434\nthree\nfour 100.99.1.1 and 100.99.1.2\n", [2, 4]),
], ids=["in an address of a node", "at the end of a sentence", "on a second line", "beside the range's name", "on two lines"])
def test_an_address_from_the_tailnet_range_is_found_by_its_line(text, lines):
    assert tailnet_address_lines(text) == lines


@pytest.mark.parametrize("text", [
    b"100.63.255.255 and 100.128.0.1 are outside the range",
    b"the range is named 100.64.0.0/10",
    b"http://127.0.0.1:8000 and http://192.168.0.10:8188",
    b"version 2.100.64.0.2 and build 100.64.0.2.7",
    b"100.64.0",
], ids=["the neighbours of the range", "the range's name", "loopback and a home network", "longer numbers", "three parts"])
def test_other_numbers_are_not_taken_for_a_tailnet_address(text):
    assert tailnet_address_lines(text) == []


# DLQ-87: the same machines have an IPv6 address and a name each. The addresses are made up.
@pytest.mark.parametrize("text, lines", [
    (b"--target Walter http://[fd7a:115c:a1e0::1]:11434", [1]),
    (b"one\nFD7A:115C:A1E0:ab12:4843:cd96:6258:1234\n", [2]),
    (b"fd7a:115c:a1e0::/48 is the range and fd7a:115c:a1e0::9 is in it", [1]),
    (b"ssh walter.tail1a2b.ts.net", [1]),
    (b"one\ntwo\nhttp://Dominic.example-fish.ts.net:11434/api/tags\n", [3]),
    (b"The node is called duncan.ts.net.", [1]),
], ids=["ipv6 in a url", "ipv6 in capitals", "the range and an address", "name", "name in a url", "end of a sentence"])
def test_an_ipv6_address_or_a_machine_name_is_found_by_its_line(text, lines):
    assert tailnet_address_lines(text) == lines


@pytest.mark.parametrize("text", [
    b"the ranges are fd7a:115c:a1e0::/48 and 100.64.0.0/10",
    b"names under ts.net, .ts.net or *.ts.net",
    b"http://<machine>.<tailnet>.ts.net:11434",
    b"fd00::1 and fe80::1",
    b"accounts.net and results.ts.network and a.ts.net.example.org",
], ids=["the range's name", "the domain's name", "a placeholder", "other ipv6", "other names"])
def test_the_names_of_the_range_and_the_domain_are_allowed(text):
    assert tailnet_address_lines(text) == []


def test_no_tracked_file_outside_the_tests_holds_a_tailnet_address(checkout):
    tracked = git("ls-files", "-z")
    assert tracked.returncode == 0

    found = []
    for name in filter(None, tracked.stdout.split("\0")):
        path = ROOT / name
        if name.startswith("tests/") or path.is_symlink() or not path.is_file():
            continue
        found += [f"{name}:{line}" for line in tailnet_address_lines(path.read_bytes())]

    # Only the place is named, so that neither this message nor a CI log repeats the address.
    assert found == [], "write a placeholder such as <ollama-host> in place of the address or the name"


def test_the_projects_example_is_neutral_and_complete():
    projects = json.loads(PROJECTS_EXAMPLE.read_text(encoding="utf-8"))

    assert isinstance(projects, dict) and projects
    for project_id, project in projects.items():
        assert project_id.startswith("proj_example_")
        assert project["user_id"] == "default"
        assert project["output_directory"] == ""
        assert project["preferred_model"] is None and project["preferred_node"] is None


def test_the_router_reads_the_projects_example(router_factory, tmp_path):
    data_dir = tmp_path / "data-0"
    data_dir.mkdir()
    shutil.copyfile(PROJECTS_EXAMPLE, data_dir / "dave_projects.json")
    expected = json.loads(PROJECTS_EXAMPLE.read_text(encoding="utf-8"))

    _, client, used = router_factory()

    assert used == data_dir
    response = client.get("/projects", headers=AUTH)
    assert response.status_code == 200
    listed = {project["project_id"]: project for project in response.json()["projects"]}
    assert set(listed) == set(expected)
    for project_id, project in expected.items():
        assert listed[project_id]["name"] == project["name"]
        assert listed[project_id]["system_prompt"] == project["system_prompt"]
        assert listed[project_id]["context_budget_tokens"] == project["context_budget_tokens"]
