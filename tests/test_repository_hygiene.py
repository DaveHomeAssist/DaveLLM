"""Runtime data and personal sample files stay out of version control (DLQ-27).

A checkout can be its own data folder (`DAVE_DATA_DIR` defaults to the current directory), so
every file the router writes there has to be ignored, or a routine commit can publish it.
"""
from __future__ import annotations

import json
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
