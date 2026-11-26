from contextlib import nullcontext
from unittest.mock import Mock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.generation.external import (
    LocalPromptTranslationError, build_image_prompt, build_local_character_image_prompt, build_local_english_prompt,
    confirmed_image_prompt,
)
from studio.backend.agent_runtime.runtime import AgentRuntime
from studio.backend.api.routes import build_router
from studio.backend.asset_service.service import AssetStore

PARKOUR = "一个年轻的未来科技跑酷少年，短夹克、护目镜、轻便战术背包、运动鞋，红蓝色科技服，轮廓清晰，身体微微前倾，一只脚向前迈出，手臂摆动"
PARKOUR_GIRL = (
    "街头未来感跑酷少女，高马尾，利落短款机能外套，宽松束脚工装裤，防滑高帮跑鞋，"
    "手腕护具，脖子挂着半透明护目镜，斜挎小型机能包，动态向前冲刺跑酷姿势，"
    "重心前倾，手臂自然摆动，并导入Unity"
)


@pytest.mark.parametrize("mode", ["local", "hybrid", "cloud"])
def test_generation_never_runs_text_enhancement_even_when_model_is_ready(monkeypatch, mode):
    monkeypatch.setenv("CF_AI_MODE", mode)
    runtime = AgentRuntime.__new__(AgentRuntime)
    runtime.tasks = Mock(); runtime.assets = AssetStore(); runtime._record = Mock()
    runtime._supervisor = Mock()
    runtime._supervisor.run.return_value = {"asset": {"id": "test"}, "supervisor": {"status": "NOT_EVALUATED"}}
    runtime._call_external = Mock(return_value=(None, None, None))
    with patch("studio.backend.local_ai.config.local_text_model_status", return_value={"ready": True}), \
         patch("studio.backend.local_ai.text_generation.get_text_generator") as generator:
        runtime._run("task", PARKOUR, {})
    generator.assert_not_called()
    assert runtime._call_external.call_args.args[1] == PARKOUR
    assert not any("ENHANCE" in call.args[1]["type"] for call in runtime.tasks.append_event.call_args_list)


def test_literal_parkour_prompt_keeps_clothes_pose_and_identity_in_front():
    english = build_local_english_prompt(PARKOUR + "，并导入Unity")
    for expected in ("parkour runner", "short jacket", "goggles", "tactical backpack", "sneakers", "red and blue", "leaning slightly forward", "one foot stepping forward", "swinging arms"):
        assert expected in english
    prompt = build_image_prompt(PARKOUR, enhanced_prompt=english, compact=True)
    assert "parkour runner" in " ".join(prompt.split()[:9])
    assert "red and blue" in prompt and "swinging arms" in prompt
    assert not any(word in prompt for word in ("gun", "soldier", "warrior", "Unity"))


def test_untranslated_description_cannot_be_replaced_by_generic_character():
    with pytest.raises(LocalPromptTranslationError, match="保留原文"):
        build_local_english_prompt("一个琉璃翼机械茶壶守夜者")
    assert "white long dress" in build_local_english_prompt("白色长裙少女")
    assert "white hair" not in build_local_english_prompt("白色长裙少女")


def test_parkour_girl_preserves_appearance_and_pose_in_compact_image_prompt():
    english = build_local_english_prompt(PARKOUR_GIRL)
    prompt = build_image_prompt(PARKOUR_GIRL, enhanced_prompt=english, compact=True)
    for phrase in (
        "futuristic street-style parkour girl", "high ponytail", "cropped techwear jacket",
        "loose cuffed cargo pants", "grippy high-top running shoes", "wrist guards",
        "translucent goggles around neck", "small crossbody utility bag",
        "dynamic forward sprint", "forward-leaning", "natural arm swing",
    ):
        assert phrase in prompt
    assert "Unity" not in prompt


@pytest.mark.parametrize("goal, phrases", [
    ("低马尾的年轻女子，米白色针织开衫，浅绿色收口工装裤，半透明风镜挂在颈间，不拿武器",
     ("low ponytail", "off-white knit cardigan", "light green cuffed cargo pants",
      "translucent goggles around neck", "unarmed")),
    ("温和的巡林员，白色斗篷，左手拿灯笼，右手握鹿角法杖，单膝跪地，不戴帽子",
     ("forest ranger", "white cloak", "left hand holding lantern", "right hand holding antler staff",
      "kneeling on one knee", "without a hat")),
])
def test_held_out_descriptions_compose_color_garment_pose_and_negation(goal, phrases):
    english = build_local_english_prompt(goal)
    for phrase in phrases:
        assert phrase in english
    assert "white hair" not in english


def test_prompt_budget_keeps_pose_before_optional_lighting():
    lighting = "soft rim light " + "over a richly decorated studio set " * 11
    english = f"female courier, {lighting}, navy jacket, kneeling on one knee"
    count = lambda text: len(text.split())
    prompt, omitted = build_local_character_image_prompt(english, count_tokens=count)
    assert omitted == [lighting.strip()]
    assert prompt.startswith("female courier")
    assert "navy jacket" in prompt and "kneeling on one knee" in prompt
    assert count(prompt) <= 75


