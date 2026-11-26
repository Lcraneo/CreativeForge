import copy
import io
import json
from unittest.mock import Mock, patch

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from agent.monitor.quality_gate import QualityGate
from core.evidence import check_image, check_frames
from studio.backend.asset_contract import adapt_asset, source_revision
from studio.backend.asset_service.service import TaskStore, AssetStore
from studio.backend.api.routes import build_router
from studio.backend.history_service.service import HistoryStore
from studio.backend.model_service import usage


def image_bytes(color):
    image = Image.new("RGBA", (32, 48), "white")
    ImageDraw.Draw(image).rectangle((8, 8, 24, 42), fill=color)
    output = io.BytesIO(); image.save(output, "PNG"); return output.getvalue()


def test_measured_input_and_legacy_scores_are_distinguished(tmp_path):
    original = {"id": "a", "quality": {"pixel": {"overall": .99, "status": "PASS"}}}
    before = copy.deepcopy(original); adapted = adapt_asset(original)
    assert original == before
    assert adapted["quality"]["pixel"]["status"] == "NOT_EVALUATED"
    assert QualityGate().check(original)["evaluations"]["pixel"] == "NOT_EVALUATED"
    assert check_image(b"bad")["status"] == "FAIL"
    measured = check_image(image_bytes("blue"))
    assert measured["input_sha256"] and measured["metrics"]["height"] == 48
    assert measured["overall"] is None
    assert check_frames([b"bad", b"bad"])["status"] == "FAIL"


def test_generation_completion_does_not_mean_quality_pass(tmp_path):
    store = TaskStore(str(tmp_path / "tasks.json")); task = store.create("example")
    store.finish(task, {"asset": {"id": "a"}, "supervisor": {"status": "RETRY"}})
    assert store.get(task)["status"] == "succeeded"
    assert store.get(task)["quality_status"] == "RETRY"
    failed = store.create("failure"); store.fail(failed, RuntimeError("no output"))
    assert store.get(failed)["status"] == "failed"


def test_artwork_confirmation_binds_current_content_and_ignores_quality_changes(tmp_path):
    path = tmp_path / "original.png"; path.write_bytes(image_bytes("blue"))
    asset = {"id": "a", "image": {"path": str(path)}}
    revision = source_revision(asset)
    asset["review"] = {"approved": True, "asset_revision": revision}
    asset["quality"] = {"pixel": {"overall": .6}}
    assert source_revision(asset) == revision and not adapt_asset(asset)["review"]["stale"]
    path.write_bytes(image_bytes("red"))
    assert source_revision(asset) != revision and adapt_asset(asset)["review"]["stale"]
    asset["review"] = {"approved": True}
    assert adapt_asset(asset)["review"]["stale"]


def test_review_api_rejects_stale_version_and_limits_confirmation_scope(tmp_path):
    path = tmp_path / "original.png"; path.write_bytes(image_bytes("blue"))
    runtime = Mock(); runtime.assets = AssetStore(); runtime.history = HistoryStore(str(tmp_path / "history.json"))
    asset = {"id": "a", "image": {"path": str(path)}}; runtime.assets.save(asset)
    app = FastAPI(); app.include_router(build_router(runtime)); client = TestClient(app)
    revision = client.get("/api/assets/a").json()["revision_id"]
    response = client.post("/api/assets/review", json={"asset_id": "a", "approved": True, "revision_id": revision})
    assert response.status_code == 200
    assert response.json()["review"]["scope"] == "source_artwork_only"
    assert response.json()["review"]["asset_revision"] == revision
    path.write_bytes(image_bytes("green"))
    assert client.get("/api/assets/a").json()["review"]["stale"]
    assert client.post("/api/assets/review", json={"asset_id": "a", "approved": True, "revision_id": revision}).status_code == 409


def test_attempt_ledger_records_failures_uncertainty_without_credentials(tmp_path):
    with usage.task_context("task-1"):
        with patch.object(httpx, "post", side_effect=httpx.ReadTimeout("unknown")):
            with pytest.raises(httpx.ReadTimeout):
                usage.provider_post("https://model.test/video-generation", headers={"Authorization": "Bearer SECRET"}, json={"model": "wan", "prompt": "PRIVATE"})
        response = httpx.Response(200, json={"output": {"task_id": "remote"}}, request=httpx.Request("POST", "https://model.test"))
        with patch.object(httpx, "post", return_value=response):
            usage.provider_post("https://model.test/video-generation", json={"model": "wan"})
            usage.record_usage("video", "wan")
    data = json.loads(open(usage._LEDGER_PATH, encoding="utf-8").read())
    assert [entry["outcome"] for entry in data] == ["submission_uncertain", "succeeded"]
    assert data[1]["task_id"] == "task-1" and data[1]["provider_request_id"] == "remote"
    assert all(e["actual_cost"] is None and e["billing_status"] == "unknown" for e in data)
    assert "SECRET" not in json.dumps(data) and "PRIVATE" not in json.dumps(data)
    assert usage.usage_summary()["actual_cost_total"] is None


def test_usage_keeps_existing_transport_and_cannot_break_requests_on_storage_failure():
    response = httpx.Response(200, json={"output": {"task_id": "a"}}, request=httpx.Request("POST", "https://model.test"))
    transport = Mock(return_value=response)
    with patch.object(usage, "begin_attempt", side_effect=OSError("disk")), \
         patch.object(httpx, "post", side_effect=AssertionError("must retain TLS fallback")):
        assert usage.provider_post("https://model.test", _transport=transport, json={"model": "test"}) is response
    transport.assert_called_once()


def test_existing_generation_pipeline_reports_real_image_evidence_without_changing_art(tmp_path):
    from agent.capability.capability_registry import run_precon
    path = tmp_path / "source.png"; payload = image_bytes("blue"); path.write_bytes(payload)
    asset = {"id": "a", "source": {"width": 32, "height": 48, "ai_image": {"path": str(path)}}}
    result = run_precon(asset, {})
    assert path.read_bytes() == payload
    assert result["quality"]["pixel"]["method"] == "decoded-image"
    assert result["quality"]["pixel"]["input_sha256"] == check_image(payload)["input_sha256"]


def test_engine_evidence_exposes_source_measurements_without_claiming_runtime_pass():
    from gimport.pipeline.gimport_engine import GImportEngine

    frames = []
    for offset in (0, 2, 4, 2):
        image = Image.new("RGBA", (32, 48))
        ImageDraw.Draw(image).rectangle((8 + offset, 8, 20 + offset, 40), fill="blue")
        output = io.BytesIO(); image.save(output, "PNG")
        frames.append({"image": output.getvalue(), "action": "walk"})
    asset = {"id": "a", "source": {"width": 32, "height": 48},
             "animation": {"frames": frames, "action": "walk", "fps": 12, "loop": True}}
    evidence = GImportEngine().process(asset, "cocos")["validation"]
    assert evidence["status"] == "NOT_EVALUATED"
    assert evidence["engine_status"] == "NOT_EVALUATED"
    assert len(evidence["input_sha256"]) == len(frames)
    assert evidence["metrics"]["checks"] and evidence["metrics"]["source"]["frame_count"] == 4
