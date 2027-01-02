"""DLQ-63: the CI workflow keeps its actions current and installs the test browser in a step of its own.

Two things went wrong here without any change to the project's code.

The four GitHub actions stayed on versions written for a Node release that GitHub has retired, so the
runner forced them onto a newer one and every job printed deprecation notices (57 lines over the five
jobs of one run on 2026-12-23). The two desktop jobs were added later with those same old versions,
copied from the first job. So the version of each action is held in one place, `ACTIONS` below, and
a `uses:` line anywhere in the workflow that names another action or another version fails.

One step installed the browser and then ran three fixtures, all under one five minute limit. On
2026-12-22 a slow download used that limit up and the job failed before a fixture had started. So
the install is held to a step and a limit of its own, ahead of every step that runs a fixture.

The workflow is read as text, because the project pins no YAML parser.
"""

from __future__ import annotations

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"

# The version each action is used at. To raise one, read the release notes of every major version in
# between (an input is removed or a default changed at a major version), change it here and in the
# workflow in one commit, and read the next run's job logs for notices.
ACTIONS = {
    "actions/checkout": "v7",
    "actions/setup-python": "v7",
    "actions/setup-node": "v7",
    "actions/upload-artifact": "v7",
}

INSTALL = "npx playwright install --with-deps chromium"
# DLQ-86: the install is a download, so a failed try is made once more, under the same time limit.
INSTALL_TWICE = f"{INSTALL} || {INSTALL}"
FIXTURE = re.compile(r"tests/browser_\w+\.cjs")


def job_steps(text: str) -> dict[str, list[str]]:
    """The steps of each job, in order, each as the text of its lines."""
    jobs: dict[str, list[str]] = {}
    job = None
    in_jobs = False
    for line in text.splitlines():
        if line == "jobs:":
            in_jobs = True
            continue
        if not in_jobs:
            continue
        named = re.fullmatch(r"  ([A-Za-z0-9_-]+):", line)
        if named:
            job = named.group(1)
            jobs[job] = []
            continue
        if job is None:
            continue
        if line.startswith("      - "):
            jobs[job].append(line)
        elif jobs[job] and (line.startswith("        ") or not line.strip()):
            jobs[job][-1] += "\n" + line
    return jobs


def commands(step: str) -> list[str]:
    """The command lines of a step's `run`, without comments and blank lines."""
    one_line = re.search(r"^ +run: (?!\|)(.+)$", step, re.M)
    if one_line:
        return [one_line.group(1).strip()]
    block = re.search(r"^ +run: \|\n((?:.*\n?)*)", step, re.M)
    if not block:
        return []
    lines = [line.strip() for line in block.group(1).splitlines()]
    return [line for line in lines if line and not line.startswith("#")]


def setting(step: str, name: str) -> str | None:
    found = re.search(rf"^ +{re.escape(name)}: (.+)$", step, re.M)
    return found.group(1).strip() if found else None


def workflow() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def job_blocks() -> dict[str, str]:
    jobs = workflow().split("\njobs:\n", 1)[1]
    blocks = re.split(r"^  (?=[\w-]+:$)", jobs, flags=re.M)
    return {block.split(":", 1)[0].strip(): block for block in blocks if block.strip()}


def test_the_reader_finds_the_jobs_and_their_steps():
    # The other tests are only as good as this reading of the file.
    jobs = job_steps(workflow())
    assert set(jobs) == {"checks", "browser", "windows-desktop", "macos-desktop"}
    assert all(len(steps) >= 4 for steps in jobs.values()), {name: len(steps) for name, steps in jobs.items()}
    whitespace = [step for step in jobs["checks"] if setting(step, "- name") == "Whitespace check"]
    assert [commands(step) for step in whitespace] == [["git diff --check"]]


def test_every_python_version_combines_its_own_shards_before_applying_the_coverage_gate():
    jobs = job_steps(workflow())
    checks = job_blocks()["checks"]
    assert 'python: ["3.12", "3.13", "3.14"]' in checks
    assert 'python-version: ${{ matrix.python }}' in checks and "fail-fast: false" in checks
    tests = [step for step in jobs["checks"] if setting(step, "- name") == "Tests"]
    assert len(tests) == 1 and setting(tests[0], "if") is None
    assert commands(tests[0]) == [
        'python -m scripts.ci_shards 4 "$RUNNER_TEMP/shards" \\',
        "python -m coverage run -m pytest -q",
        'python -m coverage combine "$RUNNER_TEMP/shards"',
        "python -m coverage report",
        "python -m coverage xml",
    ]
    assert "continue-on-error" not in checks
    assert "qualification-python-${{ matrix.python }}" in checks and "coverage.xml" in checks


