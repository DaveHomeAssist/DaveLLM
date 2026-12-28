"""DLQ-100: one file holds the chats and projects, and brings them back on a router that has none."""

import json
import zipfile
from io import BytesIO

import pytest

import davellm_backup as backups
from document_files import text_pdf
from test_api_contracts import AUTH

CHATS, PROJECTS, CONTEXT = "chats.json", "projects.json", "project_context.json"


def filled(router, client, folder=""):
    """A router with two projects and three chats, through its own routes where there is one."""
    ids = []
    for name in ("Juniper tour", "Studio"):
        made = client.post("/projects", json={"name": name, "system_prompt": f"Rules of {name}."}, headers=AUTH).json()
        ids.append(made["project_id"])
    first = ids[0]
    url = f"/projects/{first}"
    assert client.put(f"{url}/notepad", json={"content": "Load in at 8"}, headers=AUTH).status_code == 200
    brain = client.get(f"{url}/brain", headers=AUTH).json()
    saved = client.put(f"{url}/brain", headers=AUTH, json={"pinned_text": "Doors at 19", "expected_revision": brain["revision"]})
    assert saved.status_code == 200, saved.text
    pdf = ("rider.pdf", text_pdf(["Walrus 4417"]), "application/pdf")
    assert client.post(f"{url}/files", files={"file": pdf}, headers=AUTH).json()["status"] == "indexed"
    router.SETTINGS["global_system_prompt"] = "Be brief."
    router.save_settings(router.SETTINGS)
    router.PROJECTS[first]["output_directory"] = folder
    for name, project in (("a", first), ("b", ids[1]), ("c", None)):
        chat = router.new_conversation_record("default", project)
        chat["title"] = f"Chat {name}"
        chat["messages"] = [{"role": "user", "content": f"Where is {name}? é 🎛"}, {"role": "assistant", "content": "Here."}]
        router.CONVERSATIONS[f"chat-{name}"] = chat
    router.PROJECT_CONTEXT.add_artifact(first, title="Plan", kind="markdown", body="# Plan", conversation_id="chat-a", source_message_index=1)
    router.save_conversations(router.CONVERSATIONS)
    router.save_projects(router.PROJECTS)
    return first


def everything(client, project_id):
    """What a reader sees: every chat, every project and what the first project holds."""
    url = f"/projects/{project_id}"
    chats = {chat["conversation_id"]: client.get(f"/conversations/{chat['conversation_id']}", headers=AUTH).json()
             for chat in client.get("/conversations", headers=AUTH).json()}
    parts = [client.get(f"{url}{part}", headers=AUTH).json() for part in ("", "/notepad", "/brain", "/files", "/artifacts")]
    return {"chats": chats, "projects": client.get("/projects", headers=AUTH).json(), "parts": parts,
            "global": client.get("/instructions/global", headers=AUTH).json()}


def restore(client, content, name="backup.zip"):
    return client.post("/backup/restore", files={"file": (name, content, "application/zip")}, headers=AUTH)


@pytest.fixture
def made(router_factory):
    router, client, _ = router_factory()
    project_id = filled(router, client)
    answer = client.get("/backup", headers=AUTH)
    assert answer.status_code == 200, answer.text
    return project_id, answer, everything(client, project_id)


def changed(content, edit):
    """The same backup after `edit` changed its parts, with a list of parts that fits them again."""
    with zipfile.ZipFile(BytesIO(content)) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(parts.pop("manifest.json"))
    edit(parts, manifest)
    manifest["parts"] = {name: backups.digest(data) for name, data in parts.items()}
    out = BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in {**parts, "manifest.json": json.dumps(manifest).encode()}.items():
            archive.writestr(name, data)
    return out.getvalue()


def test_one_backup_brings_chats_and_projects_back_on_a_clean_copy(made, router_factory):
    project_id, answer, before = made
    assert "attachment; filename=\"davellm-backup-" in answer.headers["content-disposition"]
    router, client, data_dir = router_factory()
    router.CONVERSATIONS["empty"] = router.new_conversation_record("default", None)  # one opened and not used yet
    empty = {"empty"}
    done = restore(client, answer.content)
    assert done.status_code == 200, done.text
    assert done.json() == {"chats": 3, "projects": 2, "files": 1, "folders_left_out": 0, "instructions_kept": False}
    after = everything(client, project_id)
    after["chats"] = {key: chat for key, chat in after["chats"].items() if key not in empty}
    assert after == before
    # and it is on disk, with the file itself
    assert set(router.load_conversations()) - empty == set(before["chats"])
    assert len(router.load_projects()) == 2
    stored = [path for path in (data_dir / "project_uploads" / project_id).iterdir()]
    assert [path.read_bytes() for path in stored] == [text_pdf(["Walrus 4417"])]
    assert client.delete(f"/projects/{project_id}", headers=AUTH).status_code == 200


def test_a_backup_holds_no_key_and_is_not_left_behind(made):
    _, answer, _ = made
    with zipfile.ZipFile(BytesIO(answer.content)) as archive:
        everything_in_it = b"".join(archive.read(name) for name in archive.namelist())
    assert AUTH["X-API-Key"].encode() not in everything_in_it


