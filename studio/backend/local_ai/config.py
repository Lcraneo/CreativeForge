"""本地 AI 运行模式与模型目录配置。

环境变量：
    CF_AI_MODE                  local | hybrid | cloud（未设置时默认 hybrid，兼容原应用）
    CF_LOCAL_AI_MODEL_DIR       模型根目录（默认用户目录下的 CreativeForgeModels）
    CF_LOCAL_AI_SEGMENT_MODEL_PATH  直接指定分割模型文件（可选）
    CF_LOCAL_AI_DEVICE          OpenVINO 设备（默认 CPU）
    CF_LOCAL_AI_MODEL           u2net | u2netp（默认 u2net）
    CF_LOCAL_AI_IMAGE_BASE_URL  本地文生图服务的 OpenAI 兼容地址（可选）
    CF_LOCAL_AI_IMAGE_MODEL     本地文生图模型名（可选）
    CF_LOCAL_AI_IMAGE_API_KEY   本地文生图服务 API Key（可选）
    CF_LOCAL_AI_TEXT_MODEL_DIR  本地 Qwen OpenVINO 模型目录（可选）
    CF_LOCAL_AI_TEXT_MODEL      qwen3-4b | qwen2.5-1.5b（默认 qwen2.5-1.5b）
"""

from __future__ import annotations

import importlib.util
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

VALID_MODES = ("local", "hybrid", "cloud")

DEFAULT_MODEL_DIR = Path(
    os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
) / "CreativeForgeModels"

MODEL_FILES = {
    "u2net": ("u2net", "u2net.onnx"),
    "u2netp": ("u2netp", "u2netp.onnx"),
}

IMAGE_MODEL_NAMES = ("sdxl-turbo", "lcm-dreamshaper-v7")
TEXT_MODEL_NAMES = ("qwen3-4b", "qwen2.5-1.5b")


def resolve_model_dir(raw: str | None = None) -> Path:
    value = raw if raw is not None else os.environ.get("CF_LOCAL_AI_MODEL_DIR")
    return Path(value).expanduser() if value else DEFAULT_MODEL_DIR


@dataclass(frozen=True)
class LocalAIConfig:
    mode: str
    model_dir: Path
    device: str
    model_name: str
    runtime: str = "openvino"
    model_path: str | None = None

    @property
    def segment_model(self) -> str:
        return self.model_name

    @property
    def resolved_model_path(self) -> Path:
        if self.model_path:
            return Path(self.model_path).expanduser()
        folder, filename = MODEL_FILES.get(self.model_name, MODEL_FILES["u2net"])
        return self.model_dir / folder / filename

    @property
    def local_only(self) -> bool:
        """local 模式禁止任何云端回退。"""
        return self.mode == "local"

    @property
    def cloud_fallback(self) -> bool:
        """仅 hybrid 允许在用户显式选择时调用云端。"""
        return self.mode == "hybrid"

    @property
    def allow_cloud(self) -> bool:
        return self.mode in ("hybrid", "cloud")


def _clean(value: str | None) -> str:
    return (value or "").strip()


def load_config(environ: Mapping[str, str] | None = None) -> LocalAIConfig:
    """读取配置，不导入 OpenVINO、不访问网络。

    显式传入 ``environ`` 时按严格的契约模式解析（非法值直接 ValueError，
    未设置 mode 时为 hybrid）；不传时读取进程环境变量，便于生产启动。
    """

    explicit = environ is not None
    env: Mapping[str, str] = environ if explicit else os.environ
    mode = (_clean(env.get("CF_AI_MODE")).lower()
            or ("hybrid" if explicit else "local"))
    if mode not in VALID_MODES:
        allowed = ", ".join(sorted(VALID_MODES))
        raise ValueError(f"CF_AI_MODE must be one of: {allowed}")

    model_name = _clean(env.get("CF_LOCAL_AI_MODEL")).lower() or "u2net"
    if model_name not in MODEL_FILES:
        model_name = "u2net"
    return LocalAIConfig(
        mode=mode,
        model_dir=resolve_model_dir(_clean(env.get("CF_LOCAL_AI_MODEL_DIR")) or None),
        device=_clean(env.get("CF_LOCAL_AI_DEVICE")).upper() or "CPU",
        model_name=model_name,
        runtime=_clean(env.get("CF_LOCAL_AI_RUNTIME")).lower() or "openvino",
        model_path=_clean(env.get("CF_LOCAL_AI_SEGMENT_MODEL_PATH")) or None,
    )