def test_the_lines_are_counted_the_fast_way_on_every_python_version():
    """DLQ-146: the older way took twice as long on 3.12, which made it the slowest job. Branches need the older way there."""
    steps = {step.splitlines()[0].strip(): step for step in job_steps(workflow())["checks"]}
    assert setting(steps["- name: Tests"], "COVERAGE_CORE") == "sysmon"
    assert "COVERAGE_CORE" not in steps["- name: Notion adapter coverage"]


def test_wider_report_and_separate_notion_branch_gate_follow_the_package_gate():
    runs = [line for step in job_steps(workflow())["checks"] for line in commands(step)]
    start = runs.index("python -m coverage xml") + 1
    assert runs[start:start + 3] == [
        "python -m coverage report --include='*' --fail-under=0 --skip-covered --sort=cover",
        "python -m coverage run --rcfile=/dev/null --branch --source=davellm_notion --data-file=.coverage-notion "
        "-m pytest -q tests/test_notion_tools.py tests/test_notion_adversarial.py tests/test_notion_independent_review.py",
        "python -m coverage report --rcfile=/dev/null --data-file=.coverage-notion --show-missing --fail-under=90",
    ]


def test_every_action_is_used_at_the_one_version_recorded_here():
    used: dict[str, set[str]] = {}
    for entry in re.findall(r"^ +(?:- )?uses: (\S+)$", workflow(), re.M):
        name, _, version = entry.partition("@")
        used.setdefault(name, set()).add(version)
    assert used == {name: {version} for name, version in ACTIONS.items()}


def test_every_job_starts_from_the_recorded_checkout():
    # A job added from an older example brings the older versions with it, as the desktop jobs did.
    for name, steps in job_steps(workflow()).items():
        assert steps[0].strip() == f"- uses: actions/checkout@{ACTIONS['actions/checkout']}", name


def test_windows_checks_node_provisioning_immediately_after_python_dependencies():
    steps = job_steps(workflow())["windows-desktop"]
    install = next(i for i, step in enumerate(steps) if setting(step, "- name") == "Install Python dependencies")
    provisioning = steps[install + 1]
    assert commands(provisioning) == ["python -m pytest -q tests/test_node_provisioning.py"]
    assert setting(provisioning, "if") is None and setting(provisioning, "continue-on-error") is None


def test_the_browser_install_is_a_step_with_a_time_limit_of_its_own():
    jobs = job_steps(workflow())
    installs = [(name, step) for name, steps in jobs.items() for step in steps if "playwright install" in step]
    assert [name for name, _ in installs] == ["browser"], "one install, in the job that runs the fixtures"
    step = installs[0][1]
    assert commands(step) == [INSTALL_TWICE], "the install shares its step, and so its time limit, with other commands"
    limit = setting(step, "timeout-minutes")
    assert limit is not None and limit.isdigit() and int(limit) >= 5, limit


def test_every_browser_fixture_runs_after_the_install_and_under_its_condition():
    steps = job_steps(workflow())["browser"]
    install = next(index for index, step in enumerate(steps) if "playwright install" in step)
    assert any(setting(step, "python-version") == '"3.14"' for step in steps[:install])
    assert any("npm ci" in commands(step) for step in steps[:install])
    assert any("pip install -r requirements.txt" in step for step in steps[:install])
    fixtures = [index for index, step in enumerate(steps) if any(FIXTURE.search(line) for line in commands(step))]
    assert fixtures, "the workflow runs no browser fixture"
    assert min(fixtures) > install, "a fixture runs before the browser is installed"
    for index in fixtures:
        step = steps[index]
        assert "playwright install" not in step
        # The dedicated Python 3.14 job must always run both the install and every fixture.
        assert setting(step, "if") == setting(steps[install], "if") is None, setting(step, "- name")
        limit = setting(step, "timeout-minutes")
        assert limit is not None and limit.isdigit(), setting(step, "- name")


def test_the_workshop_cases_run_in_the_job_that_has_a_browser_and_may_not_skip_there():
    steps = job_steps(workflow())["browser"]
    install = next(index for index, step in enumerate(steps) if "playwright install" in step)
    (place,) = [index for index, step in enumerate(steps) if any("tests/test_computer_workshop.py" in line for line in commands(step))]
    assert place > install and setting(steps[place], "DAVE_REQUIRE_BROWSER") == '"1"'


