import os
import threading
from contextlib import nullcontext
from unittest import mock

import pytest

from studio.backend.agent_runtime.runtime import AgentRuntime
from studio.backend.local_ai.text_generation import LocalTextGenerator


@pytest.fixture(autouse=True)
def _disable_torch_image_model(monkeypatch):
    """单元测试固定走 OpenVINO/mock 通道，避免真的加载本机 SDXL-Turbo。"""

    monkeypatch.setattr(
        "studio.backend.local_ai.config.local_torch_image_model_status",
        lambda: {"ready": False},
    )


@pytest.mark.parametrize('goal,candidate', [
    ('只要头像，不要全身', 'full body mage'),
    ('法师，不要像素风，要水彩风格', 'mage, pixel art'),
    ('只要静态，不需要待机和攻击动画', 'attack action, static image'),
    ('绿色斗篷，蓝色长发，单人全身', 'blue and green color palette, full body'),
    ('创建法师，导入Godot，不要Unity', 'a mage for Unity'),
])
def test_unverified_local_text_keeps_complete_original(goal, candidate):
    generator = LocalTextGenerator.__new__(LocalTextGenerator)
    generator._lock = threading.Lock()
    generator.device = 'CPU'
    generator.model_name = 'qwen2.5-1.5b'
    pipeline = mock.Mock()
    pipeline.generate.return_value = candidate
    with mock.patch.object(generator, '_ensure_loaded', return_value=pipeline):
        result = generator.enhance(goal)
    assert result['prompt'] == goal
    assert result['applied'] is False
    # A malformed/plain English response remains available to local SDXL but is
    # never exposed as the Chinese candidate.
    assert result['candidate_prompt'] == ''
    assert '中文候选' in result['fallback_reason']
    assert result['prompt_en'] == candidate
    assert result['cloud_called'] is False


def test_unchanged_local_output_is_never_reported_as_applied():
    generator = LocalTextGenerator.__new__(LocalTextGenerator)
    generator._lock = threading.Lock()
    generator.device = 'CPU'
    generator.model_name = 'qwen2.5-1.5b'
    pipeline = mock.Mock()
    pipeline.generate.return_value = '红色法师'
    with mock.patch.object(generator, '_ensure_loaded', return_value=pipeline):
        result = generator.enhance('红色法师')
    assert result['applied'] is False
    assert result['prompt'] == '红色法师'
    assert result['prompt_zh'] == '红色法师'
    assert result['candidate_prompt'] == '红色法师'


def test_configured_cloud_key_does_not_bypass_missing_local_model(tmp_path, monkeypatch):
    monkeypatch.setenv('CF_AI_MODE', 'local')
    monkeypatch.setenv('CF_LOCAL_AI_IMAGE_MODEL_DIR', str(tmp_path))
    monkeypatch.delenv('CF_LOCAL_AI_IMAGE_BASE_URL', raising=False)
    runtime = AgentRuntime.__new__(AgentRuntime)
    runtime.tasks = mock.Mock()
    runtime.model_settings = mock.Mock()
    runtime.model_settings.effective.return_value = {
        'enabled': True, 'provider': 'dashscope',
        'base_url': 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        'model': 'wanx2.1-t2i-turbo', 'api_key': 'test-key', 'use_image': True,
    }
    with mock.patch('studio.backend.model_service.service.ImageProvider.generate') as cloud:
        _, image, error = runtime._call_external('test', '创建法师', {})
    cloud.assert_not_called()
    assert image is None
    assert error['kind'] == 'configuration'


def test_hybrid_uses_installed_local_image_model_without_cloud(monkeypatch):
    monkeypatch.setenv('CF_AI_MODE', 'hybrid')
    runtime = AgentRuntime.__new__(AgentRuntime)
    runtime.tasks = mock.Mock()
    runtime.model_settings = mock.Mock()
    runtime.model_settings.effective.return_value = {'enabled': True, 'provider': 'dashscope',
        'api_key': 'test-key', 'base_url': 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        'model': 'wanx2.1-t2i-turbo', 'use_image': True}
    local = mock.Mock()
    local.generate.return_value = {'file':'local.png','model':'lcm','provider':'local','cloud_called':False}
    manager = mock.Mock()
    manager.local_task.return_value = nullcontext()
    with mock.patch('studio.backend.local_ai.config.local_image_model_status', return_value={'ready':True,'model':'lcm'}), \
         mock.patch('studio.backend.local_ai.image_generation.get_local_image_generator', return_value=local), \
         mock.patch('studio.backend.local_ai.get_manager', return_value=manager), \
         mock.patch('studio.backend.model_service.service.ImageProvider.generate') as cloud:
        _, image, error = runtime._call_external('test', '红色法师', {}, {'style':'pixel'})
    cloud.assert_not_called()
    local.generate.assert_called_once()
    assert image['provider'] == 'local'
    assert error is None


