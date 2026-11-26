import os
import tempfile
from unittest import mock

import pytest

from studio.backend.agent_runtime.runtime import AgentRuntime
from studio.backend.model_service.service import ImageProvider


@pytest.fixture(autouse=True)
def _disable_torch_image_model(monkeypatch):
    monkeypatch.setattr(
        "studio.backend.local_ai.config.local_torch_image_model_status",
        lambda: {"ready": False},
    )


class _Settings:
    def __init__(self, data):
        self.data = data

    def effective(self):
        return dict(self.data)


def test_local_mode_without_t2i_service_fails_instead_of_using_procedural_asset():
    runtime = AgentRuntime.__new__(AgentRuntime)
    runtime.model_settings = _Settings({"enabled": False})
    runtime.tasks = mock.Mock()

    with tempfile.TemporaryDirectory() as model_dir, mock.patch.dict(
        os.environ,
        {"CF_AI_MODE": "local", "CF_LOCAL_AI_IMAGE_MODEL_DIR": model_dir},
        clear=True,
    ):
        _, image, error = runtime._call_external("T1", "生成一个法师", {}, {})

    assert image is None
    assert error["kind"] == "configuration"
    assert "本地 SDXL-Turbo 模型未就绪" in error["detail"]
    runtime.tasks.append_event.assert_called_once()


def test_local_openai_compatible_provider_can_run_without_api_key():
    settings = {
        "provider": "local",
        "base_url": "http://127.0.0.1:8188/v1",
        "model": "sdxl",
        "api_key": "",
    }
    # The local sentinel must reach the request loop; an empty list would
    # silently skip the local service before the HTTP call.
    from studio.backend.model_service.service import _keys_for

    assert _keys_for(settings) == [""]
