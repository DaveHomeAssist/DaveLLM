"""DLQ-52: CI holds the DaveHarness package to the minimum line coverage its H8 record states.

The Tests step of the workflow runs a bare `coverage report`. That command is a gate only because
`.coveragerc` limits it to the package and sets the minimum. From 2026-11-01 the file was missing:
two unrelated commits had removed it, and the step passed at any figure. So the file and the bare
commands are held together here, and a run without the file fails in the tests themselves.
"""

from __future__ import annotations

import re
from pathlib import Path

import coverage


ROOT = Path(__file__).resolve().parents[1]
SETTINGS = ROOT / ".coveragerc"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
RECORD = ROOT / "docs" / "DAVEHARNESS_H8_QUALIFICATION.md"


def recorded_minimum() -> int:
    found = re.findall(r"package-only coverage at least (\d+)%", RECORD.read_text(encoding="utf-8"))
    assert len(found) == 1, found
    return int(found[0])


def test_the_settings_hold_the_package_to_the_recorded_minimum():
    assert SETTINGS.is_file(), "`.coveragerc` is missing, so `coverage report` in CI has no minimum"
    # coverage reads the file itself, so this is what the report command will use.
    settings = coverage.Coverage(config_file=str(SETTINGS))
    assert settings.get_option("report:include") == ["daveharness/*"]
    assert settings.get_option("report:fail_under") >= recorded_minimum()


def test_ci_measures_and_reports_with_those_settings():
    # A flag on either command would replace the file's settings, as the two other coverage steps
    # of the workflow do on purpose, and so would coverage's environment variable for another file.
    workflow = WORKFLOW.read_text(encoding="utf-8")
    commands = [line.strip() for line in workflow.splitlines()]
    assert "python -m coverage run -m pytest -q" in commands
    assert "python -m coverage report" in commands
    assert "COVERAGE_RCFILE" not in workflow
