from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from studio.backend.websocket.hub import build_ws_router


def test_stream_end_contains_terminal_task_error():
    runtime = Mock()
    runtime.tasks.get.return_value = {
        "events": [],
        "status": "failed",
        "error": "本地模式未配置文生图服务",
    }
    app = FastAPI()
    app.include_router(build_ws_router(runtime))

    with TestClient(app).websocket_connect("/ws/tasks/T1/stream", headers={"origin": "http://testserver"}) as socket:
        event = socket.receive_json()

    assert event == {
        "type": "STREAM_END",
        "status": "failed",
        "error": "本地模式未配置文生图服务",
    }
