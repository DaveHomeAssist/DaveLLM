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


def test_the_archive_is_there_and_repeats_nothing():
    roadmap = json.loads(ROADMAP.read_text(encoding="utf-8"))
    archive = json.loads((ROOT / roadmap["archive"]["file"]).read_text(encoding="utf-8"))
    assert archive["evidence"].keys().isdisjoint(roadmap["evidence"])
    for key in ("findings", "phases", "shipped", "decisionsForDave", "decisionHistory"):
        assert archive[key]
        assert not [entry for entry in archive[key] if entry in roadmap[key]], key
