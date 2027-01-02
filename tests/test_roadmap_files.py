"""DLQ-68: the project's own nextsteps.read tool can read the roadmap, and finished work stays findable."""

import json

from davellm_toolpack_local import execute_local
from tests.test_repository_hygiene import ROOT
from tests.test_toolpack import pack  # noqa: F401  (fixture)

ROADMAP = ROOT / "docs" / "NEXT_STEPS.json"


def test_nextsteps_read_returns_the_roadmap(pack):  # noqa: F811
    _, host, _, folder = pack
    copy = folder / "NEXT_STEPS.json"
    copy.write_bytes(ROADMAP.read_bytes())
    host.config["sources"]["roadmap"] = {"path": str(copy), "users": ["default"]}
    record = execute_local("nextsteps.read", {"source": "roadmap"}, host)["record"]
    assert record == json.loads(ROADMAP.read_text(encoding="utf-8"))
    assert record["id"] == "davellm" and record["nextStep"]["title"]


def test_the_archives_are_there_and_repeat_nothing():
    roadmap = json.loads(ROADMAP.read_text(encoding="utf-8"))
    names = [roadmap["archive"]["file"], *roadmap["archive"]["earlier"]]
    assert sorted(names) == sorted(str(path.relative_to(ROOT).as_posix()) for path in (ROOT / "docs").glob("NEXT_STEPS_ARCHIVE_*.json"))
    archives = [json.loads((ROOT / name).read_text(encoding="utf-8")) for name in names]
    for place, archive in enumerate(archives):
        for other in [roadmap, *archives[:place]]:
            assert archive["evidence"].keys().isdisjoint(other["evidence"])
    for key in ("findings", "phases", "shipped", "decisionsForDave", "decisionHistory"):
        assert any(archive[key] for archive in archives), key
        for archive in archives:
            assert not [entry for entry in archive[key] if entry in roadmap[key]], key