def test_a_run_that_started_on_main_is_never_cancelled_by_the_next_push():
    head = workflow().split("\njobs:", 1)[0]
    assert "  group: ci-${{ github.ref }}\n" in head
    assert "  cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}\n" in head


def test_every_job_has_a_time_limit_of_its_own():
    # DLQ-86: without one a job that hangs runs to GitHub's own limit of six hours. The limit is the job's
    # own line, not a step's, and the slowest green run of the check job had taken 18 minutes.
    limits = {}
    for name, job in job_blocks().items():
        found = re.search(r"^    timeout-minutes: (\d+)$", job, re.M)
        limits[name] = found and int(found.group(1))
    assert set(limits) == set(job_steps(workflow()))
    assert all(limit and 10 <= limit <= 60 for limit in limits.values()), limits


def test_the_shell_start_check_runs_on_all_three_systems():
    # DLQ-82: docs/OPERATIONS.md lists what the desktop shell asks for by system, so each system checks it.
    jobs = job_steps(workflow())
    for name in ("browser", "windows-desktop", "macos-desktop"):
        steps = jobs[name]
        runs = [step for step in steps if any("tests/browser_navigation.cjs" in line and "electron" in line for line in commands(step))]
        assert len(runs) == 1, f"{name} does not run the shell start check"
        if name != "browser":
            assert setting(runs[0], "SHELL_START_ONLY") == '"1"', name
            assert any("npm ci" in commands(step) for step in steps), f"{name} installs no Electron"
            download = next((index for index, step in enumerate(steps) if "npx electron --version" in commands(step)), None)
            assert download is not None and download < steps.index(runs[0]), f"{name} downloads Electron inside the check"
            assert setting(steps[download], "timeout-minutes"), name


def test_every_layout_fixture_runs_with_a_wide_and_a_narrow_default_font():
    # DLQ-85: a layout check can pass with one face and fail with a wider one, so each runs with both.
    for step in (step for step in job_steps(workflow())["browser"] if FIXTURE.search(step)):
        assert "for font in wide narrow; do" in step and 'FONTCONFIG_FILE="$PWD/tests/font_$font.conf"' in step, \
            setting(step, "- name")
    for face, family in (("wide", "DejaVu Sans"), ("narrow", "Liberation Sans")):
        assert f"<string>{family}</string>" in (ROOT / "tests" / f"font_{face}.conf").read_text(), face


def test_the_fixtures_run_on_playwrights_own_chromium():
    # DLQ-81: the runner sets CHROME_BIN to its Google Chrome, which asks Google's hosts for things.
    browser = job_blocks()["browser"].split("\n    steps:")[0]
    assert re.search(r'^      CHROME_BIN: ""$', browser, re.M)
    assert "needs:" not in browser and "if:" not in browser


def fixture_files() -> list[Path]:
    return sorted((ROOT / "tests").glob("browser_*.cjs"))


def test_every_browser_fixture_runs_in_ci():
    # DLQ-83: a fixture that no step runs keeps nothing green.
    jobs = job_steps(workflow())
    assert not any(FIXTURE.search(step) for step in jobs["checks"])
    run = "\n".join(line for step in jobs["browser"] for line in commands(step))
    missing = [path.name for path in fixture_files()
               if not re.search(rf"(?:^|\s)(?:node|electron)\b.*tests/{re.escape(path.name)}(?:\s|$)", run, re.M)]
    assert missing == [], f"no CI step runs {missing}"


def test_every_browser_fixture_holds_its_pages_to_the_policy():
    for path in fixture_files():
        source = path.read_text(encoding="utf-8")
        if path.name == "browser_navigation.cjs":  # Electron: it reads the violations of its own windows
            assert "securitypolicyviolation" in source, path.name
            continue
        assert "watchPolicy(" in source and ".check(page" in source, path.name


def test_the_documents_count_the_browser_fixtures():
    words = {9: "nine", 10: "ten", 11: "eleven", 12: "twelve", 13: "thirteen"}
    expected = words[len(fixture_files())]
    for name in ("README.md", "PROJECT_SPEC.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        # The paragraph on what the gate runs. Dated records further down keep the count of their day.
        gate = [line for line in text.splitlines() if "is the gate" in line]
        assert len(gate) == 1, name
        assert re.findall(r"\b(\w+) browser fixtures", gate[0]) == [expected], name