@pytest.mark.parametrize("goal", [
    "生成一个像素RPG火焰法师Boss，带攻击动画，并导入Unity",
    "创建一个像素风RPG火焰法师角色，包含待机、攻击动画，并导入Cocos项目",
    "生成一把像素火焰剑道具，导入Unity",
    "做一个像素洞穴Boss，带攻击动画，导入Unity",
])
def test_existing_workspace_examples_remain_supported_without_a_text_model(goal):
    english = build_local_english_prompt(goal)
    assert english and not any("\u4e00" <= ch <= "\u9fff" for ch in english)


@pytest.mark.parametrize("confirmed,chinese", [(False, PARKOUR), (True, "持枪战士")])
def test_candidate_consent_is_bound_to_current_text(confirmed, chinese):
    assert confirmed_image_prompt(PARKOUR, {"_prompt_confirmed": confirmed,
        "_prompt_zh": chinese, "_prompt_en": "a young runner in run-and-gun game"}) is None


def local_runtime():
    runtime = AgentRuntime.__new__(AgentRuntime); runtime.tasks = Mock(); runtime.model_settings = Mock()
    runtime.model_settings.effective.return_value = {"use_image": True, "model": "sdxl", "image_backend": "local"}
    return runtime


def test_task_api_checks_unknown_terms_before_creating_task(monkeypatch):
    monkeypatch.setenv("CF_AI_MODE", "hybrid")
    runtime = local_runtime()
    runtime.start_task = Mock(return_value="T0001")
    app = FastAPI()
    app.include_router(build_router(runtime))
    with patch("studio.backend.agent_runtime.runtime._local_image_statuses",
               return_value=({}, {"ready": True}, {})):
        response = TestClient(app).post("/api/tasks", json={"goal": "女法师，琉璃翼"})
    assert response.status_code == 422
    assert response.json()["detail"]["untranslated"] == ["琉璃翼"]
    runtime.start_task.assert_not_called()


def test_task_api_requires_the_exact_compact_preview_before_starting():
    runtime = Mock()
    runtime.check_character_prompt.return_value = (["soft rim light"], "female courier, solo full-body")
    runtime.start_task.return_value = "T0001"
    app = FastAPI()
    app.include_router(build_router(runtime))
    client = TestClient(app)
    goal = "信使，柔和轮廓光"
    blocked = client.post("/api/tasks", json={"goal": goal, "overrides": {"_compacted_prompt": "stale"}})
    assert blocked.status_code == 422
    runtime.start_task.assert_not_called()
    preview = blocked.json()["detail"]["preview"]
    accepted = client.post("/api/tasks", json={"goal": goal, "overrides": {"_compacted_prompt": preview}})
    assert accepted.status_code == 202
    runtime.start_task.assert_called_once()


@pytest.mark.parametrize("applied", [False, True])
def test_unapproved_english_candidate_never_reaches_image_model(monkeypatch, applied):
    monkeypatch.setenv("CF_AI_MODE", "hybrid")
    runtime = local_runtime(); generator = Mock(); manager = Mock()
    manager.local_task.return_value = nullcontext()
    generator.generate.return_value = {"file": "fake.png"}
    with patch("studio.backend.local_ai.config.local_image_model_status", return_value={"ready": True}), \
         patch("studio.backend.local_ai.config.local_torch_image_model_status", return_value={"ready": False}), \
         patch("studio.backend.local_ai.image_generation.get_local_image_generator", return_value=generator), \
         patch("studio.backend.local_ai.get_manager", return_value=manager):
        _, image, error = runtime._call_external("task", PARKOUR, {}, {}, {
            "applied": applied, "prompt_en": "young futuristic runner in run-and-gun game"})
    assert error is None
    prompt = generator.generate.call_args.args[0]
    assert "parkour runner" in prompt and "gun" not in prompt
    assert image["user_prompt"] == PARKOUR and image["prompt_mode"] == "literal"


def test_unknown_local_input_stops_before_requesting_any_image(monkeypatch):
    monkeypatch.setenv("CF_AI_MODE", "hybrid")
    runtime = local_runtime()
    with patch("studio.backend.local_ai.config.local_image_model_status", return_value={"ready": True}), \
         patch("studio.backend.local_ai.config.local_torch_image_model_status", return_value={"ready": False}), \
         patch("studio.backend.local_ai.image_generation.get_local_image_generator") as generator:
        _, image, error = runtime._call_external("task", "琉璃翼机械茶壶守夜者", {})
    assert image is None and error["kind"] == "prompt-translation"
    generator.assert_not_called()


def test_translation_failure_cannot_degrade_into_unrelated_placeholder():
    runtime = AgentRuntime.__new__(AgentRuntime)
    runtime.tasks = Mock(); runtime._record = Mock(); runtime._supervisor = Mock()
    runtime.model_settings = Mock()
    runtime.model_settings.effective.return_value = {"image_fallback_policy": "degrade"}
    runtime._call_external = Mock(return_value=(None, None, {
        "kind": "prompt-translation", "detail": "无法完整保留原始描述"}))
    runtime._run("task", "琉璃翼机械茶壶守夜者", {})
    runtime.tasks.fail.assert_called_once()
    runtime._supervisor.run.assert_not_called()