def test_hybrid_segmentation_uses_local_model_before_any_cloud_cache(monkeypatch):
    from studio.backend.animation_service import service
    monkeypatch.setenv('CF_AI_MODE', 'hybrid')
    manager = mock.Mock()
    manager.cutout_mask.return_value = 'local-mask'
    with mock.patch('studio.backend.local_ai.get_manager', return_value=manager), \
         mock.patch('studio.backend.model_service.service.ImageEditProvider') as cloud:
        assert service.ai_segment_subject(b'new-source', 256, {'api_key': 'test'}) == 'local-mask'
    manager.cutout_mask.assert_called_once_with(b'new-source', 256)
    cloud.assert_not_called()


def test_local_mode_motion_enhancement_does_not_call_local_llm(monkeypatch):
    """本地 Qwen 润色动作提示词必然回退原文，却要 CPU 推理数分钟——必须跳过。"""

    from studio.backend.animation_service import service

    monkeypatch.setenv('CF_AI_MODE', 'local')
    generator = mock.Mock()
    with mock.patch(
        'studio.backend.local_ai.text_generation.get_text_generator', return_value=generator
    ):
        assert service.ai_enhance_motion_prompt(
            {'enabled': True, 'api_key': 'k', 'chat_model': 'm', 'video_ai_enhance': True},
            'idle',
            'base prompt',
        ) == 'base prompt'
    generator.enhance.assert_not_called()


def test_hybrid_motion_enhancement_uses_cloud_chat(monkeypatch):
    """hybrid=本地生图+云端视频；动作润色应走云端对话模型（带持久缓存）。"""

    from studio.backend.animation_service import service

    monkeypatch.setenv('CF_AI_MODE', 'hybrid')
    chat = mock.Mock()
    chat.return_value.chat.return_value = {
        'content': 'The character idles with slow breathing cycles, shoulders rising '
                   'gently, hair and cloth swaying slightly, camera locked.'
    }
    with mock.patch.object(service, '_motion_prompt_cache', {}), \
         mock.patch.object(service, '_save_motion_prompt_cache'), \
         mock.patch('studio.backend.model_service.service.ChatProvider', chat):
        result = service.ai_enhance_motion_prompt(
            {'enabled': True, 'api_key': 'k', 'chat_model': 'm', 'video_ai_enhance': True},
            'idle',
            'base prompt',
        )
    assert 'breathing' in result
    chat.assert_called_once()


def test_explicit_new_asset_identity_keeps_seed_reproducible():
    from agent.generation.builder import build_asset
    first = build_asset('静态法师', {'overrides': {'_asset_id': 'first'}})
    second = build_asset('静态法师', {'overrides': {'_asset_id': 'second'}})
    assert first['id'] == first['character']['id'] == 'first'
    assert second['id'] == second['character']['id'] == 'second'
    assert first['source']['seed'] == second['source']['seed']


def test_image_prompt_normalizes_double_buns_and_forces_single_full_body():
    from agent.generation.external import build_image_negative_prompt, build_image_prompt

    prompt = build_image_prompt('双丸子头女法师')
    assert '丸子头发型' in prompt
    assert '只有一颗头' in prompt
    assert '全身' in prompt
    neg = build_image_negative_prompt('blurry')
    assert 'blurry' in neg
    assert 'two heads' in neg
    assert 'duplicate head' in neg

    english = build_image_prompt('a mage with double buns')
    assert 'one head' in english.lower()
    assert 'full-body' in english.lower()

    compact = build_image_prompt('a mage with double buns', compact=True)
    assert compact.lower().startswith('a mage')
    assert 'solo full-body' in compact
    assert 'one head' in compact.lower()
    assert len(compact.split()) < 77


def test_local_english_fallback_rejects_constraint_list_and_keeps_visual_terms():
    from agent.generation.external import (
        build_local_english_prompt,
        is_usable_image_prompt,
    )

    junk = "color=any\ngear=any\naction=run\nview=front\nno style change"
    assert is_usable_image_prompt(junk) is False
    assert is_usable_image_prompt("a young female mage with bun hairstyle, anime illustration") is True

    prompt = build_local_english_prompt('双丸子头女法师', {'style': '2d'})
    assert 'female' in prompt
    assert 'mage' in prompt
    assert 'bun hairstyle' in prompt
    assert 'anime illustration' in prompt
    assert 'two' not in prompt.lower()
    assert 'double' not in prompt.lower()


