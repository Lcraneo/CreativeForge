"""Offline contract tests for the H16-H26 challenge-one additions."""

import json
import os
import tempfile
import threading
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from studio.backend.api.routes import build_router
from studio.backend.local_ai.config import local_text_model_status
from studio.backend.local_ai.text_generation import LocalTextGenerator


def test_local_text_status_does_not_claim_readiness_without_model(tmp_path, monkeypatch):
    monkeypatch.setenv("CF_LOCAL_AI_TEXT_MODEL_DIR", str(Path(tmp_path) / "text"))
    monkeypatch.delenv("CF_LOCAL_AI_TEXT_MODEL", raising=False)
    status = local_text_model_status()
    assert status["model"] == "qwen2.5-1.5b"
    assert status["ready"] is False
    assert "OpenVINO IR (*.xml)" in status["missing"]


def test_local_text_generator_preserves_explicit_constraints(monkeypatch):
    generator = LocalTextGenerator.__new__(LocalTextGenerator)
    generator.model_dir = Path(tempfile.gettempdir())
    generator.device = "CPU"
    generator.model_name = "qwen3-4b"
    generator._pipeline = mock.Mock()
    generator._lock = threading.Lock()
    generator._pipeline.get_generation_config.return_value = mock.Mock()
    generator._pipeline.generate.return_value = "full-body red mage with staff; do not add armor"
    with mock.patch.object(generator, "_ensure_loaded", return_value=generator._pipeline):
        result = generator.enhance(
            "全身红色法师，手持法杖，不要盔甲",
            {"class": "mage", "weapon": "staff"},
        )
    assert result["cloud_called"] is False
    assert result["provider"] == "local"
    assert result["prompt"] == "全身红色法师，手持法杖，不要盔甲"
    assert result["applied"] is False
    assert result["fallback_reason"]


def test_local_text_generator_returns_english_and_chinese_prompt_versions():
    generator = LocalTextGenerator.__new__(LocalTextGenerator)
    generator.model_dir = Path(tempfile.gettempdir())
    generator.device = "CPU"
    generator.model_name = "qwen2.5-1.5b"
    generator._pipeline = mock.Mock()
    generator._lock = threading.Lock()
    generator._pipeline.get_generation_config.return_value = mock.Mock()
    generator._pipeline.generate.return_value = (
        '{"prompt_en":"full-body red mage holding a staff",'
        '"prompt_zh":"全身红色法师，手持法杖"}'
    )
    with mock.patch.object(generator, "_ensure_loaded", return_value=generator._pipeline):
        result = generator.enhance("红色法师，手持法杖")
    assert result["prompt"] == "红色法师，手持法杖"
    assert result["prompt_en"] == "full-body red mage holding a staff"
    assert result["prompt_zh"] == "全身红色法师，手持法杖"
    assert result["candidate_prompt"] == result["prompt_zh"]
    assert result["applied"] is False


def test_partial_dual_prompt_keeps_complete_chinese_when_english_is_cut_off():
    prompt_en, prompt_zh = LocalTextGenerator._parse_dual_prompt(
        '{"prompt_zh":"全身红色法师，手持法杖，纯白背景","prompt_en":"full-body red mage',
        "红色法师",
    )
    assert prompt_en == ""
    assert prompt_zh == "全身红色法师，手持法杖，纯白背景"


def test_local_text_request_requires_dual_prompt_json_output():
    request = LocalTextGenerator._request("红色法师，手持法杖", {"class": "mage"})
    assert "prompt_en" in request
    assert "prompt_zh" in request
    assert request.index('{"prompt_zh":"简体中文提示词"') < request.index('"prompt_en":"英文提示词"')
    assert "不超过60个汉字" in request
    assert "只输出 JSON" in request


def test_local_text_chat_system_requires_dual_prompt_json_output(monkeypatch):
    generator = LocalTextGenerator.__new__(LocalTextGenerator)
    generator.model_dir = Path(tempfile.gettempdir())
    generator.device = "CPU"
    generator.model_name = "qwen3-4b"
    generator._pipeline = mock.Mock()
    generator._lock = threading.Lock()
    generator._pipeline.get_generation_config.return_value = mock.Mock()
    generator._pipeline.generate.return_value = '{"prompt_en":"red mage","prompt_zh":"红色法师"}'
    tokenizer = generator._pipeline.get_tokenizer.return_value
    tokenizer.apply_chat_template.side_effect = lambda messages, add_generation_prompt: messages[0]["content"]
    with mock.patch.object(generator, "_ensure_loaded", return_value=generator._pipeline):
        generator.enhance("red mage with a staff")
    system = tokenizer.apply_chat_template.call_args.args[0][0]["content"]
    assert "prompt_en" in system
    assert "prompt_zh" in system
    assert system.index("prompt_zh") < system.index("prompt_en")
    assert "省略 prompt_en" in system
    assert "JSON" in system


def test_local_prompt_route_uses_local_generator_without_cloud(monkeypatch):
    monkeypatch.setenv("CF_AI_MODE", "local")
    app = FastAPI()
    runtime = mock.Mock()
    app.include_router(build_router(runtime))
    with mock.patch(
        "studio.backend.local_ai.text_generation.get_text_generator"
    ) as factory:
        factory.return_value.enhance.return_value = {
            "prompt": "red mage with staff",
            "model": "qwen3-4b-openvino",
            "provider": "local",
            "cloud_called": False,
        }
        response = TestClient(app).post(
            "/api/prompt/enhance", json={"goal": "红色法师，法杖"}
        )
    assert response.status_code == 200
    assert response.json()["cloud_called"] is False


def test_godot_package_contains_loadable_project_fragment(tmp_path):
    from studio.backend.export_service.character_package import export_character_package

    asset = {
        "id": "asset_h16",
        "name": "Local Hero",
        "type": "character",
        "image": {"file": "missing.png"},
        "character": {},
    }
    with mock.patch(
        "gimport.exporter.one_click_export.OneClickExporter.export",
        return_value={
            "result": {
                "manifest": {"asset_id": "asset_h16"},
                "animation": {"animation": {"name": "idle", "loop": True}},
                "prefab": {"prefab": {}},
                "atlas": {"atlas": {"frames": ["idle"]}},
                "validation": {"status": "success", "score": 1},
            }
        },
    ):
        result = export_character_package(asset, [], str(tmp_path), engine="godot")
    import zipfile

    with zipfile.ZipFile(Path(tmp_path) / result["package"]) as bundle:
        assert "godot/project.godot" in bundle.namelist()
        assert "godot/scenes/asset_h16.tscn" in bundle.namelist()
        manifest = json.loads(bundle.read("manifest.json"))
    assert manifest["godot_validation"]["loadable_fragment"] is True
