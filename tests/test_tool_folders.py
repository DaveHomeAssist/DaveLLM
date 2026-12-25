"""GET /tool-folders lists only folders a project's output folder may be, and changes nothing."""
import os

import pytest

import davellm_files
from conftest import TEST_API_KEY

AUTH = {"X-API-Key": TEST_API_KEY}


def listing(client, path=""):
    return client.get("/tool-folders", headers=AUTH, params={"path": str(path)})


def names(answer):
    return [folder["name"] for folder in answer.json()["folders"]]


def test_the_route_needs_the_key(router_factory, tmp_path):
    _, client, _ = router_factory(tools=True, tool_roots=[str(tmp_path)])
    assert client.get("/tool-folders").status_code == 401


def test_roots_then_one_level_at_a_time(router_factory, tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    (first / "Shows" / "load in").mkdir(parents=True)
    (first / "archive").mkdir()
    (first / "notes.txt").write_text("not a folder")
    second.mkdir()
    _, client, _ = router_factory(tools=True, tool_roots=[str(second), str(first), str(tmp_path / "gone")])
    assert listing(client).json() == {
        "path": "", "parent": None, "truncated": False,
        "folders": [{"name": str(first), "path": str(first)}, {"name": str(second), "path": str(second)}]}
    top = listing(client, first)
    assert names(top) == ["archive", "Shows"]
    assert (top.json()["path"], top.json()["parent"]) == (str(first), None)
    inner = listing(client, first / "Shows")
    assert inner.json()["parent"] == str(first)
    assert names(inner) == ["load in"]
    # Every folder it offers is one the project accepts.
    chosen = inner.json()["folders"][0]["path"]
    saved = client.post("/projects", headers=AUTH, json={"name": "P", "output_directory": chosen})
    assert (saved.status_code, saved.json()["output_directory"]) == (200, chosen)


def test_no_roots_is_an_empty_list(router_factory):
    _, client, _ = router_factory(tools=True, tool_roots=[])
    assert listing(client).json()["folders"] == []
    assert listing(client, "/").status_code == 404


def test_links_secrets_and_ignored_folders_are_never_listed(router_factory, hostile_tree):
    _, client, _ = router_factory(tools=True, tool_roots=[str(hostile_tree.root)])
    before = hostile_tree.snapshot()
    queue, seen = [str(hostile_tree.root)], []
    while queue:
        answer = listing(client, queue.pop())
        assert answer.status_code == 200
        found = [folder["path"] for folder in answer.json()["folders"]]
        queue += found
        seen += found
    assert str(hostile_tree.at("docs/nested/deep")) in seen
    for path in seen:
        assert not os.path.islink(path) and path.startswith(str(hostile_tree.root) + os.sep)
        assert not {".ssh", ".aws", ".gnupg", ".git", "node_modules"} & set(path.split(os.sep))
    assert hostile_tree.snapshot() == before


def test_every_refusal_is_the_same_answer(router_factory, hostile_tree):
    router, client, _ = router_factory(tools=True, tool_roots=[str(hostile_tree.root)])
    refused = [hostile_tree.outside, hostile_tree.base, hostile_tree.at("missing"), hostile_tree.at("README.md"),
               hostile_tree.at(".ssh"), hostile_tree.at("docs/nested/.ssh"), hostile_tree.at("links/outside_dir"),
               hostile_tree.at("links/to_ssh"), hostile_tree.at("links/loop_a"), hostile_tree.at("../outside"),
               "docs", "~", "bad\x00path"]
    for path in refused:
        answer = listing(client, path)
        assert (answer.status_code, answer.json()) == (404, {"detail": router.FOLDER_NOT_LISTED}), path


@pytest.mark.parametrize("walk", [True, False])
def test_a_folder_swapped_for_a_link_is_not_listed(hostile_tree, monkeypatch, walk):
    if walk and not davellm_files.DESCRIPTOR_WALK:
        pytest.skip("no descriptor walk on this system")
    monkeypatch.setattr(davellm_files, "DESCRIPTOR_WALK", walk)
    admitted = hostile_tree.at("docs")
    assert davellm_files.list_folders(admitted) == (["nested"], False)
    admitted.rename(hostile_tree.at("moved"))
    admitted.symlink_to(hostile_tree.outside, target_is_directory=True)
    with pytest.raises(OSError):
        davellm_files.list_folders(admitted)


def test_a_long_list_is_cut_and_says_so(router_factory, tmp_path, monkeypatch):
    root = tmp_path / "root"
    for index in range(4):
        (root / f"f{index}").mkdir(parents=True)
    _, client, _ = router_factory(tools=True, tool_roots=[str(root)])
    monkeypatch.setattr(davellm_files, "FOLDER_LIST_MAX", 3)
    answer = listing(client, root)
    assert (names(answer), answer.json()["truncated"]) == (["f0", "f1", "f2"], True)
