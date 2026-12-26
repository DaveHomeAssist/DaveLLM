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
    for section in ("Chat", "Projects", "Cluster", "Live", "Settings"):
        assert section in spec.split("## 6. ")[1].split("## 7. ")[0]
        assert section in guide
    for keyword in ("projects", "tools", "approval"):
        assert keyword in landing.lower() and keyword in guide.lower()
    assert "PDF" in guide and "Word" in guide
