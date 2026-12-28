"""Each router fixture owns only the folder locks it acquired during its imports."""
import os

import pytest

import davellm_storage as storage


@pytest.fixture
def after_routers():
    # Requested before router_factory so these checks run after the clients close.
    acquired = {}
    yield acquired
    for folder, handle in acquired.items():
        assert folder not in storage._HELD
        with pytest.raises(OSError):
            os.fstat(handle)


def test_multiple_routers_stay_locked_until_client_close(after_routers, router_factory, monkeypatch):
    for _ in range(3):
        _, client, folder = router_factory()
        path = folder.resolve()
        after_routers[path] = storage._HELD[path]
        close = client.close

        def check_then_close(path=path, close=close):
            assert storage._HELD[path] == after_routers[path]
            os.fstat(after_routers[path])
            close()

        monkeypatch.setattr(client, "close", check_then_close)


def test_a_failed_import_still_gives_back_its_lock(after_routers, router_factory, tmp_path):
    folder = (tmp_path / "data-0").resolve()
    folder.mkdir()
    (folder / "dave_conversations.json").write_text("{", encoding="utf-8")
    with pytest.raises(storage.StorageError, match="did not start"):
        router_factory()
    after_routers[folder] = storage._HELD[folder]


@pytest.fixture
def existing_lock(tmp_path):
    folder = (tmp_path / "data-0").resolve()
    storage.hold_data_folder(folder)
    handle = storage._HELD[folder]
    try:
        yield folder
        assert storage._HELD[folder] == handle
        os.fstat(handle)
    finally:
        if storage._HELD.get(folder) == handle:
            os.close(storage._HELD.pop(folder))


def test_a_preexisting_lock_survives_teardown(existing_lock, router_factory):
    assert router_factory()[2].resolve() == existing_lock
