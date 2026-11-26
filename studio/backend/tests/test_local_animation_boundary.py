import os
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from studio.backend.api.routes import build_router


def _app():
    runtime = mock.Mock()
    runtime.model_settings.effective.return_value = {"enabled": False, "use_video": True}
    app = FastAPI()
    app.include_router(build_router(runtime))
    return app


def test_local_video_animation_is_rejected_before_cloud_path(monkeypatch):
    monkeypatch.setenv("CF_AI_MODE", "local")
    app = _app()
    response = TestClient(app).post(
        "/api/animation",
        json={"image": "aW52YWxpZA==", "use_video": True, "action": "walk"},
    )
    assert response.status_code == 409
    assert "未部署 AI 动作视频模型" in response.json()["detail"]


def test_local_video_task_is_rejected_before_queue(monkeypatch):
    monkeypatch.setenv("CF_AI_MODE", "local")
    app = _app()
    response = TestClient(app).post(
        "/api/animation/tasks",
        json={"image": "aW52YWxpZA==", "use_video": True, "action": "idle"},
    )
    assert response.status_code == 409
    assert "未部署 AI 动作视频模型" in response.json()["detail"]


def test_local_action_batch_is_rejected_before_cloud_configuration(monkeypatch):
    monkeypatch.setenv("CF_AI_MODE", "local")
    app = _app()
    response = TestClient(app).post(
        "/api/animation/batch-actions",
        json={"asset_id": "asset-1", "actions": ["idle", "walk"]},
    )
    assert response.status_code == 409
    assert "未部署 AI 动作视频模型" in response.json()["detail"]
