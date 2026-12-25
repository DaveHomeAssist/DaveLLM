"""What the router does with its data folder when something is wrong with it (davellm_storage.py).

Each of these lost saved chats or projects before: a damaged file was read as "no chats" and then saved
over, two saves shared one temporary file, and two routers in one folder saved over each other.
"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from conftest import TEST_API_KEY

ROOT = Path(__file__).resolve().parents[1]
AUTH = {"X-API-Key": TEST_API_KEY}
STORES = ("dave_conversations.json", "dave_projects.json", "dave_settings.json")
DAMAGE = {
    "cut short": b'{"c1": {"title": "private title", "messages": [',
    "empty": b"",
    "not an object": b'["private title"]',
    "not text": b"\xff\xfe\x00private title",
}


def start_router(data_dir, log):
    env = {**os.environ, "DAVE_DATA_DIR": str(data_dir), "DAVE_API_KEY": TEST_API_KEY, "DAVE_NODES": "[]",
           "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    with open(log, "wb") as output:
        return subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", "0"],
            cwd=ROOT, env=env, stdout=output, stderr=subprocess.STDOUT)


def wait_until_started(process, log):
    deadline = time.monotonic() + 60
    while "Application startup complete" not in log.read_text(encoding="utf-8"):
        assert process.poll() is None and time.monotonic() < deadline, log.read_text(encoding="utf-8")
        time.sleep(0.05)


@pytest.mark.parametrize("store", STORES)
@pytest.mark.parametrize("damage", DAMAGE.values(), ids=DAMAGE.keys())
def test_a_file_that_cannot_be_read_stops_the_start_and_stays_as_it_is(router_factory, tmp_path, store, damage):
    path = tmp_path / "data-0" / store
    path.parent.mkdir()
    path.write_bytes(damage)
    with pytest.raises(RuntimeError, match="did not start") as stopped:
        router_factory()
    assert str(path) in str(stopped.value)
    assert "private title" not in str(stopped.value)
    assert path.read_bytes() == damage


def test_a_link_to_a_missing_file_is_not_an_empty_store(router_factory, tmp_path):
    path = tmp_path / "data-0" / STORES[0]
    path.parent.mkdir()
    path.symlink_to(tmp_path / "unmounted" / "chats.json")
    with pytest.raises(RuntimeError, match="did not start"):
        router_factory()
    assert path.is_symlink()


def test_a_folder_with_nothing_saved_starts_empty(router_factory):
    router, client, _ = router_factory()
    assert (router.CONVERSATIONS, router.PROJECTS, router.SETTINGS) == ({}, {}, {})
    assert client.get("/conversations", headers=AUTH).json() == []


def test_the_real_server_ends_and_leaves_a_damaged_file_alone(tmp_path):
    path = tmp_path / STORES[0]
    path.write_bytes(DAMAGE["cut short"])
    log = tmp_path / "router.log"
    assert start_router(tmp_path, log).wait(timeout=30) != 0
    assert path.read_bytes() == DAMAGE["cut short"]
    assert "The file was not changed" in log.read_text(encoding="utf-8")


def test_saves_at_the_same_moment_all_succeed_and_the_file_is_always_whole(router_factory):
    router, _, _ = router_factory()
    chats = {f"c{index}": {"title": "t", "messages": [{"role": "user", "content": "x" * 200}] * 20}
             for index in range(60)}
    router.save_conversations(chats)
    failed, broken, done = [], [], threading.Event()

    def save():
        for _ in range(8):
            try:
                router.save_conversations(chats)
            except Exception as exc:
                failed.append(repr(exc))

    def read():
        while not done.is_set():
            try:
                json.loads(router.DATA_FILE.read_text())
            except ValueError as exc:
                broken.append(repr(exc))

    reader = threading.Thread(target=read)
    savers = [threading.Thread(target=save) for _ in range(3)]
    for thread in (reader, *savers):
        thread.start()
    for thread in savers:
        thread.join()
    done.set()
    reader.join()
    assert (failed, broken) == ([], [])


def test_a_save_survives_chats_that_come_and_go_while_it_writes(router_factory):
    router, _, _ = router_factory()
    chats = {f"c{index}": {"messages": ["x"] * 50} for index in range(300)}
    done = threading.Event()

    def change():
        while not done.is_set():
            chats["new"] = {"messages": []}
            chats.pop("new")

    other = threading.Thread(target=change)
    other.start()
    try:
        for _ in range(10):
            router.save_conversations(chats)
    finally:
        done.set()
        other.join()
    assert set(router.load_conversations()) >= {f"c{index}" for index in range(300)}


def test_an_older_save_never_lands_on_a_newer_one(router_factory, monkeypatch):
    router, _, _ = router_factory()
    chats = {"first": {"messages": []}}
    writing, go_on = threading.Event(), threading.Event()
    real_replace = Path.replace

    def slow_once(self, target):
        if not writing.is_set():
            writing.set()
            go_on.wait(10)
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", slow_once)
    older = threading.Thread(target=router.save_conversations, args=(chats,))
    older.start()
    assert writing.wait(10)
    chats["second"] = {"messages": []}
    newer = threading.Thread(target=router.save_conversations, args=(chats,))
    newer.start()
    newer.join(0.3)
    go_on.set()
    older.join()
    newer.join()
    assert set(router.load_conversations()) == {"first", "second"}


def test_recording_a_tool_run_keeps_a_chat_saved_at_the_same_moment(router_factory, monkeypatch):
    from types import SimpleNamespace
    router, _, _ = router_factory()
    router.CONVERSATIONS["ran"] = router.new_conversation_record("default", None)
    real_save, others = router.save_conversations, []

    def another_chat():
        router.CONVERSATIONS["other"] = router.new_conversation_record("default", None)
        real_save(router.CONVERSATIONS)

    def save_beside_another(conversations):
        others.append(threading.Thread(target=another_chat))
        others[0].start()
        others[0].join(0.3)
        real_save(conversations)

    monkeypatch.setattr(router, "save_conversations", save_beside_another)
    binding = SimpleNamespace(conversation_id="ran", user_id="default", user_prompt="List the files")
    monkeypatch.setattr(router, "_run_cause", lambda *_: None)
    monkeypatch.setattr(router, "saved_tool_activity", lambda *_: {})
    router._record_run("run_x", SimpleNamespace(snapshot=None, status="cancelled"), binding)
    others[0].join()
    saved = router.load_conversations()
    assert set(saved) == {"ran", "other"}
    assert saved["ran"]["messages"][0]["content"] == "List the files"


def test_a_second_router_is_refused_until_the_first_has_ended(tmp_path):
    data, logs = tmp_path / "data", [tmp_path / f"{index}.log" for index in range(3)]
    first = start_router(data, logs[0])
    try:
        wait_until_started(first, logs[0])
        assert start_router(data, logs[1]).wait(timeout=30) != 0
        assert "Another DaveLLM router is using the data folder" in logs[1].read_text(encoding="utf-8")
        assert first.poll() is None
    finally:
        first.kill()  # as in a crash: nothing gets to clean up
        first.wait()
    third = start_router(data, logs[2])
    try:
        wait_until_started(third, logs[2])
    finally:
        third.terminate()
        third.wait(timeout=30)


def test_the_folder_is_held_on_a_system_without_fcntl(monkeypatch, tmp_path):
    import davellm_storage
    taken = []

    class Windows:
        LK_NBLCK = 2

        @staticmethod
        def locking(handle, mode, size):
            if taken:
                raise PermissionError(13, "Permission denied")
            taken.append((mode, size))

    monkeypatch.setattr(davellm_storage, "fcntl", None)
    monkeypatch.setattr(davellm_storage, "msvcrt", Windows, raising=False)
    monkeypatch.setattr(davellm_storage, "_HELD", {})
    davellm_storage.hold_data_folder(tmp_path)
    davellm_storage.hold_data_folder(tmp_path)
    assert taken == [(2, 1)]
    monkeypatch.setattr(davellm_storage, "_HELD", {})
    with pytest.raises(davellm_storage.StorageError, match="Another DaveLLM router"):
        davellm_storage.hold_data_folder(tmp_path)
