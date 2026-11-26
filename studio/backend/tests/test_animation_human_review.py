import io
import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from studio.backend.api import routes
from studio.backend.animation_service.facing_guard import VERSION, approved
from studio.backend.animation_service.service import AnimationService, collect_ai_strips
from studio.backend.animation_service.playtest_strip import build_strip


@pytest.fixture
def review_env(tmp_path):
    image = Image.new("RGB", (64, 96), "white")
    ImageDraw.Draw(image).rectangle((24, 6, 44, 85), fill="#563627")
    buffer = io.BytesIO(); image.save(buffer, "PNG")
    frame = tmp_path / "frame.png"; frame.write_bytes(buffer.getvalue())
    image.save(tmp_path / "held.gif")
    image.save(tmp_path / "held_sheet.png")
    meta = {"id": "held", "asset_id": "person", "source": "video",
            "requested_action": "run", "view": "side", "source_facing": "right",
            "created_at": 1, "fps": 12, "frame_urls": ["/api/animation/frame.png"] * 4,
            "human_review_required": True,
            "facing_validation": {"version": VERSION, "passed": False, "error": "疑似转身"}}
    (tmp_path / "held.json").write_text(json.dumps(meta), encoding="utf-8")
    runtime = Mock()
    runtime.assets.get.return_value = {"id": "person"}
    runtime.model_settings.effective.return_value = {"enabled": False}
    app = FastAPI(); app.include_router(routes.build_router(runtime))
    with patch.object(routes, "ANIMATION_DIR", str(tmp_path)), \
         patch("studio.backend.animation_service.service._persist_tasks"), \
         patch.object(AnimationService, "_upload_persisted"), \
         patch("studio.backend.animation_service.playtest_strip.schedule_strip") as schedule:
        yield TestClient(app), AnimationService(str(tmp_path)), tmp_path, schedule


def test_preview_is_available_while_playback_and_export_remain_blocked(review_env):
    client, service, _, _ = review_env
    candidates = service.review_candidates("person", ["run"], {"run": "side"})
    assert candidates[0]["required"] is True
    assert candidates[0]["reason"] == "疑似转身"
    assert client.get(candidates[0]["gif_url"]).status_code == 200
    assert client.get("/api/animation/held.gif").status_code == 409
    assert service.animations_for_asset("person") == []
    assert collect_ai_strips(service.directory, "person", ["run"]) == {}


def test_user_adoption_persists_and_enables_same_frames_then_can_be_revoked(review_env):
    client, service, directory, schedule = review_env
    result = client.post("/api/animation/held/facing-review", json={"approved": True})
    assert result.status_code == 200
    assert result.json()["delivery_approved"] is True
    schedule.assert_called_once()
    saved = json.loads((directory / "held.json").read_text(encoding="utf-8"))
    assert saved["facing_validation"]["passed"] is False  # preserve actual system verdict
    restarted = AnimationService(str(directory))
    assert restarted.existing_ai_actions("person") == {"run"}
    assert restarted.animations_for_asset("person")[0]["id"] == "held"
    assert client.get("/api/animation/held.gif").status_code == 200
    assert build_strip(saved, str(directory), str(directory / "play_cache")) is not None
    result = client.post("/api/animation/held/facing-review", json={"approved": False})
    assert result.json()["delivery_approved"] is False
    assert restarted.existing_ai_actions("person") == set()
    assert client.get("/api/animation/held.gif").status_code == 409
    assert client.get("/api/animation/review/held/gif").status_code == 200


@pytest.mark.parametrize("action", ["idle", "walk", "run", "jump"])
def test_each_action_can_be_previewed_and_a_human_rejection_overrides_auto_pass(review_env, action):
    client, service, directory, _ = review_env
    path = directory / "held.json"; meta = json.loads(path.read_text(encoding="utf-8"))
    meta["requested_action"] = action
    meta["facing_validation"]["passed"] = True
    path.write_text(json.dumps(meta), encoding="utf-8")
    assert len(service.review_candidates("person", [action])) == 1
    assert client.post("/api/animation/held/facing-review", json={"approved": False}).status_code == 200
    assert not approved(json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize("body", [{}, {"approved": "true"}, {"approved": 1}, {"approved": None}])
def test_review_requires_an_explicit_boolean_decision(review_env, body):
    client, _, _, _ = review_env
    assert client.post("/api/animation/held/facing-review", json=body).status_code == 422


def test_missing_frames_or_retired_reference_cannot_be_adopted(review_env):
    client, service, directory, _ = review_env
    path = directory / "held.json"; meta = json.loads(path.read_text(encoding="utf-8"))
    meta["quality_blocked"] = "参考图已更换"
    path.write_text(json.dumps(meta), encoding="utf-8")
    assert service.review_candidates("person", ["run"]) == []
    assert client.post("/api/animation/held/facing-review", json={"approved": True}).status_code == 409
    meta.pop("quality_blocked"); path.write_text(json.dumps(meta), encoding="utf-8")
    (directory / "frame.png").unlink()
    assert client.post("/api/animation/held/facing-review", json={"approved": True}).status_code == 409


def test_review_listing_returns_only_latest_candidate_per_action(review_env):
    _, service, directory, _ = review_env
    meta = json.loads((directory / "held.json").read_text(encoding="utf-8"))
    meta.update(id="newer", created_at=2)
    (directory / "newer.gif").write_bytes((directory / "held.gif").read_bytes())
    (directory / "newer.json").write_text(json.dumps(meta), encoding="utf-8")
    assert [r["animation_id"] for r in service.review_candidates("person", ["run"])] == ["newer"]
