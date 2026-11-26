from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from studio.backend.local_ai.routes import build_local_ai_router


def test_release_api_rejects_active_local_task():
    manager = mock.Mock()
    manager.busy = True
    app = FastAPI()
    app.include_router(build_local_ai_router(manager))
    response = TestClient(app).post("/api/local-ai/release")
    assert response.status_code == 409


def test_release_api_reports_released_state_when_idle():
    manager = mock.Mock()
    manager.busy = False
    app = FastAPI()
    app.include_router(build_local_ai_router(manager))
    with mock.patch("studio.backend.local_ai.image_generation.local_image_loaded", return_value=False), mock.patch(
        "studio.backend.local_ai.text_generation.local_text_loaded", return_value=False
    ), mock.patch("studio.backend.local_ai.image_generation.reset_local_image_generator"), mock.patch(
        "studio.backend.local_ai.text_generation.reset_text_generator"
    ):
        response = TestClient(app).post("/api/local-ai/release")
    assert response.status_code == 200
    assert response.json()["status"] == "released"
    assert response.json()["busy"] is False
    assert response.json()["image_was_loaded"] is False
    assert response.json()["text_was_loaded"] is False
