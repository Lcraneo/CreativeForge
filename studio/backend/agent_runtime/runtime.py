"""Agent Runtime: drives the Multi-Agent Supervisor in background threads
and streams its lifecycle events into the TaskStore for WebSocket fans.

Every finished task is also written to the persistent HistoryStore so past
generations (prompt + character + asset snapshot) survive restarts.

When a third-party image API is configured (and enabled), the runtime asks it
for the character artwork first; any failure transparently falls back to the
built-in deterministic pipeline (``MODEL_FALLBACK`` event).
"""

import logging
import os
import threading
import time

from agent.generation.external import (
    build_image_negative_prompt,
    build_image_prompt,
    build_local_character_image_prompt,
    build_local_english_prompt,
    is_usable_image_prompt,
    confirmed_image_prompt,
    LocalPromptTranslationError,
)
from agent.generation.spec import apply_overrides, parse_prompt
from agents.supervisor.supervisor import SupervisorAgent

logger = logging.getLogger("creativeforge.agent_runtime")
if not logger.handlers:
    # uvicorn 默认日志配置不接管自定义 logger（INFO 会被 lastResort 吞掉），
    # 自带 handler 保证 IP 改写/降级决策/失败原因完整落 stdout 日志
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s :: %(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
from studio.backend.asset_service.service import AssetStore, TaskStore
from studio.backend.history_service.service import DEFAULT_HISTORY_PATH, HistoryStore
from studio.backend.model_service.service import (
    ImageProvider,
    ModelSettingsStore,
)


def _requested_image_settings(settings, overrides):
    backend = (overrides or {}).get("_image_backend")
    if backend in ("local", "cloud"):
        return {**settings, "image_backend": backend}
    return settings


def _local_image_prompt_basis(goal, overrides, enhanced):
    candidate = str((enhanced or {}).get("prompt_en") or "").strip()
    if enhanced and not (overrides or {}).get("_pve_enemy") and is_usable_image_prompt(candidate):
        return candidate, "使用您已确认的英文提示词"
    return build_local_english_prompt(goal, overrides), "按原文进行本地英文适配，未调用提示词增强模型"


def _local_image_statuses():
    try:
        from studio.backend.local_ai.config import (
            image_generation_settings,
            local_image_model_status,
            local_torch_image_model_status,
        )

        return image_generation_settings(), local_image_model_status(), local_torch_image_model_status()
    except Exception:  # local AI configuration must not break cloud mode
        return {}, {}, {}


def image_backend_status(
    settings=None,
    local_image=None,
    native_local_image=None,
    torch_local_image=None,
):
    """解析「本地原画 / 云端原画」的实际可用性与生效后端。

    用户在设置里显式选择 image_backend=local/cloud 时严格按选择执行；
    auto 保持原行为（本地就绪优先）。返回值同时用于生成链路与设置接口，
    确保前端展示的就是后端真正会走的通道。
    """

    settings = settings or {}
    requested = str(settings.get("image_backend") or "auto").strip().lower()
    if requested not in ("auto", "local", "cloud"):
        requested = "auto"

    if (
        local_image is None
        or native_local_image is None
        or torch_local_image is None
    ):
        local_image, native_local_image, torch_local_image = _local_image_statuses()

    ai_mode = (os.environ.get("CF_AI_MODE") or "").strip().lower() or "hybrid"
    torch_ready = bool(torch_local_image.get("ready"))
    local_ready = bool(
        torch_ready or native_local_image.get("ready") or local_image.get("enabled")
    )
    local_engine = (
        "torch-cuda"
        if torch_ready
        else "openvino"
        if native_local_image.get("ready")
        else "local-endpoint"
        if local_image.get("enabled")
        else None
    )
    local_allowed = ai_mode in ("local", "hybrid")
    cloud_configured = bool(
        settings.get("enabled")
        and settings.get("base_url")
        and settings.get("model")
        and (settings.get("api_key") or settings.get("provider") == "local")
    )
    cloud_allowed = ai_mode != "local"

    effective = None
    reason = None
    if requested == "local":
        if not local_allowed:
            reason = "当前运行模式为云端（CF_AI_MODE=cloud），本地原画被禁用"
        elif not local_ready:
            reason = (
                "本地 SDXL-Turbo 模型未就绪：请安装 OpenVINO 模型文件与 openvino-genai"
                "（设置 → 模型设置）"
            )
        else:
            effective = "local"
    elif requested == "cloud":
        if not cloud_allowed:
            reason = "当前运行模式为本地（CF_AI_MODE=local），云端原画被禁用"
        elif not cloud_configured:
            reason = "云端 API 未配置完整：需要 Base URL、模型名与 API Key（设置 → 模型设置）"
        else:
            effective = "cloud"
    else:
        if local_allowed and local_ready:
            effective = "local"
        elif cloud_allowed and cloud_configured:
            effective = "cloud"
        elif ai_mode == "local":
            reason = (
                "本地 SDXL-Turbo 模型未就绪：当前为本地模式，"
                "请安装 OpenVINO 模型文件与 openvino-genai（设置 → 模型设置）"
            )
        else:
            reason = "本地模型与云端 API 都不可用：请安装本地模型或配置云端 API"

    return {
        "image_backend": requested,
        "image_backend_effective": effective,
        "ai_mode": ai_mode,
        "image_backend_reason": reason,
        "local_image_ready": local_ready and local_allowed,
        "cloud_image_ready": cloud_configured and cloud_allowed,
        "local_image_engine": local_engine,
        "local_image_model": (
            torch_local_image.get("model")
            if torch_ready
            else native_local_image.get("model") or local_image.get("model")
        )
        or None,
        "cloud_image_model": settings.get("model") or None,
    }


class AgentRuntime:
    """POST /api/tasks -> runtime.start_task(goal) -> live event stream."""

    def __init__(self, supervisor=None, history=None, model_settings=None):
        self.tasks = TaskStore()
        self.assets = AssetStore()
        self.history = history or HistoryStore(DEFAULT_HISTORY_PATH)
        self.model_settings = model_settings or ModelSettingsStore()
        self._supervisor = supervisor or SupervisorAgent()

    def check_character_prompt(self, goal, overrides=None):
        """Check the local character prompt before allocating a task or using the GPU."""
        if (overrides or {}).get("_pve_enemy"):
            return [], None
        settings = _requested_image_settings(self.model_settings.effective(), overrides)
        local, native, torch = _local_image_statuses()
        resolution = image_backend_status(settings, local, native, torch)
        if resolution["image_backend_effective"] != "local":
            return [], None
        from studio.backend.local_ai.prompt_budget import local_image_token_counter

        english, _ = _local_image_prompt_basis(goal, overrides, confirmed_image_prompt(goal, overrides))
        spec = apply_overrides(parse_prompt(goal), overrides)
        counter = local_image_token_counter(resolution["local_image_engine"], native, torch)
        prompt, omitted = build_local_character_image_prompt(english, spec.get("style"), counter)
        return omitted, prompt

    def start_task(self, goal, overrides=None, turbo=False, asset=None):
        task_id = self.tasks.create(goal)
        thread = threading.Thread(
            target=self._run_metered,
            args=(task_id, goal, overrides, turbo, asset),
            name="creativeforge-task-{}".format(task_id),
            daemon=True,
        )
        thread.start()
        return task_id

    def _run_metered(self, task_id, *args):
        from studio.backend.model_service.usage import task_context
        with task_context(task_id):
            self._run(task_id, *args)

    def _run(self, task_id, goal, overrides=None, turbo=False, asset=None):
        started = time.time()
        spec = apply_overrides(parse_prompt(goal), overrides)
        # Enhancement runs only through the explicit /prompt/enhance endpoint.
        # Model availability must never authorize rewriting a submitted goal.
        enhanced, image, image_error = self._call_external(
            task_id, goal, overrides, spec
        )

        # 生图失败策略（image_fallback_policy）：
        #   strict（默认）——自救轮（IP 预替换 + 审核安全改写）之后仍失败，
        #     任务立即失败并返回「原因 + 已尝试动作 + 下一步建议」，绝不静默
        #     产出与主题无关的离线示意；
        #   degrade——仅在用户于「模型设置」显式开启自动降级时，才继续离线
        #     管线（产物带 model_fallback 标记，前端三处徽章可见）。
        if image_error:
            policy = self.model_settings.effective().get("image_fallback_policy") or "strict"
            logger.warning(
                "image generation failed task=%s kind=%s detail=%s policy=%s goal=%r",
                task_id,
                image_error.get("kind"),
                image_error.get("detail"),
                policy,
                goal,
            )
            if policy != "degrade" or image_error.get("kind") == "prompt-translation":
                from studio.backend.model_service.service import image_failure_guidance

                error = RuntimeError(image_failure_guidance(image_error))
                self.tasks.fail(task_id, error)
                self._record(task_id, goal, None, error, started, image_error)
                return

        if image:
            # hand the AI artwork to the pipeline: PReCon reconstructs from it
            from studio.backend.model_service.service import safe_generated_path

            local = safe_generated_path(image.get("file"))
            if local:
                image["path"] = local
                try:
                    from PIL import Image

                    with Image.open(local) as handle:
                        image["width"], image["height"] = handle.size
                except Exception:
                    pass
            overrides = dict(overrides or {})
            overrides["_model_image"] = image

        # 角色生成只负责原画；三视图改为用户在设计中心手动触发
        # （POST /api/design/views），任务不再等待 side/back，也不写 design_views。

        completion_events = []
        def on_event(event):
            if event.get("type") in {"TASK_COMPLETE", "ASSET_UPDATE"}:
                completion_events.append(event)
            else:
                self.tasks.append_event(task_id, event)

        try:
            if asset is None:
                import uuid

                # Repeated prompts are distinct creations, not edits of the
                # old prompt-derived identity and its associated animations.
                overrides = {**(overrides or {}), "_asset_id": "ast" + uuid.uuid4().hex[:16]}
            result = self._supervisor.run(goal, asset=asset, on_event=on_event, overrides=overrides)
        except Exception as error:  # keep the task visible on failure
            self.tasks.fail(task_id, error)
            self._record(task_id, goal, None, error, started)
            return

        asset = result.get("asset")
        if asset and (enhanced or image):
            if enhanced:
                if enhanced.get("applied", True):
                    asset["prompt_enhance"] = enhanced
                else:
                    asset["text_processing"] = enhanced
            if image:
                asset["image"] = image
        if asset and image_error:
            # A 失败透明化：生图失败原因随资产落库，前端据此刻
            # 「AI 生图失败，已用离线示意替代」徽章（含一键重试）
            asset["model_fallback"] = image_error

        if isinstance(asset, dict):
            if (overrides or {}).get("_pve_enemy"):
                asset["pve_enemy"] = True
                asset["pve_role"] = (overrides or {}).get("_pve_role") or "minion"
                if image:
                    asset.pop("pve_action_view", None)
                    asset.pop("pve_action_views", None)
                    from studio.backend.animation_service.service import AnimationService
                    AnimationService(os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "animation")).invalidate_source_references(asset["id"])
            # 重新生成的角色原画已更新，旧三视图与新原画不匹配，随本次任务
            # 失效；新三视图只能由用户在设计中心手动点击生成。
            asset.pop("design_views", None)

        # 先落库再发事件（P0 修复）：此前 ASSET_UPDATE 先于 assets.save 发出，
        # 前端收到事件立即 GET /api/assets/{id} 会 404（"unknown asset"），
        # 表现为"生成请求失败"。任何 ASSET_UPDATE 发出前，资产必须已在
        # AssetStore 中可取。
        if asset:
            self.assets.save(asset)
            result["asset"] = self.assets.get(asset["id"])
        if asset and (enhanced or image):
            self.tasks.append_event(
                task_id,
                {
                    "type": "ASSET_UPDATE",
                    "id": asset.get("id"),
                    "name": asset.get("name"),
                    "engine": asset.get("engine", {}).get("target"),
                    "image": (image or {}).get("url"),
                },
            )
        self._record(task_id, goal, result, None, started, image_error)
        for event in completion_events:
            if event.get("type") == "TASK_COMPLETE":
                event = {**event, "quality_status": event.get("status"), "status": "succeeded" if asset else "failed"}
            self.tasks.append_event(task_id, event)
        self.tasks.finish(task_id, result)

    def _call_external(self, task_id, goal, overrides, spec=None, enhanced_override=None):
        """Runs the configured model API: optional image generation. Every
        failure degrades gracefully — and the REASON travels with the task
        (event stream + return value) instead of being swallowed, so the
        product can show「AI 生图失败，已用离线示意替代」instead of silently
        shipping an unrelated seeded sprite."""
        spec = spec or {}
        settings = _requested_image_settings(self.model_settings.effective(), overrides)
        local_image, native_local_image, torch_local_image = _local_image_statuses()

        # 原画后端由用户在「本地原画 / 云能力」之间显式选择：
        #   local  = 只用本地 LCM/OpenVINO，未就绪直接报错，绝不偷偷回退云端；
        #   cloud  = 只用已配置的云端 API，未配置直接报错；
        #   auto   = 兼容旧行为，本地就绪优先。
        resolution = image_backend_status(
            settings, local_image, native_local_image, torch_local_image
        )
        backend = resolution.get("image_backend_effective")
        if not backend:
            if resolution.get("image_backend") == "auto":
                # auto 且两条通道都不可用：保留离线确定性管线，不阻断任务。
                if (
                    resolution.get("ai_mode") != "local"
                    and not (settings.get("enabled") and settings.get("base_url"))
                ):
                    return None, None, None
            detail = resolution.get("image_backend_reason") or "原画生成后端不可用"
            self.tasks.append_event(
                task_id,
                {
                    "type": "MODEL_FALLBACK",
                    "stage": "configure",
                    "kind": "configuration",
                    "detail": detail,
                    "image_backend": resolution.get("image_backend"),
                },
            )
            return None, None, {
                "kind": "configuration",
                "detail": detail,
                "image_backend": resolution.get("image_backend"),
            }
        if backend == "local":
            if torch_local_image.get("ready"):
                settings = {
                    **settings,
                    "enabled": True,
                    "provider": "local",
                    "base_url": "local://torch",
                    "model": torch_local_image.get("model") or "sdxl-turbo",
                    "use_image": True,
                    "image_backend": "local",
                    "image_engine": "torch-cuda",
                }
            elif native_local_image.get("ready"):
                settings = {
                    **settings,
                    "enabled": True,
                    "provider": "local",
                    "base_url": "local://openvino",
                    "model": native_local_image.get("model") or "sdxl-turbo",
                    "use_image": True,
                    "image_backend": "local",
                }
            else:
                settings = {**settings, **local_image, "image_backend": "local"}
        else:
            settings = {**settings, "image_backend": "cloud"}

        # 提示词增强改为「用户手动触发」：对话框上的「增强提示词」按钮会调用
        # POST /api/prompt/enhance，用户在发送前自行确认增强后的提示词。
        # 因此这里不再自动增强，直接把用户当前文本作为生成提示词。
        # Legacy enhanced_override is not proof of user consent. Only accept a
        # confirmed bilingual pair bound to the exact submitted artwork text.
        enhanced = confirmed_image_prompt(goal, overrides)

        image = None
        image_error = None
        if settings.get("use_image") and settings.get("model"):
            self.tasks.append_event(
                task_id,
                {
                    "type": "MODEL_START",
                    "stage": "image",
                    "provider": settings.get("provider"),
                    "model": settings.get("model"),
                    "image_backend": backend,
                    "cloud_called": backend == "cloud",
                },
            )
            try:
                prompt_basis = enhanced.get("prompt") if enhanced else None
                prompt = None
                if backend == "local":
                    from studio.backend.local_ai.prompt_budget import local_image_token_counter

                    prompt_basis, detail = _local_image_prompt_basis(goal, overrides, enhanced)
                    if not (overrides or {}).get("_pve_enemy"):
                        counter = local_image_token_counter(
                            resolution["local_image_engine"], native_local_image, torch_local_image
                        )
                        prompt, omitted = build_local_character_image_prompt(prompt_basis, spec.get("style"), counter)
                        if omitted:
                            detail += "。已按模型长度精简：" + "、".join(omitted)
                    self.tasks.append_event(
                        task_id,
                        {
                            "type": "IMAGE_PROMPT_PREPARED",
                            "stage": "image",
                            "detail": detail,
                            "prompt": prompt_basis,
                            "source_prompt": goal,
                            "cloud_called": False,
                        },
                    )
                if prompt is None:
                    prompt = build_image_prompt(
                        goal, overrides, prompt_basis, style=spec.get("style"), compact=backend == "local"
                    )
                negative_prompt = build_image_negative_prompt(
                    settings.get("negative_prompt")
                )
                # D 主动 IP 中性化：现代版权角色名（哆啦A梦/皮卡丘等）平台基本
                # 必拦，送模型前直接替换为视觉特征——不浪费一轮拦截，主题不丢。
                # 古典人物（孙悟空等）保留原文，审核拦截后由安全改写轮兜底。
                from studio.backend.model_service.service import neutralize_hard_ip

                neutralized = neutralize_hard_ip(prompt)
                if neutralized != prompt:
                    prompt = neutralized
                    logger.info(
                        "image prompt pre-translated (hard IP) task=%s prompt=%r",
                        task_id,
                        prompt,
                    )
                    self.tasks.append_event(
                        task_id,
                        {
                            "type": "MODEL_FALLBACK",
                            "stage": "image",
                            "kind": "ip-pretranslated",
                            "detail": "提示词含知名 IP 角色名，已预先替换为视觉特征描述（避免内容审核拦截）",
                            "prompt_used": prompt,
                        },
                    )
                if backend == "local" and torch_local_image.get("ready"):
                    from pathlib import Path

                    from studio.backend.local_ai import get_manager
                    from studio.backend.local_ai.torch_image_generation import (
                        get_torch_image_generator,
                    )
                    from studio.backend.model_service.service import GENERATED_DIR

                    with get_manager().local_task(timeout=60.0 if (overrides or {}).get("_pve_enemy") else 0.0):
                        image = get_torch_image_generator().generate(
                            prompt,
                            output_path=Path(GENERATED_DIR)
                            / "img_sdxl_{}.png".format(int(time.time() * 1000)),
                            size=None,
                            seed=int(spec.get("seed") or 0),
                            negative_prompt=negative_prompt,
                            **({"height": 512} if (overrides or {}).get("_pve_enemy") else {}),
                        )
                    image["prompt"] = prompt
                elif backend == "local" and native_local_image.get("ready"):
                    from pathlib import Path

                    from studio.backend.local_ai import get_manager
                    from studio.backend.local_ai.image_generation import get_local_image_generator
                    from studio.backend.model_service.service import GENERATED_DIR

                    with get_manager().local_task():
                        image = get_local_image_generator().generate(
                            prompt,
                            output_path=Path(GENERATED_DIR)
                            / "img_local_{}.png".format(int(time.time() * 1000)),
                            size=None,
                            seed=int(spec.get("seed") or 0),
                            negative_prompt=negative_prompt,
                        )
                    image["prompt"] = prompt
                else:
                    image = ImageProvider(
                        {**settings, "negative_prompt": negative_prompt}
                    ).generate(prompt)
                image.setdefault("provider", "local" if backend == "local" else "cloud")
                image.setdefault("cloud_called", backend == "cloud")
                image["user_prompt"] = goal
                image["prompt_mode"] = "confirmed" if enhanced else "literal" if backend == "local" else "original"
                image["image_backend"] = backend
                image.setdefault(
                    "image_engine",
                    settings.get("image_engine")
                    or ("openvino" if backend == "local" else "cloud"),
                )
                self.tasks.append_event(
                    task_id,
                    {
                        "type": "MODEL_IMAGE",
                        "id": image.get("file"),
                        "url": image.get("url"),
                        "model": image.get("model"),
                        "provider": image.get("provider"),
                        "image_backend": backend,
                        "cloud_called": image.get("cloud_called", backend == "cloud"),
                    },
                )
                if image.get("softened"):
                    # 审核拦截后的安全改写轮成功——告知用户提示词被改写过，
                    # 改写结果可在事件流追溯（prompt_used）
                    logger.info(
                        "image prompt soften retry succeeded task=%s prompt=%r",
                        task_id,
                        image.get("prompt_used"),
                    )
                    self.tasks.append_event(
                        task_id,
                        {
                            "type": "MODEL_FALLBACK",
                            "stage": "image",
                            "kind": "moderation-softened",
                            "detail": "原始提示词触发内容审核，已自动中性化改写后生成成功",
                            "prompt_used": image.get("prompt_used"),
                        },
                    )
            except Exception as error:
                from studio.backend.model_service.service import classify_error, describe_error

                image_error = {
                    "kind": "prompt-translation" if isinstance(error, LocalPromptTranslationError) else classify_error(error),
                    "detail": describe_error(error),
                }
                logger.warning(
                    "image generation error task=%s kind=%s raw=%s",
                    task_id,
                    image_error["kind"],
                    str(error)[:200],
                )
                self.tasks.append_event(
                    task_id,
                    {
                        "type": "MODEL_FALLBACK",
                        "stage": "image",
                        "kind": image_error["kind"],
                        "detail": image_error["detail"],
                    },
                )
                image = None

        return enhanced, image, image_error

    def _record(self, task_id, goal, result, error, started, image_error=None):
        """Appends one history record (prompt + character + asset snapshot)."""
        asset = (result or {}).get("asset") if result else None
        character = (asset or {}).get("character") or {}
        report = ((asset or {}).get("quality") or {}).get("report") or {}
        engine = ((asset or {}).get("engine") or {}).get("target")
        supervisor = (result or {}).get("supervisor") or {}
        palette = ((asset or {}).get("pixel") or {}).get("palette") or {}
        animation = (asset or {}).get("animation") or {}
        task = self.tasks.get(task_id) or {}

        status = "failed" if error is not None or not asset else "succeeded"

        self.history.add(
            {
                "task_id": task_id,
                "created_at": task.get("created_at", started),
                "finished_at": time.time(),
                "goal": goal,
                "engine": engine,
                "status": status,
                "report_status": report.get("status"),
                "error": str(error) if error is not None else None,
                "asset_id": (asset or {}).get("id"),
                "name": (asset or {}).get("name"),
                "type": (asset or {}).get("type"),
                "role": (asset or {}).get("role"),
                "action": animation.get("action"),
                "frames": (
                    None
                    if character.get("static")
                    else (len(animation.get("frames") or []) or None)
                ),
                "fps": animation.get("fps"),
                "scores": report.get("scores") or {},
                "qa_rounds": supervisor.get("qa_rounds", 0),
                "elapsed_seconds": round(time.time() - started, 3),
                "character": character,
                "palette": palette.get("colors") or [],
                "image": (asset or {}).get("image"),
                "enhanced_prompt": ((asset or {}).get("prompt_enhance") or {}).get("prompt"),
                "model_image_error": image_error,
                "asset": asset,
            }
        )
        self._persist_history_now(asset)

    def _persist_history_now(self, asset: dict | None) -> None:
        """资产入库后立即把历史索引与角色图片推进对象存储。

        后台增量扫描是 8s 一轮，容器若在这个窗口内重启（云平台自动
        部署/休眠唤醒），刚生成的资产快照还没上传就会永久丢失——前端
        动作补生成会因此拿到 404 unknown asset。这里同步上传
        history.json、原画/三视图，并立即刷新云端清单，确保重启后能
        完整回填；单文件失败仍由后台 worker 下一轮兜底。"""
        try:
            import os

            from studio.backend import artifact_store

            if not artifact_store.configured():
                return
            artifact_store.upload_file(self.history.path)
            for path in _asset_image_paths(asset):
                if os.path.isfile(path):
                    artifact_store.upload_file(path)
            # 清单落盘不能等 8s 的后台轮询：否则文件在桶里但清单没登记，
            # 重启回填时会被当成“不存在”而跳过。
            artifact_store.flush_manifest()
        except Exception:  # noqa: BLE001 - 上传失败不影响任务交付
            pass


def _asset_image_paths(asset: dict | None) -> list[str]:
    """资产快照里可能落盘的原画/三视图路径（只挑本地真实存在的）。"""
    import os

    from studio.backend.model_service.service import GENERATED_DIR

    if not isinstance(asset, dict):
        return []
    metas = [asset.get("image"), (asset.get("source") or {}).get("ai_image")]
    views = asset.get("design_views")
    if isinstance(views, dict):
        metas.extend(views.values())
    paths: list[str] = []
    for meta in metas:
        if not isinstance(meta, dict):
            continue
        for key in ("path", "file"):
            value = meta.get(key)
            if value:
                name = os.path.basename(str(value))
                paths.append(
                    str(value)
                    if os.path.isabs(str(value))
                    else os.path.join(GENERATED_DIR, name)
                )
        url = meta.get("url")
        if url and not str(url).startswith(("http://", "https://")):
            paths.append(
                os.path.join(GENERATED_DIR, os.path.basename(str(url).split("?")[0]))
            )
    render = (asset.get("content") or {}).get("image_render")
    if render:
        paths.append(os.path.join(GENERATED_DIR, os.path.basename(str(render))))
    return list(dict.fromkeys(paths))
