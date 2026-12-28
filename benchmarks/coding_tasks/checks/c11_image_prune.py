import json
from datetime import datetime, timedelta, timezone

import pytest
from conftest import TEST_API_KEY

AUTH = {"X-API-Key": TEST_API_KEY}


@pytest.fixture
def images(router_factory, monkeypatch):
    monkeypatch.delenv("DAVE_IMAGE_DIR", raising=False)
    monkeypatch.setenv("DAVE_IMAGE_RETENTION_DAYS", "30")
    router, client, _ = router_factory()

    def old_image():
        saved = router.IMAGE_STORE.save(b"old", {"stage": "draft"})
        path = router.IMAGE_STORE.root / f"{saved['id']}.json"
        record = json.loads(path.read_text())
        record["created_utc"] = (datetime.now(timezone.utc) - timedelta(days=45)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        path.write_text(json.dumps(record))
        return path

    return router, client, old_image


def test_reads_delete_nothing_and_the_post_does(images, monkeypatch):
    router, client, old_image = images
    path = old_image()
    monkeypatch.setattr(router, "comfy_status", lambda *_: {"available": False})
    assert client.get("/image/library", headers=AUTH).status_code == 200
    assert client.get("/image/status", headers=AUTH).status_code == 200
    assert path.exists()
    assert client.post("/image/prune").status_code == 401 and path.exists()
    pruned = client.post("/image/prune", headers=AUTH)
    assert pruned.status_code == 200 and pruned.json() == {"deleted": 1}
    assert not path.exists()


@pytest.mark.asyncio
async def test_the_start_prunes_and_survives_a_disk_error(images, monkeypatch):
    router, _, old_image = images
    path = old_image()
    calls = []
    prune = router.IMAGE_STORE.prune
    monkeypatch.setattr(router.IMAGE_STORE, "prune", lambda *a, **k: calls.append(1) or prune(*a, **k))
    await router.startup_event()
    await router.shutdown_event()
    assert calls and not path.exists()

    def broken(*_args, **_kwargs):
        raise OSError("disk")

    monkeypatch.setattr(router.IMAGE_STORE, "prune", broken)
    await router.startup_event()
    await router.shutdown_event()
