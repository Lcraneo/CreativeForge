from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from studio.backend.api.routes import _TASK_IDEMPOTENCY, build_router


def test_role_task_idempotency_reuses_running_task():
    _TASK_IDEMPOTENCY._entries.clear()
    runtime = mock.Mock()
    runtime.check_character_prompt.return_value = ([], None)
    runtime.start_task.return_value = "T0001"
    runtime.tasks.get.return_value = {"task_id": "T0001", "status": "running"}
    app = FastAPI()
    app.include_router(build_router(runtime))
    client = TestClient(app)
    headers = {"Idempotency-Key": "role-submit-1"}
    first = client.post("/api/tasks", json={"goal": "本地火焰法师"}, headers=headers)
    second = client.post("/api/tasks", json={"goal": "本地火焰法师"}, headers=headers)
    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["task_id"] == second.json()["task_id"] == "T0001"
    runtime.start_task.assert_called_once()


def test_role_task_idempotency_allows_retry_after_terminal_state():
    _TASK_IDEMPOTENCY._entries.clear()
    runtime = mock.Mock()
    runtime.check_character_prompt.return_value = ([], None)
    runtime.start_task.side_effect = ["T0001", "T0002"]
    runtime.tasks.get.side_effect = [
        {"task_id": "T0001", "status": "failed"},
        {"task_id": "T0002", "status": "running"},
    ]
    app = FastAPI()
    app.include_router(build_router(runtime))
    client = TestClient(app)
    headers = {"Idempotency-Key": "role-submit-2"}
    first = client.post("/api/tasks", json={"goal": "本地法师"}, headers=headers)
    second = client.post("/api/tasks", json={"goal": "本地法师"}, headers=headers)
    assert first.json()["task_id"] == "T0001"
    assert second.json()["task_id"] == "T0002"
    assert runtime.start_task.call_count == 2
