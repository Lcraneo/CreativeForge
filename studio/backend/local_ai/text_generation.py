"""Optional local Qwen text cleanup through OpenVINO GenAI.

The adapter is deliberately independent from the cloud chat provider.  In
local mode a missing model is an explicit, inspectable error; it never falls
through to an API call or to a fabricated enhancement.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
import re
from pathlib import Path

from .config import local_text_model_status, text_model_dir


class LocalTextModelUnavailable(RuntimeError):
    """The local Qwen runtime or model files are unavailable."""


class LocalTextGenerator:
    def __init__(self, model_dir: Path | None = None, device: str = "CPU") -> None:
        self.model_dir = model_dir or text_model_dir()
        self.device = device
        self.model_name = local_text_model_status().get("model") or "qwen2.5-1.5b"
        self._pipeline = None
        self._lock = threading.Lock()
        self._load_error: str | None = None

    def _ensure_loaded(self):
        if self._pipeline is not None:
            return self._pipeline
        with self._lock:
            if self._pipeline is not None:
                return self._pipeline
            status = local_text_model_status()
            if not status["ready"]:
                raise LocalTextModelUnavailable(
                    "本地 Qwen 文本模型未就绪：请安装完整 OpenVINO 模型目录"
                )
            try:
                import importlib

                ov_genai = importlib.import_module("openvino_genai")

                pipeline_dir = self.model_dir
                if status.get("pipeline_dir_name"):
                    pipeline_dir = self.model_dir / status["pipeline_dir_name"]
                self._pipeline = ov_genai.LLMPipeline(str(pipeline_dir), self.device)
            except ImportError as exc:
                self._load_error = "缺少 openvino-genai，请安装本地文本推理运行时"
                raise LocalTextModelUnavailable(self._load_error) from exc
            except Exception as exc:
                self._load_error = "本地 Qwen 模型加载失败：{}".format(type(exc).__name__)
                raise LocalTextModelUnavailable(self._load_error) from exc
            return self._pipeline

    @staticmethod
    def _request(goal: str, overrides: dict | None) -> str:
        selected = "；".join(
            "{}={}".format(key, value)
            for key, value in (overrides or {}).items()
            if value is not None and not str(key).startswith("_")
        )
        return (
            "你是游戏角色需求整理器。将用户原文整理为一组中英文角色原画提示词，"
            "必须先完成中文版本，再生成英文版本。"
            "必须忠实保留用户明确写出的职业、颜色、装备、动作、视角、风格和禁止项；"
            "没有写出的属性不要添加，不要改变用户参数。prompt_en 用于英文图像模型，"
            "prompt_zh 用于给中文用户查看；两者语义必须一致。即使用户原文是英文，"
            "prompt_zh 也必须是简体中文。prompt_zh 必须完整且简洁，不超过60个汉字；"
            "Unity、RPG 等专有名词可以保留原文。只输出 JSON，不要 Markdown、解释或额外字段。"
            "字段顺序必须是 prompt_zh 在前、prompt_en 在后；如果输出空间不足，"
            "宁可省略 prompt_en，也不能截断 prompt_zh。格式："
            '{{"prompt_zh":"简体中文提示词","prompt_en":"英文提示词"}}\n'
            "用户原文：\n{}\n"
            "用户明确参数：\n{}"
        ).format(goal.strip(), selected or "无")

    @staticmethod
    def _explicit_constraints(goal: str, overrides: dict | None) -> list[str]:
        """Extract a conservative bilingual constraint brief.

        A small local model is useful for wording, but it is not a reliable
        semantic validator.  The old substring extractor turned negated input
        such as ``不要全身`` into ``full body`` and dropped object-specific
        details such as hair colour.  Keep the original request verbatim and
        add deterministic clauses only when the user explicitly supplied them.
        """

        text = (goal or "").strip()
        lower = text.lower()
        clauses: list[str] = []

        def has(*tokens: str) -> bool:
            return any((token.lower() in lower) if token.isascii() else (token in text) for token in tokens)

        def has_negative(*tokens: str) -> bool:
            return any(
                marker in lower
                for token in tokens
                for marker in (
                    "不要" + token,
                    "不需要" + token,
                    "不做" + token,
                    "不穿" + token,
                    "没有" + token,
                    "without " + token.lower(),
                    "no " + token.lower(),
                )
            )

        def add(value: str) -> None:
            if value not in clauses:
                clauses.append(value)

        if has("全身", "完整全身", "full body", "full-body") and not has_negative("全身", "full body"):
            add("full body")
        if has("头像", "头像图", "headshot", "portrait"):
            add("head-and-shoulders portrait only")
        if has("半身", "half body", "half-body") and not has_negative("半身", "half body"):
            add("half body only")
        if has("单人", "一个", "one character", "single character"):
            add("exactly one character")

        color_terms = (
            (("红金", "红色和金色", "red and gold"), "red and gold"),
            (("蓝白", "蓝色和白色", "blue and white"), "blue and white"),
            (("黑紫", "黑色和紫色", "black and purple"), "black and purple"),
            (("红黑", "红色和黑色", "red and black"), "red and black"),
            (("银白", "银白色", "silver-white"), "silver-white"),
            (("深蓝", "深蓝色", "deep blue"), "deep blue"),
            (("青色", "cyan"), "cyan"),
            (("橙色", "橙", "orange"), "orange"),
            (("棕色", "棕", "brown"), "brown"),
            (("沙色", "沙色", "sand-colored"), "sand-colored"),
            (("红色", "红", "red"), "red"),
            (("蓝色", "蓝", "blue"), "blue"),
            (("绿色", "绿", "green"), "green"),
            (("白色", "白", "white"), "white"),
            (("金色", "金", "gold"), "gold"),
            (("紫色", "紫", "purple"), "purple"),
        )
        for tokens, english in color_terms:
            if has(*tokens):
                add(english + " colour requirement")

        role_map = (
            (("法师", "魔法师", "mage"), "mage"),
            (("弓箭手", "archer"), "archer"),
            (("骑士", "knight"), "knight"),
            (("德鲁伊", "druid"), "druid"),
            (("治疗师", "治疗者", "healer"), "healer"),
            (("术士", "warlock"), "warlock"),
            (("盗贼", "刺客", "rogue", "assassin"), "rogue or assassin"),
            (("驾驶员", "飞行员", "pilot"), "pilot"),
            (("守卫", "守护者", "guardian"), "guardian"),
            (("召唤师", "summoner"), "summoner"),
        )
        for tokens, english in role_map:
            if has(*tokens):
                add(english + " role")
                break

        weapon_map = (
            (("双匕首", "twin daggers"), "twin daggers"),
            (("鹿角法杖", "antler staff"), "antler staff"),
            (("水晶法杖", "crystal staff"), "crystal staff"),
            (("贝壳法杖", "shell staff"), "shell staff"),
            (("机器人工具", "robot tool"), "robot tool"),
            (("魔法书", "魔法书籍", "spellbook"), "spellbook"),
            (("弯刀", "curved blade"), "curved blade"),
            (("长剑", "宝剑", "长刀", "longsword", "sword"), "longsword"),
            (("盾牌", "盾", "shield"), "shield"),
            (("弓箭", "弓", "bow"), "bow"),
            (("法杖", "权杖", "staff"), "staff"),
            (("匕首", "dagger"), "dagger"),
        )
        if has_negative("武器", "weapon"):
            add("no weapons")
        else:
            for tokens, english in weapon_map:
                if has(*tokens):
                    add("wielding " + english)

        object_map = (
            (("红围巾", "red scarf"), "red scarf"),
            (("绿色斗篷", "green cloak"), "green cloak"),
            (("白色长袍", "white robe"), "white robe"),
            (("短发", "short hair"), "short hair"),
            (("银白长发", "银白色长发", "silver-white long hair"), "silver-white long hair"),
            (("蓝色长发", "蓝长发", "blue long hair"), "blue long hair"),
        )
        for tokens, english in object_map:
            if has(*tokens):
                add(english)

        if has("女性", "女生", "女法师", "female"):
            add("female")
        if has("男性", "男", "男治疗师", "male"):
            add("male")
        if has_negative("盔甲", "armor"):
            add("without armor")
        if has("透明背景", "transparent background"):
            add("transparent background")
        elif has("白色背景", "纯白背景", "white background"):
            add("white background")
        if has("正面", "前视", "front view", "front-facing"):
            add("front view")
        if has("侧视", "侧面", "side view"):
            add("side view")
        if has("水彩", "水彩风格", "watercolor"):
            add("watercolor style")
        if has_negative("像素风", "像素", "pixel art") and has("水彩", "watercolor"):
            add("not pixel art")
        elif has("像素", "pixel"):
            add("pixel art")
        if has("不要动画", "不做动画", "静态", "no animation", "static"):
            add("static image only; no animation, idle, attack, or action sequence")
        else:
            action_map = (("攻击", "attack"), ("跳跃", "jump"), ("行走", "walk"), ("待机", "idle"), ("冲锋", "charge"))
            for tokens, action in action_map:
                if has(tokens):
                    add(action + " action")

        engine_map = (("godot", "Godot"), ("unity", "Unity"), ("cocos", "Cocos"))
        for token, engine in engine_map:
            if has(token) and not has_negative(token):
                add("target engine: " + engine)
        if has("不要unity", "不要 Unity", "not unity"):
            add("do not use Unity")
        return clauses

    @staticmethod
    def _canonical_prompt(goal: str, overrides: dict | None) -> str:
        clauses = LocalTextGenerator._explicit_constraints(goal, overrides)
        if not clauses:
            return ""
        return "; ".join(dict.fromkeys(clauses))

    @staticmethod
    def _clean_output(raw_text: str) -> str:
        """Remove common Qwen wrappers before parsing the dual prompt JSON."""

        text = str(raw_text or "")
        if "<think>" in text and "</think>" not in text:
            raise RuntimeError("本地 Qwen 输出思考过程未闭合，已拒绝作为提示词使用")
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
        text = re.sub(r"^```(?:json|text|markdown)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
        if "{" in text and "}" in text:
            text = text[text.find("{") : text.rfind("}") + 1]
        return text

    @staticmethod
    def _parse_dual_prompt(raw_text: str, goal: str) -> tuple[str, str]:
        """Return ``(prompt_en, prompt_zh)`` without exposing malformed English.

        The local model is small and may occasionally ignore the JSON contract.
        In that case the English output remains available only to the image
        pipeline when it is clearly usable; the user-facing Chinese candidate is
        intentionally empty so the original request remains the visible fallback.
        """

        text = LocalTextGenerator._clean_output(raw_text)
        try:
            data = json.loads(text)
        except (TypeError, ValueError, json.JSONDecodeError):
            data = {}
        if isinstance(data, dict):
            prompt_en = str(data.get("prompt_en") or "").strip()
            prompt_zh = str(data.get("prompt_zh") or "").strip()
            if prompt_en and prompt_zh and any("\u4e00" <= char <= "\u9fff" for char in prompt_zh):
                return prompt_en[:800], prompt_zh[:800]
            if prompt_en and not prompt_zh and not any("\u4e00" <= char <= "\u9fff" for char in prompt_en):
                return prompt_en[:800], ""
            if prompt_zh and any("\u4e00" <= char <= "\u9fff" for char in prompt_zh):
                return "", prompt_zh[:800]

        # The model may finish prompt_zh and be cut off before the closing JSON
        # or before prompt_en. Recover the complete Chinese field from that
        # partial response; English is optional for the UI and can be rebuilt by
        # the deterministic local-image fallback later.
        chinese_match = re.search(
            r'["\']prompt_zh["\']\s*:\s*["\'](?P<value>.*?)(?:["\']\s*,\s*["\']prompt_en|["\']\s*\}\s*$|$)',
            text,
            flags=re.DOTALL,
        )
        if chinese_match:
            prompt_zh = chinese_match.group("value").strip()
            if prompt_zh and any("\u4e00" <= char <= "\u9fff" for char in prompt_zh):
                return "", prompt_zh[:800]

        # Legacy/plain output fallback: preserve a usable English candidate for
        # local SDXL, but never display it as a Chinese enhancement.
        if text and not any("\u4e00" <= char <= "\u9fff" for char in text):
            return text[:800], ""
        if text and any("\u4e00" <= char <= "\u9fff" for char in text):
            return "", text[:800]
        return "", ""

    def enhance(self, goal: str, overrides: dict | None = None) -> dict:
        if not goal.strip():
            raise ValueError("goal 不能为空")
        started = time.perf_counter()
        from .manager import get_manager

        with get_manager().local_task():
            pipeline = self._ensure_loaded()
            prompt = self._request(goal, overrides)
            with self._lock:
                try:
                    config = pipeline.get_generation_config()
                    config.max_new_tokens = 128
                    config.temperature = 0.2
                    config.top_p = 0.8
                    config.top_k = 20
                    config.do_sample = False
                    tokenizer = pipeline.get_tokenizer()
                    prompt = tokenizer.apply_chat_template(
                        [
                            {
                                "role": "system",
                                "content": (
                                    "你是严格的游戏角色需求整理器。先完整输出 prompt_zh，再输出 prompt_en。"
                                    "只输出一个 JSON 对象，字段顺序必须是 prompt_zh、prompt_en。"
                                    "prompt_en 是给英文图像模型使用的提示词，prompt_zh 是给中文用户"
                                    "查看的简体中文提示词；两者语义必须一致。prompt_zh 不超过60个汉字。"
                                    "如果输出空间不足，省略 prompt_en，也不能截断 prompt_zh。"
                                    "不输出思考过程、标签、解释或 Markdown。必须保留用户明确的职业、"
                                    "颜色、装备、动作、视角、风格和禁止项；没有写出的属性不要添加。"
                                ),
                            },
                            {"role": "user", "content": prompt},
                        ],
                        add_generation_prompt=True,
                    )
                    output = pipeline.generate(prompt, config)
                except (AttributeError, TypeError):
                    output = pipeline.generate(prompt, max_new_tokens=128, temperature=0.2)
        prompt_en, prompt_zh = self._parse_dual_prompt(str(output), goal)
        if not prompt_en and not prompt_zh:
            raise RuntimeError("本地 Qwen 返回空结果")
        # The user must explicitly approve the Chinese candidate. The English
        # pair is retained for the local image pipeline and never replaces goal
        # in the text box automatically.
        applied = False
        candidate = prompt_zh
        constraint_brief = self._canonical_prompt(goal, overrides)
        fallback_reason = (
            "已生成中英文双版本，请核对中文候选后再采用"
            if candidate
            else "本地模型未返回有效的中文候选，已保留原始需求"
        )
        return {
            "prompt": goal.strip(),
            "applied": applied,
            "candidate_prompt": candidate,
            "prompt_en": prompt_en,
            "prompt_zh": prompt_zh,
            "fallback_reason": fallback_reason,
            "constraint_brief": constraint_brief,
            "model": self.model_name + "-openvino",
            "provider": "local",
            "device": self.device,
            "cloud_called": False,
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }

    def release(self) -> None:
        """Drop the compiled pipeline so a later task can reclaim memory."""

        with self._lock:
            self._pipeline = None


_TEXT_GENERATOR: LocalTextGenerator | None = None
_TEXT_LOCK = threading.Lock()
_TEXT_TASKS: dict[str, dict] = {}


def local_text_loaded() -> bool:
    return _TEXT_GENERATOR is not None and _TEXT_GENERATOR._pipeline is not None


def get_text_generator() -> LocalTextGenerator:
    global _TEXT_GENERATOR
    with _TEXT_LOCK:
        if _TEXT_GENERATOR is None:
            _TEXT_GENERATOR = LocalTextGenerator()
        return _TEXT_GENERATOR


def reset_text_generator() -> None:
    global _TEXT_GENERATOR
    with _TEXT_LOCK:
        _TEXT_GENERATOR = None


def start_text_task(goal: str, overrides: dict | None = None) -> dict:
    """Start one local text task and return its initial polling snapshot."""

    task_id = uuid.uuid4().hex[:12]
    _TEXT_TASKS[task_id] = {
        "task_id": task_id,
        "status": "running",
        "stage": "loading",
        "progress": 5,
        "created_at": time.time(),
        "cloud_called": False,
    }

    def run() -> None:
        task = _TEXT_TASKS[task_id]
        task["stage"] = "enhancing"
        task["progress"] = 25
        try:
            task["result"] = get_text_generator().enhance(goal, overrides)
            task["status"] = "done"
            task["stage"] = "done"
            task["progress"] = 100
        except Exception as error:  # noqa: BLE001 - task must reach a visible terminal state
            task["status"] = "failed"
            task["stage"] = "failed"
            task["progress"] = 100
            task["error"] = str(error)[:240]

    threading.Thread(target=run, name="cf-local-text-" + task_id, daemon=True).start()
    return dict(_TEXT_TASKS[task_id])


def text_task_snapshot(task_id: str) -> dict | None:
    task = _TEXT_TASKS.get(task_id)
    if task is None:
        return None
    return dict(task)