def test_explicit_cloud_backend_uses_cloud_even_when_local_ready(monkeypatch):
    monkeypatch.setenv('CF_AI_MODE', 'hybrid')
    runtime = AgentRuntime.__new__(AgentRuntime)
    runtime.tasks = mock.Mock()
    runtime.model_settings = mock.Mock()
    runtime.model_settings.effective.return_value = {
        'enabled': True, 'provider': 'dashscope',
        'base_url': 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        'model': 'wanx2.1-t2i-turbo', 'api_key': 'test-key',
        'use_image': True, 'image_backend': 'cloud',
    }
    cloud = mock.Mock()
    cloud.generate.return_value = {
        'file': 'cloud.png', 'url': '/api/generated/cloud.png', 'model': 'wanx',
        'provider': 'cloud', 'cloud_called': True,
    }
    with mock.patch(
        'studio.backend.local_ai.config.local_image_model_status',
        return_value={'ready': True, 'model': 'lcm-dreamshaper-v7'},
    ), mock.patch(
        'studio.backend.local_ai.image_generation.get_local_image_generator'
    ) as local, mock.patch(
        'studio.backend.model_service.service.ImageProvider.generate',
        cloud.generate,
    ):
        _, image, error = runtime._call_external('test', '红色法师', {})
    local.assert_not_called()
    assert error is None
    assert image['provider'] == 'cloud'
    assert image['image_backend'] == 'cloud'


def test_explicit_local_backend_never_calls_cloud(monkeypatch):
    monkeypatch.setenv('CF_AI_MODE', 'hybrid')
    runtime = AgentRuntime.__new__(AgentRuntime)
    runtime.tasks = mock.Mock()
    runtime.model_settings = mock.Mock()
    runtime.model_settings.effective.return_value = {
        'enabled': True, 'provider': 'dashscope',
        'base_url': 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        'model': 'wanx2.1-t2i-turbo', 'api_key': 'test-key',
        'use_image': True, 'image_backend': 'local',
    }
    local = mock.Mock()
    local.generate.return_value = {
        'file': 'local.png', 'model': 'lcm', 'provider': 'local',
        'cloud_called': False,
    }
    manager = mock.Mock()
    manager.local_task.return_value = nullcontext()
    with mock.patch(
        'studio.backend.local_ai.config.local_image_model_status',
        return_value={'ready': True, 'model': 'lcm-dreamshaper-v7'},
    ), mock.patch(
        'studio.backend.local_ai.image_generation.get_local_image_generator',
        return_value=local,
    ), mock.patch(
        'studio.backend.local_ai.get_manager', return_value=manager
    ), mock.patch(
        'studio.backend.model_service.service.ImageProvider.generate'
    ) as cloud:
        _, image, error = runtime._call_external('test', '红色法师', {})
    cloud.assert_not_called()
    local.generate.assert_called_once()
    assert error is None
    assert image['provider'] == 'local'
    assert image['cloud_called'] is False
    assert image['image_backend'] == 'local'


def test_backend_status_reports_effective_channel_and_reason(monkeypatch):
    from studio.backend.agent_runtime.runtime import image_backend_status

    monkeypatch.setenv('CF_AI_MODE', 'hybrid')
    settings = {
        'enabled': True, 'provider': 'dashscope',
        'base_url': 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        'model': 'wanx2.1-t2i-turbo', 'api_key': 'test-key',
        'use_image': True, 'image_backend': 'cloud',
    }
    with mock.patch(
        'studio.backend.local_ai.config.local_image_model_status',
        return_value={'ready': True, 'model': 'lcm-dreamshaper-v7'},
    ), mock.patch(
        'studio.backend.local_ai.config.image_generation_settings',
        return_value={'enabled': False, 'model': None},
    ):
        status = image_backend_status(settings)
    assert status['image_backend_effective'] == 'cloud'
    assert status['cloud_image_ready'] is True
    assert status['local_image_ready'] is True


def test_backend_status_explains_unavailable_explicit_local(monkeypatch):
    from studio.backend.agent_runtime.runtime import image_backend_status

    monkeypatch.setenv('CF_AI_MODE', 'hybrid')
    settings = {'image_backend': 'local'}
    with mock.patch(
        'studio.backend.local_ai.config.local_image_model_status',
        return_value={'ready': False, 'missing': ['OpenVINO IR (*.xml)']},
    ), mock.patch(
        'studio.backend.local_ai.config.image_generation_settings',
        return_value={'enabled': False},
    ):
        status = image_backend_status(settings)
    assert status['image_backend_effective'] is None
    assert '未就绪' in status['image_backend_reason']


