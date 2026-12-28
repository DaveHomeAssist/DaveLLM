#!/usr/bin/env python3
"""Fail when a pinned Python package has a high or critical advisory (DLQ-69).

`pip-audit` finds the advisories but does not say how severe they are, so this reads its JSON report
and asks GitHub's public advisory database for each one. An advisory whose severity cannot be read
counts as high: a person looks at it, and nothing passes because a lookup failed. It changes nothing.

    pip-audit -f json -o report.json -r requirements.txt ...
    python scripts/check_advisories.py report.json
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path

import requests

GITHUB_ADVISORY = "https://api.github.com/advisories/"
GHSA = re.compile(r"GHSA(?:-[0-9a-z]{4}){3}")
SEVERITIES = ("unknown", "low", "medium", "high", "critical")
PASSING = ("low", "medium")


def github_severity(ghsa_id: str) -> str:
    headers = {"Accept": "application/vnd.github+json"}
    if token := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    try:
        answer = requests.get(GITHUB_ADVISORY + ghsa_id, headers=headers, timeout=20)
        answer.raise_for_status()
        severity = answer.json()["severity"]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return "unknown"
    return severity if severity in SEVERITIES else "unknown"


def advisories(report: dict, severity_of: Callable[[str], str]) -> list[tuple[str, str]]:
    """One (severity, line) for each package and advisory; a report that cannot be read raises."""
    found: dict[tuple[str, str], tuple[str, str]] = {}
    for package in report["dependencies"]:
        name = package["name"]
        if "skip_reason" in package:
            found[name, ""] = ("unknown", f"{name}: not checked, {package['skip_reason']}")
            continue
        for item in package["vulns"]:
            if (name, item["id"]) in found:  # pip-audit repeats an advisory it met in two sources
                continue
            ids = [known for known in (item["id"], *item["aliases"]) if GHSA.fullmatch(known)]
            severity = max((severity_of(known) for known in ids), key=SEVERITIES.index, default="unknown")
            fixed = ", ".join(item["fix_versions"]) or "no release"
            label = " ".join(dict.fromkeys((item["id"], *ids)))
            found[name, item["id"]] = (severity, f"{name} {package['version']}: {label}, fixed in {fixed}")
    return list(found.values())


def main(arguments: list[str]) -> int:
    if len(arguments) != 1:
        print("usage: check_advisories.py <pip-audit JSON report>", file=sys.stderr)
        return 2
    report = json.loads(Path(arguments[0]).read_text(encoding="utf-8"))
    if not report["dependencies"]:
        print("The report names no package, so nothing was checked.", file=sys.stderr)
        return 2
    found = advisories(report, github_severity)
    for severity, line in sorted(found, key=lambda entry: SEVERITIES.index(entry[0]), reverse=True):
        print(f"[{severity}] {line}")
    failing = sum(severity not in PASSING for severity, _ in found)
    print(f"{len(report['dependencies'])} packages, {len(found)} advisories, "
          f"{failing} high, critical or of unknown severity")
    return 1 if failing else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
