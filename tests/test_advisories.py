"""DLQ-69: the weekly advisory check fails on a high finding, and on one it cannot rate."""

import json
import re
from pathlib import Path

import pytest
import requests

from scripts import check_advisories
from tests.test_ci_workflow import ACTIONS, ROOT

WORKFLOW = (ROOT / ".github" / "workflows" / "advisories.yml").read_text(encoding="utf-8")
GHSA = "GHSA-aaaa-bbbb-cccc"


def report(tmp_path: Path, *packages: dict) -> str:
    path = tmp_path / "report.json"
    path.write_text(json.dumps({"dependencies": list(packages), "fixes": []}))
    return str(path)


def package(*aliases: str) -> dict:
    # The form of pip-audit 2.10.1, which lists an advisory twice when two sources hold it.
    entry = {"id": "PYSEC-2026-1", "aliases": list(aliases), "fix_versions": ["2.0"], "description": "long text"}
    return {"name": "example", "version": "1.0", "vulns": [entry, entry]}


@pytest.mark.parametrize(("severity", "code"), [
    ("low", 0), ("medium", 0), ("high", 1), ("critical", 1), ("unknown", 1),
])
def test_only_a_high_or_unrated_finding_fails(tmp_path, monkeypatch, capsys, severity, code):
    monkeypatch.setattr(check_advisories, "github_severity", lambda ghsa: severity)
    assert check_advisories.main([report(tmp_path, package(GHSA, "CVE-2026-1"))]) == code
    printed = capsys.readouterr().out.splitlines()
    assert printed[0] == f"[{severity}] example 1.0: PYSEC-2026-1 {GHSA}, fixed in 2.0"
    assert printed[1:] == [f"1 packages, 1 advisories, {code} high, critical or of unknown severity"]


def test_an_advisory_outside_githubs_database_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(check_advisories, "github_severity", lambda ghsa: pytest.fail("nothing to ask for"))
    assert check_advisories.main([report(tmp_path, package("CVE-2026-1"))]) == 1


def test_a_clean_report_passes_and_an_empty_or_partial_one_does_not(tmp_path):
    clean = {"name": "example", "version": "1.0", "vulns": []}
    assert check_advisories.main([report(tmp_path, clean)]) == 0
    assert check_advisories.main([report(tmp_path)]) == 2
    assert check_advisories.main([report(tmp_path, clean, {"name": "odd", "skip_reason": "not found"})]) == 1
    with pytest.raises(FileNotFoundError):  # pip-audit failed before it wrote one
        check_advisories.main([str(tmp_path / "missing.json")])


@pytest.mark.parametrize(("status", "body", "expected"), [
    (200, {"severity": "high"}, "high"),
    (200, {"severity": "new word"}, "unknown"),
    (200, {}, "unknown"),
    (404, {"message": "Not Found"}, "unknown"),
])
def test_the_severity_comes_from_githubs_database(monkeypatch, status, body, expected):
    asked = []

    def get(url, headers, timeout):
        asked.append((url, headers.get("Authorization"), timeout))
        answer = requests.Response()
        answer.status_code, answer._content = status, json.dumps(body).encode()
        return answer

    monkeypatch.setattr(check_advisories.requests, "get", get)
    monkeypatch.setenv("GITHUB_TOKEN", "made-up")
    assert check_advisories.github_severity(GHSA) == expected
    assert asked == [(f"https://api.github.com/advisories/{GHSA}", "Bearer made-up", 20)]


def test_the_workflow_runs_weekly_and_can_change_nothing():
    assert re.search(r'^    - cron: "\d+ \d+ \* \* [0-6]"$', WORKFLOW, re.M)
    assert "  workflow_dispatch:\n" in WORKFLOW
    assert WORKFLOW.count("permissions:") == 1 and "permissions:\n  contents: read\n\n" in WORKFLOW
    assert not re.search(r"\bfix\b|--fix|git (?:commit|push)|: write", WORKFLOW)
    for name in ("requirements.txt", "requirements-dev.txt", "requirements-toolrunner.txt"):
        assert f"-r {name}" in WORKFLOW
    assert "npm audit --package-lock-only --audit-level=high" in WORKFLOW


def test_the_workflow_uses_the_recorded_versions():
    used = dict(re.findall(r"uses: ([\w/-]+)@(\S+)", WORKFLOW))
    assert used and used == {name: ACTIONS.get(name) for name in used}
    pin = re.search(r"^requests==\S+$", (ROOT / "requirements.txt").read_text(), re.M)
    assert pin and f" {pin.group()}\n" in WORKFLOW
