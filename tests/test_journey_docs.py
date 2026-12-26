"""Keep the screen inventory, walkthrough and test links in sync."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_journey_coverage():
    spec = (ROOT / "PROJECT_SPEC.md").read_text()
    guide = (ROOT / "docs/USER_GUIDE.md").read_text()
    journeys = (ROOT / "docs/JOURNEYS.md").read_text()
    landing = (ROOT / "docs/index.html").read_text()
    ids = re.findall(r"^\| (FR-\d+) \|", spec, re.M)
    assert ids and len(ids) == len(set(ids))
    assert "docs/JOURNEYS.md" in spec and "USER_GUIDE.md" in landing
    rows = [line for line in journeys.splitlines() if re.match(r"^\| J\d+", line)]
    assert len(rows) >= 24
    for line in rows:
        _, identifier, goal, state, evidence, check, _ = line.split("|")
        assert all(s.strip() for s in (identifier, goal, state, evidence, check))
        links = re.findall(r"\]\(\.\./([^)#]+)", line)
        assert any(p.startswith("tests/") for p in links)
        assert all((ROOT / p).is_file() for p in links)
    for section in ("Chat", "Projects", "Cluster", "Live", "Settings", "Image dialog", "Command palette"):
        assert section in spec.split("## 6. ")[1].split("## 7. ")[0]
        assert section.lower() in guide.lower()
    for keyword in ("projects", "tools", "approval"):
        assert keyword in landing.lower() and keyword in guide.lower()
    assert "PDF" in guide and "Word" in guide


def test_original_audit_numbers_and_guide_checks():
    journeys = (ROOT / "docs/JOURNEYS.md").read_text()
    guide = (ROOT / "docs/USER_GUIDE.md").read_text()
    rows = [line for line in journeys.splitlines() if re.match(r"^\| \d+ \|", line)]
    assert [int(row.split("|")[1]) for row in rows] == list(range(1, 25))
    features = set(re.findall(r"^\| (J\d+) \|", journeys, re.M))
    for row in rows:
        refs = set(re.findall(r"\bJ\d+\b", row))
        assert refs and refs <= features
        for path in re.findall(r"\]\(\.\./([^)#]+)", row):
            assert (ROOT / path).is_file()

    # UD-04 names the audit numbers, which differ from the interface IDs.
    checks = {
        1: ("First open", "chat only", "Node", "Model"),
        3: ("Ask a question", "streams", "title"),
        7: ("Text or CSV file", "CSV", "Attach"),
        11: ("Project with documents", "Sources", "Upload"),
        15: ("Change a file, tool picked by hand", "file.edit", "Approve once", "Reject"),
    }
    for number, (name, *terms) in checks.items():
        row = rows[number - 1]
        assert row.split("|")[2].strip() == name
        link = re.search(r"\]\(USER_GUIDE\.md#([a-z0-9-]+)\)", row)
        assert link
        heading = link[1].replace("-", " ")
        sections = guide.lower().split("\n## ")
        section = next(s for s in sections if s.startswith(heading + "\n"))
        assert all(term.lower() in section for term in terms)
