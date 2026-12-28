"""DLQ-125: a router says which commit it runs, as it was when the process started."""

import pytest

from test_api_contracts import AUTH

COMMIT = "a" * 40
OTHER = "b" * 40


def checkout(folder, head, **refs):
    git = folder / ".git"
    git.mkdir()
    (git / "HEAD").write_text(head + "\n")
    for name, commit in refs.items():
        (git / "refs" / "heads").mkdir(parents=True, exist_ok=True)
        (git / "refs" / "heads" / name).write_text(commit + "\n")
    return folder


def test_the_commit_is_read_from_a_branch_or_a_detached_head(router_factory, tmp_path):
    router, _, _ = router_factory()
    (tmp_path / "one").mkdir(), (tmp_path / "two").mkdir()
    assert router.checkout_commit(checkout(tmp_path / "one", "ref: refs/heads/main", main=COMMIT)) == COMMIT
    assert router.checkout_commit(checkout(tmp_path / "two", OTHER)) == OTHER


def test_the_commit_of_a_packed_branch_is_read(router_factory, tmp_path):
    router, _, _ = router_factory()
    checkout(tmp_path, "ref: refs/heads/main")
    (tmp_path / ".git" / "packed-refs").write_text(
        f"# pack-refs with: peeled fully-peeled sorted\n{OTHER} refs/heads/not/main\n{COMMIT} refs/heads/main\n")
    assert router.checkout_commit(tmp_path) == COMMIT


@pytest.mark.parametrize("head", ["ref: refs/heads/gone", "ref: ../../secret", "not a commit", ""])
def test_anything_else_is_unknown(router_factory, tmp_path, head):
    router, _, _ = router_factory()
    (tmp_path / "secret").write_text("text")
    assert router.checkout_commit(checkout(tmp_path, head)) is None


def test_a_copy_without_git_is_unknown(router_factory, tmp_path):
    router, _, _ = router_factory()
    assert router.checkout_commit(tmp_path) is None


def test_the_route_needs_the_key_and_asks_no_node(router_factory, monkeypatch):
    router, client, _ = router_factory()
    monkeypatch.setattr(router, "RUNNING_COMMIT", COMMIT)
    assert client.get("/monitoring/revision").status_code == 401
    answer = client.get("/monitoring/revision", headers=AUTH)
    assert answer.json() == {"version": router.PRODUCT_VERSION, "commit": COMMIT}
    assert "commit" not in client.get("/health").json()


def test_the_start_writes_the_commit_to_the_log(router_factory, monkeypatch, capsys):
    router, client, _ = router_factory()
    monkeypatch.setattr(router, "RUNNING_COMMIT", COMMIT)
    with client:
        pass
    assert f"started (commit {COMMIT[:7]})" in capsys.readouterr().out
