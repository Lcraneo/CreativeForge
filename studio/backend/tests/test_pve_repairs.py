import io
from unittest.mock import Mock, patch

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from agent.generation.external import build_image_prompt, build_local_english_prompt
from artgen.riganim import animate_sprite
from studio.backend.api.pve_routes import build_pve_router
from studio.backend.local_ai.segmentation import segment_bytes
from studio.backend.pve_service.service import PveEnemyService, PveEnemyStore


def png(image):
    out = io.BytesIO(); image.save(out, "PNG"); return out.getvalue()


@pytest.mark.parametrize("dimensions", [(80, 180), (200, 100)])
@pytest.mark.parametrize("action", ["idle", "walk", "run", "attack"])
def test_opaque_non_square_enemy_has_no_white_rectangle_after_sprite_transform(dimensions, action):
    image = Image.new("RGB", dimensions, "white")
    w, h = dimensions
    ImageDraw.Draw(image).ellipse((w * .3, h * .1, w * .7, h * .9), fill="#152a57")
    frames, _ = animate_sprite(png(image), action, 4, 128)
    for width, height, raw in frames:
        arr = np.asarray(Image.frombytes("RGBA", (width, height), bytes(raw)))
        assert (arr[:, :, 3] > 200).sum() > 100
        white = (arr[:, :, :3].min(2) > 235) & (arr[:, :, 3] > 100)
        assert int(white.sum()) < 20, "Source white rectangle survived the cutout"


def test_segmentation_mask_uses_same_contain_coordinates_as_source_image():
    image = Image.new("RGB", (80, 160), "white")
    raw = np.zeros((1, 1, 320, 320), np.float32)
    raw[:, :, 32:288, 80:240] = 1
    compiled = lambda _: {"out": raw}
    mask = segment_bytes(compiled, None, "out", png(image), 256)
    arr = np.asarray(mask)
    ys, xs = np.where(arr > 128)
    assert 90 <= xs.min() <= 100 and 155 <= xs.max() <= 165
    assert arr[:, :60].max() == 0 and arr[:, 196:].max() == 0


def test_slime_shape_is_preserved_without_humanoid_framing_or_unrelated_traits():
    goal = "圆润半透明淡蓝史莱姆，简单球形身体，两个小圆眼睛"
    overrides = {"_pve_enemy": True, "_enemy_original_prompt": goal}
    english = build_local_english_prompt(goal, overrides)
    prompt = build_image_prompt(goal, overrides, english, compact=True)
    assert "slime" in " ".join(prompt.split()[:10])
    for required in ("spherical jelly body", "translucent", "pale blue", "two tiny black dot eyes"):
        assert required in prompt
    for forbidden in ("both feet", "one neck", "standing", "hair", "mage"):
        assert forbidden not in prompt
    cloud = build_image_prompt(goal, overrides)
    assert goal in cloud and "双脚" not in cloud and "单人全身" not in cloud


def test_untranslatable_enemy_does_not_silently_turn_into_generic_human():
    with pytest.raises(ValueError):
        build_local_english_prompt("无法理解的自定义神秘生物形态", {"_pve_enemy": True})


@pytest.mark.parametrize("role", ["minion", "boss"])
@pytest.mark.parametrize("backend", ["local", "cloud"])
def test_enemy_backend_choice_is_forwarded_and_saved_per_job(tmp_path, role, backend):
    runtime = Mock()
    runtime.model_settings.effective.return_value = {"image_backend": "auto"}
    service = PveEnemyService(runtime, store=PveEnemyStore(str(tmp_path / "enemies.json")))
    app = FastAPI(); app.include_router(build_pve_router(service))
    with patch("studio.backend.agent_runtime.runtime.image_backend_status", return_value={"image_backend_effective": backend}), \
         patch("studio.backend.pve_service.service.threading.Thread"):
        response = TestClient(app).post("/api/pve/enemies/generate", json={
            "prompt": "球形史莱姆", "role": role, "image_backend": backend})
    assert response.status_code == 202
    record = service.store.get(response.json()["id"])
    assert record["image_backend"] == backend
    runtime.model_settings.effective.assert_called_once()
    assert runtime.model_settings.effective()["image_backend"] == "auto"


