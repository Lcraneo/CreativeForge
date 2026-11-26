import os
from pathlib import Path

from studio.backend.local_ai.config import local_image_model_status


def test_local_image_status_reports_missing_model_without_cloud_or_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("CF_LOCAL_AI_IMAGE_MODEL_DIR", str(Path(tmp_path) / "image"))
    monkeypatch.delenv("CF_LOCAL_AI_IMAGE_MODEL", raising=False)

    status = local_image_model_status()

    assert status["model"] == "sdxl-turbo"
    assert status["ready"] is False
    assert status["model_files_ready"] is False
    assert "model_index.json" in status["missing"]