def test_a_router_with_chats_or_projects_is_left_as_it_is(made, router_factory):
    _, answer, _ = made
    router, client, _ = router_factory()
    project = client.post("/projects", json={"name": "Mine"}, headers=AUTH).json()["project_id"]
    refused = restore(client, answer.content)
    assert refused.status_code == 409 and "no chats and no projects" in refused.json()["detail"]
    client.delete(f"/projects/{project}", headers=AUTH)
    chat = router.new_conversation_record("default", None)
    chat["messages"] = [{"role": "user", "content": "keep me"}]
    router.CONVERSATIONS["mine"] = chat
    assert restore(client, answer.content).status_code == 409
    assert list(router.CONVERSATIONS) == ["mine"] and router.PROJECTS == {}


def drop_a_project(parts, _):
    parts[PROJECTS] = b"{}"


def climb(parts, _):
    rows = json.loads(parts[CONTEXT])
    rows["project_files"][0]["stored_name"] = "../../dave_projects.json"
    parts[CONTEXT] = json.dumps(rows).encode()


def climb_by_id(parts, _):
    parts[PROJECTS] = json.dumps({"..": {"name": "x"}}).encode()


def stray(parts, _):
    parts["files/../evil"] = b"x"


def newer(_, manifest):
    manifest["version"] = backups.VERSION + 1


def no_messages(parts, _):
    parts[CHATS] = json.dumps({"a": {"title": "x", "messages": ["text"]}}).encode()


@pytest.mark.parametrize("edit,words", [
    (drop_a_project, "do not fit together"), (climb, "do not fit together"), (climb_by_id, "do not fit together"),
    (stray, "do not fit together"), (newer, "newer DaveLLM"), (no_messages, "do not fit together"),
], ids=lambda value: getattr(value, "__name__", None))
def test_a_backup_that_does_not_fit_changes_nothing(made, router_factory, edit, words):
    _, answer, _ = made
    router, client, data_dir = router_factory()
    refused = restore(client, changed(answer.content, edit))
    assert refused.status_code == 422 and words in refused.json()["detail"], refused.text
    assert router.CONVERSATIONS == {} and router.PROJECTS == {}
    assert not [path for path in (data_dir / "project_uploads").rglob("*") if path.is_file()]


def test_a_damaged_or_wrong_file_is_refused(made, router_factory):
    _, answer, _ = made
    _, client, _ = router_factory()
    middle = len(answer.content) // 2
    damaged = answer.content[:middle] + b"\0\0\0\0\0\0\0\0" + answer.content[middle + 8:]
    for content in (b"", b"no zip", answer.content[:-40], damaged):
        refused = restore(client, content)
        assert refused.status_code == 422, content[:20]
        assert len(refused.json()["detail"]) <= 200


def test_a_restore_that_fails_halfway_leaves_nothing(made, router_factory, monkeypatch):
    _, answer, _ = made
    router, client, data_dir = router_factory()
    write = router.save_projects

    def fail_once(projects):
        monkeypatch.setattr(router, "save_projects", write)
        raise router.PersistenceError(router.PERSISTENCE_FAILED)

    monkeypatch.setattr(router, "save_projects", fail_once)
    assert restore(client, answer.content).status_code == 503
    assert router.CONVERSATIONS == {} and router.PROJECTS == {}
    assert router.load_conversations() == {} and router.load_projects() == {}
    assert not [path for path in (data_dir / "project_uploads").rglob("*") if path.is_file()]
    assert restore(client, answer.content).status_code == 200, "and the same file still works"


def test_a_folder_this_router_does_not_allow_is_left_out(router_factory, tmp_path):
    router, client, _ = router_factory()
    project_id = filled(router, client, folder=str(tmp_path / "gone"))
    content = client.get("/backup", headers=AUTH).content
    second, other, _ = router_factory()
    second.SETTINGS["global_system_prompt"] = "Mine."
    done = restore(other, content).json()
    assert (done["folders_left_out"], done["instructions_kept"]) == (1, True)
    assert not other.get(f"/projects/{project_id}", headers=AUTH).json()["output_directory"]
    assert other.get("/instructions/global", headers=AUTH).json()["content"] == "Mine."


def test_only_a_restore_may_send_a_large_body(router_factory, monkeypatch):
    router, client, _ = router_factory()
    monkeypatch.setattr(router, "MAX_REQUEST_BODY", 1000)
    big = b"x" * 5000
    assert restore(client, big).status_code == 422
    assert client.post("/audio/transcribe", files={"file": ("a.wav", big)}, headers=AUTH).status_code == 413
    monkeypatch.setattr(router, "MAX_BACKUP_BYTES", 2000)
    assert restore(client, big).status_code == 413
    assert client.post("/backup/restore", files={"file": ("a", big)}).status_code == 401
    assert client.get("/backup").status_code == 401


def test_every_table_of_the_project_database_is_in_a_backup(router_factory):
    import project_context
    router, _, _ = router_factory()
    with router.PROJECT_CONTEXT._connect() as connection:
        tables = {row["name"] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}
    assert tables == set(project_context.BACKUP_TABLES)
