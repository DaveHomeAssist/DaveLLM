import hashlib
import importlib.util
import json
import logging
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

import davellm_comfy
import davellm_image_policy as policy
from conftest import TEST_API_KEY
from davellm_comfy import (
    SUPPORTED_SCHEDULERS, TURBO_CHECKPOINT, ImageSpec, QualityPass, build_workflow, is_loopback_url,
    workflow_version,
)
from davellm_image_store import ImageNotFound, ImageStore, parse_retention_days

ROOT = Path(__file__).resolve().parents[1]
AUTH = {"X-API-Key": TEST_API_KEY}


def test_turbo_default_and_explicit_scheduler():
    checkpoint = "sd_xl_turbo_1.0_fp16.safetensors"
    spec = ImageSpec(prompt="road case", seed=3406450846279331269)
    graph = build_workflow(spec, checkpoint)
    assert graph["3"]["class_type"] == "SamplerCustom"
    assert graph["3"]["inputs"]["noise_seed"] == spec.seed
    assert graph["3"]["inputs"]["sigmas"] == ["22", 0]
    assert graph["22"]["inputs"] == {"model": ["4", 0], "steps": 4, "denoise": 1.0}
    assert graph["3"]["inputs"]["sampler"] == ["23", 0]
    assert graph["23"]["inputs"]["sampler_name"] == "euler"
    assert build_workflow(spec, "other.safetensors")["3"]["inputs"]["scheduler"] == "simple"
    spec.scheduler = "simple"
    assert build_workflow(spec, checkpoint)["3"]["class_type"] == "KSampler"

_spec = importlib.util.spec_from_file_location("fake_comfyui", ROOT / "scripts" / "fake_comfyui.py")
fake_comfyui = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fake_comfyui)