def image_generation_settings() -> dict[str, Any]:
    """返回可选本地文生图服务的配置，不暴露密钥。

    U2-Net 是分割模型，不能从文本生成角色。本地文生图因此是一条独立的、
    显式开启的 OpenAI 兼容服务。
    """

    base_url = (os.environ.get("CF_LOCAL_AI_IMAGE_BASE_URL") or "").strip().rstrip("/")
    model = (os.environ.get("CF_LOCAL_AI_IMAGE_MODEL") or "").strip()
    api_key = (os.environ.get("CF_LOCAL_AI_IMAGE_API_KEY") or "").strip()
    return {
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "provider": "local",
        "enabled": bool(base_url and model),
        "use_image": True,
    }


def image_model_dir() -> Path:
    """解析本地扩散模型目录（不创建目录）。"""

    raw = (os.environ.get("CF_LOCAL_AI_IMAGE_MODEL_DIR") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return resolve_model_dir() / "image"


def text_model_dir() -> Path:
    """解析本地 Qwen 文本模型目录，不创建目录。"""

    raw = (os.environ.get("CF_LOCAL_AI_TEXT_MODEL_DIR") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return resolve_model_dir() / "text"


def local_text_model_status() -> dict[str, Any]:
    """描述 Qwen OpenVINO 文本模型是否完整就位。

    转换后的 LLM 目录在不同发布包中可能使用 ``openvino_model.xml`` 或
    ``model.xml``，这里只检查 OpenVINO IR 和 tokenizer/config 配套文件，
    不导入运行时，也不暴露模型绝对路径。
    """

    root = text_model_dir()
    configured_name = (os.environ.get("CF_LOCAL_AI_TEXT_MODEL") or "").strip().lower()
    model_name = configured_name if configured_name in TEXT_MODEL_NAMES else "qwen2.5-1.5b"
    children = [p for p in root.iterdir() if p.is_dir()] if root.is_dir() else []
    preferred = [p for p in children if model_name.replace(".", "") in p.name.replace(".", "")]
    candidates = [root] + preferred + [p for p in children if p not in preferred]
    pipeline_root = next(
        (
            candidate
            for candidate in candidates
            if (candidate / "openvino_model.xml").is_file()
            and (
                (candidate / "tokenizer.json").is_file()
                or (candidate / "tokenizer_config.json").is_file()
                or (candidate / "openvino_tokenizer.xml").is_file()
            )
        ),
        root,
    )
    ir_ready = (pipeline_root / "openvino_model.xml").is_file() if pipeline_root.is_dir() else False
    tokenizer_ready = bool(
        pipeline_root.is_dir()
        and any(
            (pipeline_root / name).is_file()
            for name in ("tokenizer.json", "tokenizer_config.json", "openvino_tokenizer.xml")
        )
    )
    runtime_ready = importlib.util.find_spec("openvino_genai") is not None
    model_files_ready = ir_ready and tokenizer_ready
    ready = model_files_ready and runtime_ready
    return {
        "model": model_name,
        "ready": ready,
        "model_files_ready": model_files_ready,
        "runtime_ready": runtime_ready,
        "format": "openvino-ir" if ir_ready else None,
        "model_dir_configured": bool(os.environ.get("CF_LOCAL_AI_TEXT_MODEL_DIR")),
        "model_dir_name": root.name,
        "pipeline_dir_name": (
            None if ready and pipeline_root == root else pipeline_root.name if ready else None
        ),
        "missing": (
            []
            if ready
            else [
                *([] if ir_ready else ["OpenVINO IR (*.xml)"]),
                *([] if tokenizer_ready else ["tokenizer/config files"]),
                *([] if runtime_ready else ["openvino-genai"]),
            ]
        ),
    }


def local_image_model_status() -> dict[str, Any]:
    """描述完整 OpenVINO 扩散模型是否就位。"""

    root = image_model_dir()
    configured_name = (os.environ.get("CF_LOCAL_AI_IMAGE_MODEL") or "").strip()
    model_name = configured_name if configured_name in IMAGE_MODEL_NAMES else "sdxl-turbo"
    candidates = [root] + ([p for p in root.iterdir() if p.is_dir()] if root.is_dir() else [])
    pipeline_root = next(
        (
            candidate
            for candidate in candidates
            if (candidate / "model_index.json").is_file()
            and any(candidate.rglob("*.xml"))
        ),
        root,
    )
    xml_files = sorted(pipeline_root.rglob("*.xml")) if pipeline_root.is_dir() else []
    config_path = pipeline_root / "model_index.json"
    if not configured_name and config_path.is_file():
        try:
            model_config = json.loads(config_path.read_text(encoding="utf-8"))
            if model_config.get("_class_name") == "LatentConsistencyModelPipeline":
                model_name = "lcm-dreamshaper-v7"
        except (OSError, ValueError):
            pass
    model_files_ready = config_path.is_file() and bool(xml_files)
    runtime_ready = importlib.util.find_spec("openvino_genai") is not None
    ready = model_files_ready and runtime_ready
    return {
        "model": model_name,
        "ready": ready,
        "model_files_ready": model_files_ready,
        "runtime_ready": runtime_ready,
        "format": "openvino-ir" if xml_files else None,
        "model_dir_configured": bool(os.environ.get("CF_LOCAL_AI_IMAGE_MODEL_DIR")),
        "model_dir_name": root.name,
        "pipeline_dir_name": (
            None if ready and pipeline_root == root else pipeline_root.name if ready else None
        ),
        "missing": (
            []
            if ready
            else [
                *([] if model_files_ready else ["model_index.json", "OpenVINO IR (*.xml)"]),
                *([] if runtime_ready else ["openvino-genai"]),
            ]
        ),
    }


def torch_image_model_dir() -> Path:
    """PyTorch/CUDA 生图模型目录（SDXL-Turbo 等），不创建目录。"""

    raw = (os.environ.get("CF_LOCAL_AI_TORCH_IMAGE_MODEL_DIR") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return resolve_model_dir() / "torch-image"


def local_torch_image_model_status() -> dict[str, Any]:
    """描述 PyTorch/CUDA 扩散模型是否就位（不导入 torch，避免健康检查变慢）。"""

    root = torch_image_model_dir()
    configured_name = (os.environ.get("CF_LOCAL_AI_TORCH_IMAGE_MODEL") or "").strip()
    model_name = configured_name or "sdxl-turbo"
    children = [p for p in root.iterdir() if p.is_dir()] if root.is_dir() else []
    preferred = [p for p in children if model_name.replace("-", "") in p.name.replace("-", "")]
    candidates = [root] + preferred + [p for p in children if p not in preferred]
    pipeline_root = next(
        (
            candidate
            for candidate in candidates
            if (candidate / "model_index.json").is_file()
            and any(candidate.rglob("*.safetensors"))
        ),
        root,
    )
    model_files_ready = (
        pipeline_root.is_dir()
        and (pipeline_root / "model_index.json").is_file()
        and any(pipeline_root.rglob("*.safetensors"))
    )
    device_setting = (os.environ.get("CF_LOCAL_AI_TORCH_DEVICE") or "cuda").strip().lower()
    runtime_ready = (
        importlib.util.find_spec("torch") is not None
        and importlib.util.find_spec("diffusers") is not None
        and importlib.util.find_spec("transformers") is not None
    )
    ready = model_files_ready and runtime_ready
    return {
        "model": model_name,
        "ready": ready,
        "model_files_ready": model_files_ready,
        "runtime_ready": runtime_ready,
        "format": "pytorch-safetensors" if model_files_ready else None,
        "engine": "torch-cuda",
        "device": device_setting,
        "model_dir_configured": bool(os.environ.get("CF_LOCAL_AI_TORCH_IMAGE_MODEL_DIR")),
        "model_dir_name": root.name,
        "pipeline_dir_name": (
            None if ready and pipeline_root == root else pipeline_root.name if ready else None
        ),
        "missing": (
            []
            if ready
            else [
                *([] if model_files_ready else ["model_index.json", "*.safetensors"]),
                *([] if runtime_ready else ["torch", "diffusers", "transformers"]),
            ]
        ),
    }