def test_invalid_or_unavailable_backend_is_not_silently_replaced(tmp_path):
    runtime = Mock(); runtime.model_settings.effective.return_value = {}
    service = PveEnemyService(runtime, store=PveEnemyStore(str(tmp_path / "enemies.json")))
    app = FastAPI(); app.include_router(build_pve_router(service)); client = TestClient(app)
    assert client.post("/api/pve/enemies/generate", json={"prompt": "史莱姆", "image_backend": "other"}).status_code == 422
    with patch("studio.backend.agent_runtime.runtime.image_backend_status", return_value={"image_backend_reason": "所选本地模型不可用"}):
        assert client.post("/api/pve/enemies/generate", json={"prompt": "史莱姆", "image_backend": "local"}).status_code == 409
    assert service.store.list() == []


def test_pve_asset_can_be_restored_by_embedded_asset_id_from_history(tmp_path):
    runtime = Mock(); runtime.assets.get.return_value = None; runtime.history.get.return_value = None
    runtime.history.list.return_value = [{"id": "T42", "asset": {"id": "ast42", "image": {"file": "enemy.png"}}}]
    service = PveEnemyService(runtime, store=PveEnemyStore(str(tmp_path / "enemies.json")))
    assert service._load_asset("ast42")["image"]["file"] == "enemy.png"


def test_per_enemy_cloud_choice_overrides_global_local_without_mutating_settings():
    from studio.backend.agent_runtime.runtime import AgentRuntime
    runtime = AgentRuntime.__new__(AgentRuntime); runtime.tasks = Mock(); runtime.model_settings = Mock()
    settings = {"enabled": True, "api_key": "test", "provider": "dashscope", "use_image": True,
                "model": "qwen-image", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "image_backend": "local"}
    runtime.model_settings.effective.return_value = settings
    with patch("studio.backend.agent_runtime.runtime.image_backend_status", return_value={"image_backend_effective": "cloud"}), \
         patch("studio.backend.agent_runtime.runtime.ImageProvider") as provider:
        provider.return_value.generate.return_value = {"file": "sample.png", "model": "qwen-image"}
        _, image, error = runtime._call_external("T1", "圆形史莱姆", {
            "_pve_enemy": True, "_image_backend": "cloud"}, {"style": "pixel"})
    assert error is None and image["image_backend"] == "cloud"
    assert provider.call_args.args[0]["image_backend"] == "cloud"
    assert settings["image_backend"] == "local"


def test_local_enemy_generation_uses_cuda_square_canvas_despite_portrait_defaults():
    from studio.backend.agent_runtime.runtime import AgentRuntime
    runtime = AgentRuntime.__new__(AgentRuntime); runtime.tasks = Mock(); runtime.model_settings = Mock()
    runtime.model_settings.effective.return_value = {"enabled": True, "use_image": True, "model": "cloud", "image_backend": "cloud"}
    with patch("studio.backend.agent_runtime.runtime.image_backend_status", return_value={"image_backend_effective": "local"}), \
         patch("studio.backend.local_ai.config.local_torch_image_model_status", return_value={"ready": True, "model": "sdxl-turbo"}), \
         patch("studio.backend.local_ai.get_manager") as manager, \
         patch("studio.backend.local_ai.torch_image_generation.get_torch_image_generator") as generator:
        manager.return_value.local_task.return_value.__enter__ = Mock()
        manager.return_value.local_task.return_value.__exit__ = Mock(return_value=False)
        generator.return_value.generate.return_value = {"file": "sample.png", "model": "sdxl"}
        _, image, error = runtime._call_external("T2", "球形史莱姆", {
            "_pve_enemy": True, "_enemy_original_prompt": "球形史莱姆", "_image_backend": "local"}, {"style": "pixel"})
    assert error is None and image["image_backend"] == "local"
    assert generator.return_value.generate.call_args.kwargs["height"] == 512