@pytest.fixture(autouse=True)
def no_operator_image_settings(monkeypatch):
    """A shell's image settings must not reach a test; tests set their own."""
    for name in ("DAVE_COMFY_URL", "DAVE_COMFY_ALLOW_REMOTE", "DAVE_IMAGE_ENHANCE_MODEL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def fake_comfy():
    fake = fake_comfyui.FakeComfy().start()
    yield fake
    fake.stop()


@pytest.fixture
def image_router(router_factory, monkeypatch, fake_comfy):
    monkeypatch.setenv("DAVE_COMFY_URL", fake_comfy.url)
    monkeypatch.delenv("DAVE_IMAGE_DIR", raising=False)
    monkeypatch.delenv("DAVE_IMAGE_RETENTION_DAYS", raising=False)
    router, client, data_dir = router_factory()
    return router, client, data_dir, fake_comfy


# -- routes: auth and bounds -------------------------------------------------------


def test_image_routes_require_authentication(router_factory):
    _router, client, _data_dir = router_factory()
    assert client.get("/image/status").status_code == 401
    assert client.post("/image/generate", json={"prompt": "test"}).status_code == 401
    assert client.get("/image/library").status_code == 401
    assert client.delete("/image/img-20261117T000000Z-00000000").status_code == 401
    assert client.post("/image/purge", json={"confirm": "DELETE ALL IMAGES"}).status_code == 401
    assert client.post("/image/enhance", json={"prompt": "x"}).status_code == 401


def test_image_generation_rejects_invalid_values(router_factory):
    _router, client, _data_dir = router_factory()
    for body in (
        {"prompt": "x", "width": 4096},
        {"prompt": "x", "width": 770},
        {"prompt": "x", "steps": 100},
        {"prompt": "x", "sampler": "made_up"},
        {"prompt": ""},
    ):
        assert client.post("/image/generate", headers=AUTH, json=body).status_code == 422, body


def test_status_reports_defaults_limits_and_local_storage(image_router):
    _router, client, _data_dir, _fake = image_router
    status = client.get("/image/status", headers=AUTH).json()
    assert status["available"] is True
    assert status["checkpoint"] == "sd_xl_turbo_1.0_fp16.safetensors"
    assert status["defaults"]["prompt_behavior"] == "review"
    assert status["defaults"]["approval_mode"] == "material"
    assert status["limits"]["max_pixels"] == 1024 * 1024
    assert status["storage"] == {"count": 0, "favorites": 0, "retention_days": 90,
                                 "favorites_exempt_from_retention": True, "location": "local-disk"}


def test_status_when_generator_is_down(router_factory, monkeypatch):
    monkeypatch.setenv("DAVE_COMFY_URL", "http://127.0.0.1:9")
    _router, client, _data_dir = router_factory()
    status = client.get("/image/status", headers=AUTH).json()
    # DLQ-66: the status gives the words an image job gets, so a page can say them before a press.
    assert (status["available"], status["reason"]) == (False, "Local image generator is unavailable")
    res = client.post("/image/generate", headers=AUTH, json={"prompt": "x", "width": 256, "height": 256})
    assert res.status_code == 503
    assert res.json()["detail"] == "Local image generator is unavailable"


# -- generator address (DLQ-43) -------------------------------------------------------

OTHER_HOST = "http://192.0.2.10:8188"  # TEST-NET-1 (RFC 5737): kept for examples, never routed
NOT_LOCAL = ("Image generation is off: DAVE_COMFY_URL must be an http address on localhost or a loopback IP, "
             "such as http://127.0.0.1:8188. Set DAVE_COMFY_ALLOW_REMOTE=true to send prompts and images to "
             "another host.")


@pytest.mark.parametrize("address", [
    "http://127.0.0.1:8188", "http://127.0.0.1", "http://127.9.8.7:8188", "https://127.0.0.1:8188",
    "http://localhost:8188", "http://LOCALHOST:8188", "http://[::1]:8188", "http://127.0.0.1:8188/comfy",
])
def test_a_loopback_address_is_told_from_its_text(address):
    assert is_loopback_url(address) is True


@pytest.mark.parametrize("address", [
    OTHER_HOST, "http://198.51.100.7:8188", "http://192.168.0.10:8188", "http://100.64.0.1:8188",
    "http://0.0.0.0:8188", "http://[::]:8188", "http://[2001:db8::1]:8188",
    # A name is never looked up: only the exact name localhost counts.
    "http://comfy.example:8188", "http://gpu-host:8188", "http://localhost.example:8188",
    "http://127.0.0.1.example:8188", "http://render.localhost:8188", "http://localhost.:8188",
    # Other spellings that some systems read as 127.0.0.1: one answer on every Python version.
    "http://127.1:8188", "http://2130706433:8188", "http://0x7f000001:8188", "http://[::ffff:127.0.0.1]:8188",
    # A user part can make two parsers see two hosts.
    "http://127.0.0.1:8188@comfy.example", "http://comfy.example@127.0.0.1:8188", "http://127.0.0.1\\@comfy.example",
    # A port that cannot be read: the progress client would stop on it, and the HTTP client may not.
    "http://127.0.0.1:port", "http://localhost:99999", "http://127.0.0.1:8188\\comfy.example",
    "127.0.0.1:8188", "//127.0.0.1:8188", "ftp://127.0.0.1:8188", "ws://127.0.0.1:8188",
    "http://", "http://:8188", "http://[::1", "", "not an address",
])
def test_any_other_address_is_not_loopback(address):
    assert is_loopback_url(address) is False


@pytest.fixture
def generator_calls(monkeypatch):
    """Every attempt of the image client to reach a generator, stopped before it leaves the process."""
    calls = []

    def stopped(kind, error):
        def attempt(target, *_args, **_kwargs):
            calls.append((kind, target))
            raise error("no generator in this test")
        return attempt

    monkeypatch.setattr(davellm_comfy.requests, "get", stopped("get", requests.ConnectionError))
    monkeypatch.setattr(davellm_comfy.requests, "post", stopped("post", requests.ConnectionError))
    monkeypatch.setattr(davellm_comfy.socket, "create_connection", stopped("socket", OSError))
    return calls


def _generator_log(caplog):
    return [record.getMessage() for record in caplog.records if "DAVE_COMFY" in record.getMessage()]


@pytest.mark.parametrize("override", [None, "", "false", "0", "no"])
def test_a_generator_on_another_host_is_refused_at_start(router_factory, monkeypatch, caplog, generator_calls,
                                                         override):
    monkeypatch.setenv("DAVE_COMFY_URL", OTHER_HOST)
    if override is not None:
        monkeypatch.setenv("DAVE_COMFY_ALLOW_REMOTE", override)
    with caplog.at_level(logging.WARNING, logger="dave_llm"):
        router, client, _data_dir = router_factory()
        status = client.get("/image/status", headers=AUTH).json()
        assert status["available"] is False and status["reason"] == NOT_LOCAL
        assert status["checkpoint"] == "sd_xl_turbo_1.0_fp16.safetensors" and status["storage"]["count"] == 0
        draft = router.IMAGE_STORE.save(fake_comfyui.make_png(256, 256, b"draft"), {
            "stage": "draft", "original_prompt": "x", "structured_prompt": "x", "negative_prompt": "", "seed": 5,
            "settings": {"width": 256, "height": 256, "steps": 4, "cfg": 1.0, "sampler": "euler",
                         "scheduler": "auto", "mode": "txt2img"}})
        body = {"prompt": "x", "width": 256, "height": 256}
        # The refusal comes before any question about the size or an approval, which would lead nowhere.
        too_large, review_first = {**body, "width": 1536, "height": 1536}, {"approval_mode": "always"}
        for path, payload in (("/image/generate", body), ("/image/jobs", body), ("/image/generate", too_large),
                              (f"/image/{draft['id']}/quality", {}), (f"/image/{draft['id']}/quality", review_first)):
            res = client.post(path, headers=AUTH, json=payload)
            assert res.status_code == 503 and res.json()["detail"] == NOT_LOCAL, (path, payload, res.text)
        # Every image job is queued in one place, and that place refuses too.
        with pytest.raises(router.HTTPException) as queued:
            router._submit([ImageSpec(prompt="x", seed=5)], {"stage": "draft"}, False, {}, "draft")
        assert (queued.value.status_code, queued.value.detail) == (503, NOT_LOCAL)
        assert client.get("/image/jobs", headers=AUTH).json()["jobs"] == []  # nothing was queued
        # The saved library needs no generator, and the rest of the router is as it was.
        assert [item["id"] for item in client.get("/image/library", headers=AUTH).json()["images"]] == [draft["id"]]
        assert client.get("/health").status_code == 200
    assert generator_calls == []
    assert router.COMFY_URL == ""  # the refused address is not kept, so no later code can use it
    assert _generator_log(caplog) == [NOT_LOCAL]
    assert not any("192.0.2.10" in record.getMessage() for record in caplog.records)


@pytest.mark.parametrize("override", ["true", "1"])
def test_the_named_override_allows_a_generator_on_another_host(router_factory, monkeypatch, caplog, generator_calls,
                                                               override):
    monkeypatch.setenv("DAVE_COMFY_URL", OTHER_HOST)
    monkeypatch.setenv("DAVE_COMFY_ALLOW_REMOTE", override)
    with caplog.at_level(logging.WARNING, logger="dave_llm"):
        router, client, _data_dir = router_factory()
        status = client.get("/image/status", headers=AUTH).json()
        # It was asked, and nothing answered: the reason is the one a job gets, not the refused address.
        assert (status["available"], status["reason"]) == (False, "Local image generator is unavailable")
        res = client.post("/image/generate", headers=AUTH, json={"prompt": "x", "width": 256, "height": 256})
        assert (res.status_code, res.json()["detail"]) == (503, "Local image generator is unavailable")
    assert router.COMFY_URL == OTHER_HOST
    assert ("get", f"{OTHER_HOST}/system_stats") in generator_calls
    assert ("post", f"{OTHER_HOST}/prompt") in generator_calls
    assert _generator_log(caplog) == [
        "DAVE_COMFY_ALLOW_REMOTE is set and DAVE_COMFY_URL is not a loopback address: prompts, source images "
        "and results leave this machine."]


def test_a_loopback_generator_needs_no_override_and_logs_nothing(router_factory, monkeypatch, caplog, fake_comfy):
    with caplog.at_level(logging.WARNING, logger="dave_llm"):
        router, _client, _data_dir = router_factory()
        assert router.COMFY_URL == "http://127.0.0.1:8188"  # the default
        for override in ("false", "true"):
            monkeypatch.setenv("DAVE_COMFY_URL", fake_comfy.url)
            monkeypatch.setenv("DAVE_COMFY_ALLOW_REMOTE", override)
            router, client, _data_dir = router_factory()
            status = client.get("/image/status", headers=AUTH).json()
            assert router.COMFY_URL == fake_comfy.url
            assert status["available"] is True and "reason" not in status
    assert _generator_log(caplog) == []


# -- generation, provenance and storage ---------------------------------------------


def test_generate_saves_image_and_manifest_on_local_disk(image_router):
    _router, client, data_dir, fake = image_router
    res = client.post("/image/generate", headers=AUTH, json={
        "prompt": "stage lights", "negative_prompt": "text", "width": 512, "height": 768, "seed": 7})
    assert res.status_code == 200
    body = res.json()
    assert body["saved"] is True and body["seed"] == 7 and (body["width"], body["height"]) == (512, 768)
    assert body["image"].startswith("data:image/png;base64,")
    image_id = body["id"]
    files = sorted(p.name for p in (data_dir / "images").iterdir())
    assert files == [f"{image_id}.json", f"{image_id}.png", f"{image_id}.thumb.png"]
    manifest = json.loads((data_dir / "images" / f"{image_id}.json").read_text())
    assert manifest["original_prompt"] == "stage lights"
    assert manifest["structured_prompt"] == "stage lights"
    assert manifest["negative_prompt"] == "text"
    assert manifest["settings"]["width"] == 512 and manifest["settings"]["sampler"] == "euler"
    assert manifest["model"]["checkpoint"] == "sd_xl_turbo_1.0_fp16.safetensors"
    assert manifest["model"]["workflow_version"] == "sdxl-turbo-draft-v3"
    assert manifest["created_utc"].endswith("Z")
    # The graph wrote to ComfyUI's temp output, never its permanent output folder.
    assert fake.graphs[-1]["9"]["class_type"] == "PreviewImage"
    assert fake.graphs[-1]["7"]["inputs"]["text"] == "text"
    file_res = client.get(f"/image/{image_id}/file", headers=AUTH)
    assert file_res.status_code == 200 and file_res.headers["cache-control"] == "no-store"


def test_new_images_carry_the_version_of_their_own_graph(image_router):
    """DLQ-43: the Turbo schedule graph of 2026-11-24 has its own label; the regular graph keeps v2."""
    _router, client, _data_dir, fake = image_router
    body = {"prompt": "stage lights", "width": 256, "height": 256, "seed": 5}
    turbo = client.post("/image/generate", headers=AUTH, json=body).json()
    assert fake.graphs[-1]["3"]["class_type"] == "SamplerCustom"
    assert turbo["manifest"]["model"]["workflow_version"] == "sdxl-turbo-draft-v3"
    regular = client.post("/image/generate", headers=AUTH, json={**body, "scheduler": "simple"}).json()
    assert fake.graphs[-1]["3"]["class_type"] == "KSampler"
    assert regular["manifest"]["model"]["workflow_version"] == "sdxl-turbo-draft-v2"
    for parent, label, sampler in ((turbo, "sdxl-turbo-quality-v3", "SamplerCustom"),
                                   (regular, "sdxl-turbo-quality-v2", "KSampler")):
        res = client.post(f"/image/{parent['id']}/quality", headers=AUTH, json={})
        assert res.status_code == 200, res.text
        assert fake.graphs[-1]["3"]["class_type"] == sampler and "11" in fake.graphs[-1]
        assert res.json()["manifest"]["model"]["workflow_version"] == label


def test_manifests_saved_under_older_versions_still_read(image_router):
    """Nothing checks or rewrites a saved label: the library, the files and a quality pass take it as saved."""
    _router, client, data_dir, fake = image_router
    made = client.post("/image/generate", headers=AUTH, json={
        "prompt": "stage lights", "width": 256, "height": 256, "seed": 11}).json()
    images = data_dir / "images"
    # Saved between 2026-11-24 and DLQ-43: the Turbo schedule graph under the label of the regular one.
    between = json.loads((images / f"{made['id']}.json").read_text())
    between["model"]["workflow_version"] = "sdxl-turbo-draft-v2"
    # Saved by the first image release: its own label, and none of the fields that came later.
    first = {key: value for key, value in between.items()
             if key not in ("library", "source", "variation", "style_preset")}
    first["settings"] = {key: value for key, value in between["settings"].items() if key != "mode"}
    first["settings"]["scheduler"] = "simple"
    first["model"] = {**between["model"], "workflow_version": "sdxl-turbo-draft-v1"}
    first["id"], first["created_utc"] = "img-20261117T120000Z-0a0b0c0d", "2026-11-17T12:00:00Z"
    (images / f"{made['id']}.json").write_text(json.dumps(between, indent=2, sort_keys=True))
    (images / f"{first['id']}.json").write_text(json.dumps(first, indent=2, sort_keys=True))
    (images / f"{first['id']}.png").write_bytes((images / f"{made['id']}.png").read_bytes())
    saved = {path.name: path.read_bytes() for path in images.glob("*.json")}

    listed = client.get("/image/library", headers=AUTH).json()["images"]
    assert {item["id"]: item["model"]["workflow_version"] for item in listed} == {
        made["id"]: "sdxl-turbo-draft-v2", first["id"]: "sdxl-turbo-draft-v1"}
    for image_id, label, sampler, quality_label in (
            (made["id"], "sdxl-turbo-draft-v2", "SamplerCustom", "sdxl-turbo-quality-v3"),
            (first["id"], "sdxl-turbo-draft-v1", "KSampler", "sdxl-turbo-quality-v2")):
        manifest = client.get(f"/image/{image_id}/manifest", headers=AUTH)
        assert manifest.status_code == 200 and manifest.json()["model"]["workflow_version"] == label
        assert client.get(f"/image/{image_id}/file", headers=AUTH).status_code == 200
        assert client.get(f"/image/{image_id}/export", headers=AUTH).status_code == 200
        # A quality pass reruns the draft from its saved settings and carries the label of the graph it ran.
        res = client.post(f"/image/{image_id}/quality", headers=AUTH, json={})
        assert res.status_code == 200, res.text
        assert fake.graphs[-1]["3"]["class_type"] == sampler
        assert res.json()["manifest"]["model"]["workflow_version"] == quality_label
    assert {name: (images / name).read_bytes() for name in saved} == saved  # older manifests are not rewritten


def test_save_false_keeps_nothing(image_router):
    _router, client, data_dir, _fake = image_router
    res = client.post("/image/generate", headers=AUTH, json={"prompt": "x", "width": 256, "height": 256, "save": False})
    assert res.status_code == 200 and res.json()["id"] is None
    assert not (data_dir / "images").exists() or list((data_dir / "images").iterdir()) == []


def test_image_dir_and_retention_are_configurable(router_factory, monkeypatch, fake_comfy, tmp_path):
    custom = tmp_path / "elsewhere"
    monkeypatch.setenv("DAVE_COMFY_URL", fake_comfy.url)
    monkeypatch.setenv("DAVE_IMAGE_DIR", str(custom))
    monkeypatch.setenv("DAVE_IMAGE_RETENTION_DAYS", "7")
    _router, client, _data_dir = router_factory()
    res = client.post("/image/generate", headers=AUTH, json={"prompt": "x", "width": 256, "height": 256})
    assert (custom / f"{res.json()['id']}.png").is_file()
    assert client.get("/image/status", headers=AUTH).json()["storage"]["retention_days"] == 7


def test_delete_purge_and_library(image_router):
    _router, client, data_dir, _fake = image_router
    ids = [client.post("/image/generate", headers=AUTH, json={"prompt": f"p{i}", "width": 256, "height": 256}).json()["id"]
           for i in range(3)]
    assert {i["id"] for i in client.get("/image/library", headers=AUTH).json()["images"]} == set(ids)
    assert client.delete(f"/image/{ids[0]}", headers=AUTH).status_code == 200
    assert client.delete(f"/image/{ids[0]}", headers=AUTH).status_code == 404
    assert client.get(f"/image/{ids[0]}/manifest", headers=AUTH).status_code == 404
    assert client.post("/image/purge", headers=AUTH, json={"confirm": "yes"}).status_code == 400
    assert len(client.get("/image/library", headers=AUTH).json()["images"]) == 2
    purged = client.post("/image/purge", headers=AUTH, json={"confirm": "DELETE ALL IMAGES"})
    assert purged.json() == {"deleted": 2}
    assert list((data_dir / "images").iterdir()) == []


def test_image_ids_cannot_escape_the_store(image_router):
    _router, client, _data_dir, _fake = image_router
    for bad in ("..%2F..%2Fconversations", "img-1", "img-20261117T000000Z-0000000g"):
        assert client.get(f"/image/{bad}/file", headers=AUTH).status_code == 404
        assert client.delete(f"/image/{bad}", headers=AUTH).status_code in (404, 405)


# -- quality pass --------------------------------------------------------------------


def test_quality_pass_reuses_seed_and_links_draft(image_router):
    _router, client, _data_dir, fake = image_router
    draft = client.post("/image/generate", headers=AUTH, json={"prompt": "x", "width": 512, "height": 512, "seed": 99}).json()
    q = client.post(f"/image/{draft['id']}/quality", headers=AUTH, json={})
    assert q.status_code == 200
    body = q.json()
    assert body["seed"] == 99 and (body["width"], body["height"]) == (768, 768)
    assert body["manifest"]["stage"] == "quality" and body["manifest"]["parent_id"] == draft["id"]
    graph = fake.graphs[-1]
    assert graph["3"]["inputs"]["noise_seed"] == graph["11"]["inputs"]["seed"] == 99
    assert graph["11"]["inputs"]["denoise"] == 0.45 and graph["8"]["inputs"]["samples"] == ["11", 0]


def test_quality_pass_over_limit_asks_first(image_router):
    _router, client, _data_dir, fake = image_router
    draft = client.post("/image/generate", headers=AUTH, json={"prompt": "x", "width": 1024, "height": 1024, "seed": 1}).json()
    sent = len(fake.graphs)
    over = client.post(f"/image/{draft['id']}/quality", headers=AUTH, json={"quality": {"scale": 2.0}})
    assert over.status_code == 409 and over.json()["detail"]["code"] == "hardware_limit"
    assert len(fake.graphs) == sent
    ok = client.post(f"/image/{draft['id']}/quality", headers=AUTH, json={"quality": {"scale": 2.0}, "accept_reduction": True})
    assert ok.status_code == 200
    assert ok.json()["width"] * ok.json()["height"] <= 1536 * 1536
    assert ok.json()["manifest"]["reduced_from"] == {"quality_scale": 2.0, "quality_steps": 4}


def test_quality_pass_needs_saved_draft(image_router):
    _router, client, _data_dir, _fake = image_router
    assert client.post("/image/img-20261117T000000Z-00000000/quality", headers=AUTH, json={}).status_code == 404


# -- hardware envelope (7B) ----------------------------------------------------------


def test_over_limit_generation_pauses_until_reduction_is_accepted(image_router):
    _router, client, _data_dir, fake = image_router
    res = client.post("/image/generate", headers=AUTH, json={"prompt": "x", "width": 1536, "height": 1536, "steps": 12})
    assert res.status_code == 409
    detail = res.json()["detail"]
    assert detail["code"] == "hardware_limit" and set(detail["exceeded"]) == {"resolution", "steps"}
    assert detail["proposed"] == {"width": 1024, "height": 1024, "steps": 8}
    assert fake.graphs == []
    ok = client.post("/image/generate", headers=AUTH, json={
        "prompt": "x", "width": 1536, "height": 1536, "steps": 12, "accept_reduction": True})
    assert ok.status_code == 200 and (ok.json()["width"], ok.json()["height"]) == (1024, 1024)
    assert ok.json()["manifest"]["reduced_from"] == {"width": 1536, "height": 1536, "steps": 12}


def test_hardware_fit_keeps_aspect_ratio():
    limits = policy.Limits(1024 * 1024, 8, 1536 * 1536, 8)
    over = policy.hardware_check(width=1920, height=1088, steps=4, limits=limits)
    w, h = over["proposed"]["width"], over["proposed"]["height"]
    assert w * h <= 1024 * 1024 and w % 64 == 0 and h % 64 == 0 and w > h
    assert policy.hardware_check(width=768, height=768, steps=4, limits=limits) is None


# -- review and approval modes (1, 6, and their interactions) --------------------------


@pytest.mark.parametrize("behavior,approval,approved,expected", [
    ("review", "material", False, "review_required"),
    ("review", "material", True, "ok"),
    ("review", "none", False, "review_required"),   # stricter setting wins
    ("auto", "material", False, "review_required"),  # approval policy still applies
    ("auto", "none", False, "ok"),                   # only full opt-out skips review
    ("auto", "always", False, "review_required"),
    ("suggest", "none", True, "suggest_only"),       # suggestions never reach the model
])
def test_mode_matrix_for_material_rewrite(behavior, approval, approved, expected):
    decision = policy.decide(original="a red bicycle", structured="a red bicycle on a beach",
                             prompt_behavior=behavior, approval_mode=approval, approved=approved)
    assert decision.code == expected
    if expected == "suggest_only":
        assert decision.prompt_for_model == "a red bicycle"


@pytest.mark.parametrize("approval,approved,expected", [
    ("material", False, "ok"), ("none", False, "ok"), ("always", False, "review_required"), ("always", True, "ok"),
])
def test_unchanged_prompt(approval, approved, expected):
    for structured in (None, "A red bicycle.", "  a red   bicycle "):
        assert policy.decide(original="a red bicycle", structured=structured,
                             approval_mode=approval, approved=approved).code == expected


def test_material_change_detection_is_conservative():
    assert not policy.is_material_change("A cat", "a cat.")
    assert policy.is_material_change("a cat", "a cat, no text")
    assert policy.is_material_change("a cat", "a kitten")


def test_generate_route_enforces_review(image_router):
    _router, client, _data_dir, fake = image_router
    body = {"prompt": "a red bicycle", "structured_prompt": "a red bicycle, golden hour", "width": 256, "height": 256}
    blocked = client.post("/image/generate", headers=AUTH, json=body)
    assert blocked.status_code == 409 and blocked.json()["detail"]["code"] == "review_required"
    assert fake.graphs == []
    ok = client.post("/image/generate", headers=AUTH, json={**body, "approved": True, "enhanced": True})
    assert ok.status_code == 200
    manifest = ok.json()["manifest"]
    assert manifest["original_prompt"] == "a red bicycle"
    assert manifest["structured_prompt"] == "a red bicycle, golden hour"
    assert manifest["material_change"] is True and manifest["approved"] is True
    assert fake.graphs[-1]["6"]["inputs"]["text"] == "a red bicycle, golden hour"


# -- enhancement (5B) ------------------------------------------------------------------


def test_enhance_uses_local_model_and_never_generates(image_router, monkeypatch):
    router, client, _data_dir, fake = image_router
    monkeypatch.setattr(router, "IMAGE_ENHANCE_MODEL", "llama3:latest")
    router.MODEL_INVENTORY[router.NODE_CONFIGS[0].id] = {"llama3:latest"}

    class Result:
        content = '"A red bicycle leaning on a brick wall, warm evening light"'

    seen = {}

    def fake_chat(url, model, messages, **_kw):
        seen["model"] = model
        seen["messages"] = messages
        return Result()

    monkeypatch.setattr(router, "ollama_chat", fake_chat)
    res = client.post("/image/enhance", headers=AUTH, json={"prompt": "a red bicycle"})
    assert res.status_code == 200
    body = res.json()
    assert body["proposed"] == "A red bicycle leaning on a brick wall, warm evening light"
    assert body["material_change"] is True and body["usable_for_generation"] is True
    assert seen["model"] == "llama3:latest" and "Preserve the subject" in seen["messages"][0]["content"]
    assert fake.graphs == []
    suggest = client.post("/image/enhance", headers=AUTH, json={"prompt": "a red bicycle", "prompt_behavior": "suggest"})
    assert suggest.json()["usable_for_generation"] is False


def test_enhance_model_setting_is_honored(router_factory, monkeypatch, fake_comfy):
    monkeypatch.setenv("DAVE_COMFY_URL", fake_comfy.url)
    monkeypatch.setenv("DAVE_IMAGE_ENHANCE_MODEL", "llama3:latest")
    router, client, _data_dir = router_factory()
    node_id = router.NODE_CONFIGS[0].id

    class Result:
        content = "a red bicycle, golden hour"

    seen = []
    monkeypatch.setattr(router, "ollama_chat", lambda url, model, messages, **_kw: seen.append(model) or Result())
    router.MODEL_INVENTORY[node_id] = {"gpt-oss:20b", "llama3:latest"}
    assert client.post("/image/enhance", headers=AUTH, json={"prompt": "a red bicycle"}).json()["model"] == "llama3:latest"
    assert client.post("/image/enhance", headers=AUTH, json={"prompt": "x", "model": "gpt-oss:20b"}).json()["model"] == "gpt-oss:20b"
    router.MODEL_INVENTORY[node_id] = {"gpt-oss:20b"}
    missing = client.post("/image/enhance", headers=AUTH, json={"prompt": "x"})
    assert missing.status_code == 503 and "llama3:latest" in missing.json()["detail"]
    assert seen == ["llama3:latest", "gpt-oss:20b"]


def test_enhance_with_no_model_set_says_so_and_asks_no_node(image_router, monkeypatch):
    """DLQ-43: with no model named, Enhance took the first installed model by name, whatever its size."""
    router, client, _data_dir, fake = image_router
    no_model = ("Enhance prompt has no model set. Set DAVE_IMAGE_ENHANCE_MODEL to a text model that fits beside "
                "the image generator, then restart the router.")
    node_id = router.NODE_CONFIGS[0].id
    router.MODEL_INVENTORY[node_id] = {"big-model:70b", "llama3:latest"}

    class Result:
        content = "a red bicycle, golden hour"

    asked = []
    monkeypatch.setattr(router, "ollama_chat", lambda url, model, messages, **_kw: asked.append(model) or Result())
    for body in ({"prompt": "a red bicycle"}, {"prompt": "a red bicycle", "node_id": node_id},
                 {"prompt": "a red bicycle", "prompt_behavior": "suggest"}):
        res = client.post("/image/enhance", headers=AUTH, json=body)
        assert res.status_code == 503 and res.json()["detail"] == no_model, (body, res.text)
    router.MODEL_INVENTORY.clear()  # the answer does not depend on what is installed
    res = client.post("/image/enhance", headers=AUTH, json={"prompt": "a red bicycle"})
    assert res.status_code == 503 and res.json()["detail"] == no_model, res.text
    assert asked == [] and fake.graphs == []
    # A model named in the request is a choice, and is used as before.
    router.MODEL_INVENTORY[node_id] = {"big-model:70b", "llama3:latest"}
    named = client.post("/image/enhance", headers=AUTH, json={"prompt": "a red bicycle", "model": "llama3:latest"})
    assert named.status_code == 200 and named.json()["model"] == "llama3:latest" and asked == ["llama3:latest"]


def test_enhance_says_that_no_model_is_set_before_it_looks_at_the_node(image_router, monkeypatch):
    """DLQ-65: a request can be refused for two reasons at once. The setting is named first.

    No model set is a state of the router and holds for every node, so a client learns it whatever node
    it named. A node is looked up only once a model is known, and an unknown one is then refused by name.
    """
    router, client, _data_dir, fake = image_router
    asked = []
    monkeypatch.setattr(router, "ollama_chat", lambda url, model, messages, **_kw: asked.append(model))
    router.MODEL_INVENTORY[router.NODE_CONFIGS[0].id] = {"llama3:latest"}
    unknown_node = {"prompt": "a red bicycle", "node_id": "no-such-node"}

    both = client.post("/image/enhance", headers=AUTH, json=unknown_node)
    assert (both.status_code, both.json()["detail"]) == (503, router.IMAGE_ENHANCE_NO_MODEL), both.text

    # A model named in the request, or in the setting, leaves the node as the one reason.
    named = client.post("/image/enhance", headers=AUTH, json={**unknown_node, "model": "llama3:latest"})
    assert (named.status_code, named.json()["detail"]) == (404, "Node 'no-such-node' not found"), named.text
    monkeypatch.setattr(router, "IMAGE_ENHANCE_MODEL", "llama3:latest")
    setting = client.post("/image/enhance", headers=AUTH, json=unknown_node)
    assert (setting.status_code, setting.json()["detail"]) == (404, "Node 'no-such-node' not found"), setting.text
    assert asked == [] and fake.graphs == []


# -- what is off, said before a press (DLQ-66) ----------------------------------------

NO_ENHANCE_MODEL = ("Enhance prompt has no model set. Set DAVE_IMAGE_ENHANCE_MODEL to a text model that fits beside "
                    "the image generator, then restart the router.")


def test_status_says_whether_enhance_has_a_model(image_router, monkeypatch):
    """A page reads the status when its dialog opens, and can say what is off before a press."""
    router, client, _data_dir, fake = image_router
    asked = []
    monkeypatch.setattr(router, "ollama_chat", lambda url, model, messages, **_kw: asked.append(model))
    status = client.get("/image/status", headers=AUTH).json()
    assert status["available"] is True and "reason" not in status
    assert status["enhance"] == {"model_set": False, "reason": NO_ENHANCE_MODEL}
    # The reason is word for word what a press on Enhance gets.
    press = client.post("/image/enhance", headers=AUTH, json={"prompt": "a red bicycle"})
    assert (press.status_code, press.json()["detail"]) == (503, status["enhance"]["reason"])
    # A model in the setting leaves no reason. The status says that one is set and asks no node.
    monkeypatch.setattr(router, "IMAGE_ENHANCE_MODEL", "llama3:latest")
    assert client.get("/image/status", headers=AUTH).json()["enhance"] == {"model_set": True, "reason": None}
    assert asked == [] and fake.graphs == []


def test_status_reads_the_enhance_model_from_the_setting(router_factory, monkeypatch, fake_comfy):
    monkeypatch.setenv("DAVE_COMFY_URL", fake_comfy.url)
    monkeypatch.setenv("DAVE_IMAGE_ENHANCE_MODEL", "llama3:latest")
    _router, client, _data_dir = router_factory()
    assert client.get("/image/status", headers=AUTH).json()["enhance"] == {"model_set": True, "reason": None}


def test_status_names_both_reasons_when_both_are_off(router_factory, monkeypatch, generator_calls):
    """The state of a router whose generator address is on another host and that has no Enhance model."""
    monkeypatch.setenv("DAVE_COMFY_URL", OTHER_HOST)
    _router, client, _data_dir = router_factory()
    status = client.get("/image/status", headers=AUTH).json()
    assert (status["available"], status["reason"]) == (False, NOT_LOCAL)
    assert status["enhance"] == {"model_set": False, "reason": NO_ENHANCE_MODEL}
    assert generator_calls == []  # reading the status asks the refused address nothing


# -- workflow and store units ---------------------------------------------------------


def test_workflow_shapes():
    draft = build_workflow(ImageSpec(prompt="p", seed=3), "ckpt")
    assert set(draft) == {"3", "4", "5", "6", "7", "8", "9", "20", "21"}
    assert draft["20"]["inputs"]["width"] == 256 and draft["21"]["class_type"] == "PreviewImage"
    quality = build_workflow(ImageSpec(prompt="p", seed=3, quality=QualityPass()), "ckpt")
    assert quality["10"]["inputs"]["width"] == 1152 and quality["11"]["inputs"]["seed"] == 3
    with pytest.raises(ValueError):
        build_workflow(ImageSpec(prompt="p"), "ckpt")


# One label names one graph (DLQ-43). The digest is of the whole graph for a fixed request, so a changed
# node, link or built-in value shows here. Saved manifests carry these labels for the graphs below: a
# graph that changes gets a new label in davellm_comfy.py and a new row, and a row leaves only when its
# graph can no longer be built. The six rows from v2 and v1 match the graphs of 2026-11-17 (3e880f7).
WORKFLOW_PINS = [
    ("sdxl-turbo-draft-v3", "txt2img", "auto", False, "54b266f65ed1962c"),
    ("sdxl-turbo-quality-v3", "txt2img", "auto", True, "3a0d8be50579f433"),
    ("sdxl-turbo-draft-v2", "txt2img", "simple", False, "3fe1dfdbbdb5aa40"),
    ("sdxl-turbo-quality-v2", "txt2img", "simple", True, "1ad43d533724b123"),
    ("sdxl-turbo-img2img-v1", "img2img", "auto", False, "855509a7cfe6bd29"),
    ("sdxl-turbo-img2img-quality-v1", "img2img", "auto", True, "4100c48c1b0752e8"),
    ("sdxl-turbo-inpaint-v1", "inpaint", "auto", False, "3e6fb77dfe5a35d1"),
    ("sdxl-turbo-inpaint-quality-v1", "inpaint", "auto", True, "dc1e19ee3b277757"),
]


def _pinned_spec(mode, scheduler, quality):
    edit = {} if mode == "txt2img" else {"strength": 0.6, "source_image": "source.png [temp]"}
    if mode == "inpaint":
        edit["mask_image"] = "mask.png [temp]"
    return ImageSpec(prompt="a road case", negative_prompt="text", width=768, height=512, steps=4, cfg=1.0,
                     sampler="euler", scheduler=scheduler, seed=7, mode=mode,
                     quality=QualityPass() if quality else None, **edit)


def _graph_digest(graph):
    return hashlib.sha256(json.dumps(graph, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


@pytest.mark.parametrize("label,mode,scheduler,quality,digest", WORKFLOW_PINS)
def test_a_workflow_version_names_one_pinned_graph(label, mode, scheduler, quality, digest):
    spec = _pinned_spec(mode, scheduler, quality)
    assert workflow_version(spec, TURBO_CHECKPOINT) == label
    assert _graph_digest(build_workflow(spec, TURBO_CHECKPOINT)) == digest, (
        f"The graph that {label} names has changed. Saved manifests carry that label for the old graph: give "
        "the changed graph a new label in davellm_comfy.py and pin it here.")
    assert len({row[0] for row in WORKFLOW_PINS}) == len({row[4] for row in WORKFLOW_PINS}) == len(WORKFLOW_PINS)


def test_the_version_follows_the_sampler_for_every_setting():
    for scheduler in SUPPORTED_SCHEDULERS:
        for steps in (1, 4, 10, 11, 50):
            for checkpoint in (TURBO_CHECKPOINT, "other.safetensors"):
                for quality in (False, True):
                    spec = ImageSpec(prompt="p", seed=1, scheduler=scheduler, steps=steps,
                                     quality=QualityPass() if quality else None)
                    turbo = build_workflow(spec, checkpoint)["3"]["class_type"] == "SamplerCustom"
                    assert turbo == (scheduler == "auto" and steps <= 10 and checkpoint == TURBO_CHECKPOINT)
                    expected = f"sdxl-turbo-{'quality' if quality else 'draft'}-{'v3' if turbo else 'v2'}"
                    assert workflow_version(spec, checkpoint) == expected, (scheduler, steps, checkpoint, quality)
    for mode in ("img2img", "inpaint"):  # the editing passes keep the regular sampler whatever the scheduler
        spec = ImageSpec(prompt="p", seed=1, mode=mode, strength=0.5, source_image="s [temp]", mask_image="m [temp]")
        assert build_workflow(spec, TURBO_CHECKPOINT)["3"]["class_type"] == "KSampler"
        assert workflow_version(spec, TURBO_CHECKPOINT) == f"sdxl-turbo-{mode}-v1"


def test_store_retention_and_ids(tmp_path):
    store = ImageStore(tmp_path / "images", retention_days=30)
    now = datetime.now(timezone.utc)
    old = store.save(b"old", {"stage": "draft"}, now=now - timedelta(days=31))
    assert store.list() == []  # saving prunes, and "old" was already past retention
    fresh = store.save(b"new", {"stage": "draft"}, now=now)
    assert [i["id"] for i in store.list()] == [fresh["id"]]
    with pytest.raises(ImageNotFound):
        store.manifest(old["id"])
    with pytest.raises(ImageNotFound):
        store.image_path("../../etc/passwd")
    keep = ImageStore(tmp_path / "keep", retention_days=0)
    keep.save(b"x", {}, now=now - timedelta(days=3650))
    assert keep.prune() == 0 and len(keep.list()) == 1
    assert parse_retention_days(None) == 90 and parse_retention_days("0") == 0
    assert parse_retention_days("junk") == 90 and parse_retention_days("-4") == 0


def test_reproducible_check_script_passes_in_stub_mode(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_image_generation.py"), "--stub", "--out", str(tmp_path)],
        capture_output=True, text=True, timeout=300, cwd=ROOT,
    )
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    report = json.loads((tmp_path / "RESULTS.json").read_text())
    assert report["passed"] == report["total"] >= 20