def test_video_download_failure_is_not_retried_as_new_generation(monkeypatch):
    from studio.backend.animation_service import service as animation_service
    from studio.backend.model_service.service import VideoDownloadError

    calls = []

    def fake_generate(*args, **kwargs):
        calls.append(1)
        raise VideoDownloadError("video download interrupted")

    monkeypatch.setattr(
        'studio.backend.model_service.service.generate_video', fake_generate
    )
    with pytest.raises(animation_service.VideoGenerationError) as error:
        animation_service.generate_video_with_policy(
            {'api_key': 'k', 'timeout': 60}, 'prompt', b'image', timeout_seconds=10
        )
    assert len(calls) == 1
    assert 'video download interrupted' in str(error.value)


def test_local_backend_prefers_torch_generator_when_ready(monkeypatch):
    monkeypatch.setenv('CF_AI_MODE', 'hybrid')
    monkeypatch.setattr(
        'studio.backend.local_ai.config.local_torch_image_model_status',
        lambda: {'ready': True, 'model': 'sdxl-turbo'},
    )
    runtime = AgentRuntime.__new__(AgentRuntime)
    runtime.tasks = mock.Mock()
    runtime.model_settings = mock.Mock()
    runtime.model_settings.effective.return_value = {
        'enabled': True, 'provider': 'dashscope',
        'base_url': 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        'model': 'wanx2.1-t2i-turbo', 'api_key': 'test-key',
        'use_image': True, 'image_backend': 'local',
    }
    torch_generator = mock.Mock()
    torch_generator.generate.return_value = {
        'file': 'sdxl.png', 'model': 'sdxl-turbo-torch', 'provider': 'local',
        'cloud_called': False, 'device': 'cuda', 'image_engine': 'torch-cuda',
    }
    manager = mock.Mock()
    manager.local_task.return_value = nullcontext()
    with mock.patch(
        'studio.backend.local_ai.config.local_image_model_status',
        return_value={'ready': False},
    ), mock.patch(
        'studio.backend.local_ai.torch_image_generation.get_torch_image_generator',
        return_value=torch_generator,
    ), mock.patch(
        'studio.backend.local_ai.image_generation.get_local_image_generator'
    ) as openvino, mock.patch(
        'studio.backend.local_ai.get_manager', return_value=manager
    ), mock.patch(
        'studio.backend.model_service.service.ImageProvider.generate'
    ) as cloud:
        _, image, error = runtime._call_external('test', '红色法师', {})
    openvino.assert_not_called()
    cloud.assert_not_called()
    torch_generator.generate.assert_called_once()
    assert error is None
    assert image['image_engine'] == 'torch-cuda'
    assert image['provider'] == 'local'


def test_local_image_pipeline_uses_confirmed_english_prompt(monkeypatch):
    monkeypatch.setenv('CF_AI_MODE', 'hybrid')
    runtime = AgentRuntime.__new__(AgentRuntime)
    runtime.tasks = mock.Mock()
    runtime.model_settings = mock.Mock()
    runtime.model_settings.effective.return_value = {
        'enabled': True, 'provider': 'dashscope',
        'base_url': 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        'model': 'wanx2.1-t2i-turbo', 'api_key': 'test-key',
        'use_image': True, 'image_backend': 'local',
    }
    local = mock.Mock()
    local.generate.return_value = {
        'file': 'local.png', 'model': 'lcm', 'provider': 'local',
        'cloud_called': False,
    }
    manager = mock.Mock()
    manager.local_task.return_value = nullcontext()
    overrides = {'_prompt_zh': '红色法师，手持法杖',
                 '_prompt_en': 'full-body red mage holding a staff', '_prompt_confirmed': True}
    with mock.patch(
        'studio.backend.local_ai.config.local_image_model_status',
        return_value={'ready': True, 'model': 'lcm'},
    ), mock.patch(
        'studio.backend.local_ai.image_generation.get_local_image_generator',
        return_value=local,
    ), mock.patch(
        'studio.backend.local_ai.get_manager', return_value=manager,
    ), mock.patch(
        'studio.backend.model_service.service.ImageProvider.generate',
    ) as cloud:
        runtime._call_external('test', '红色法师，手持法杖', overrides, {'style': 'pixel'})
    cloud.assert_not_called()
    generated_prompt = local.generate.call_args.args[0]
    assert 'red mage' in generated_prompt
    assert '全身红色法师' not in generated_prompt
