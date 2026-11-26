"""Local OpenVINO Stable Diffusion image generation.

The runtime is deliberately optional: importing this module does not require
OpenVINO GenAI. It only becomes executable after a complete, pre-converted
OpenVINO diffusion model is installed in the configured local model folder.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from pathlib import Path

from PIL import Image

from .config import image_model_dir, local_image_model_status


def _image_device() -> str:
    """本地扩散模型设备；默认 CPU，可显式用 CF_LOCAL_AI_IMAGE_DEVICE=GPU 开启。"""

    return (
        os.environ.get("CF_LOCAL_AI_IMAGE_DEVICE") or "CPU"
    ).strip().upper() or "CPU"


def _int_env(name: str, default: int) -> int:
    try:
        value = int(str(os.environ.get(name) or "").strip())
        return value if value > 0 else default
    except ValueError:
        return default


class LocalImageModelUnavailable(RuntimeError):
    """The local diffusion runtime or model files are not available."""


class LocalImageGenerator:
    def __init__(self, model_dir: Path | None = None, device: str | None = None) -> None:
        self.model_dir = model_dir or image_model_dir()
        self.device = (device or _image_device()).upper()
        self.model_name = local_image_model_status().get("model") or "sdxl-turbo"
        self._lock = threading.Lock()
        self._pipeline = None
        self._load_error: str | None = None

    @property
    def loaded(self) -> bool:
        return self._pipeline is not None

    def release(self) -> None:
        with self._lock:
            self._pipeline = None

    def _ensure_loaded(self):
        if self._pipeline is not None:
            return self._pipeline
        with self._lock:
            if self._pipeline is not None:
                return self._pipeline
            status = local_image_model_status()
            if not status["ready"]:
                self._load_error = "本地 SDXL-Turbo 模型未就绪：请安装完整 OpenVINO 模型目录"
                raise LocalImageModelUnavailable(self._load_error)
            try:
                import openvino_genai as ov_genai

                pipeline_dir = self.model_dir
                status = local_image_model_status()
                if status.get("pipeline_dir_name"):
                    pipeline_dir = self.model_dir / status["pipeline_dir_name"]
                self._pipeline = ov_genai.Text2ImagePipeline(str(pipeline_dir), self.device)
            except ImportError as exc:
                self._load_error = "缺少 openvino-genai，请安装本地生图运行时"
                raise LocalImageModelUnavailable(self._load_error) from exc
            except Exception as exc:  # model/config/device errors
                self._load_error = "本地生图模型加载失败：{}".format(type(exc).__name__)
                raise LocalImageModelUnavailable(self._load_error) from exc
            return self._pipeline

    def generate(
        self,
        prompt: str,
        output_path: Path,
        size: int | None = None,
        seed: int = 0,
        negative_prompt: str | None = None,
    ) -> dict:
        if not prompt.strip():
            raise ValueError("prompt 不能为空")
        started = time.perf_counter()
        pipeline = self._ensure_loaded()
        size = int(size or _int_env("CF_LOCAL_AI_IMAGE_SIZE", 512))
        steps = _int_env("CF_LOCAL_AI_IMAGE_STEPS", 4)
        with self._lock:
            try:
                # LCM/SDXL-Turbo 是蒸馏模型，4 步即可出图；步数过高反而
                # 破坏蒸馏一致性。默认 4，可用 CF_LOCAL_AI_IMAGE_STEPS 调整。
                guidance = 1.0 if self.model_name == "lcm-dreamshaper-v7" else 0.0
                kwargs = dict(
                    width=size,
                    height=size,
                    num_inference_steps=steps,
                    guidance_scale=guidance,
                    rng_seed=seed,
                )
                # LCM/Turbo 的 guidance<=1 会直接拒绝 negative_prompt
                # （OpenVINO 报 "Guidance scale <= 1.0 ignores negative prompt"），
                # 只有真正启用 CFG 时才传入；正向 framing 仍然兜底。
                if negative_prompt and guidance > 1.0:
                    kwargs["negative_prompt"] = negative_prompt
                image = pipeline.generate(prompt, **kwargs)
            except TypeError:
                # Older GenAI wheels expose the same controls through a
                # generation config instead of keyword arguments.
                config = pipeline.get_generation_config()
                config.width = size
                config.height = size
                config.num_inference_steps = steps
                config.guidance_scale = guidance
                config.rng_seed = seed
                if (
                    negative_prompt
                    and guidance > 1.0
                    and hasattr(config, "negative_prompt")
                ):
                    config.negative_prompt = negative_prompt
                image = pipeline.generate(prompt, config)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if not isinstance(image, Image.Image):
            if hasattr(image, "data"):
                image = image.data
            elif hasattr(image, "numpy"):
                image = image.numpy()
            if getattr(image, "ndim", 0) == 4:
                image = image[0]
            image = Image.fromarray(image)
        # Write beside the destination and replace atomically so a killed
        # process cannot leave a corrupt image that looks like a valid result.
        tmp_path = output_path.with_name(".{}.{}.tmp".format(output_path.stem, uuid.uuid4().hex))
        try:
            image.convert("RGB").save(tmp_path, "PNG")
            tmp_path.replace(output_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink()
        return {
            "file": output_path.name,
            "url": "/api/generated/" + output_path.name,
            "model": "{}-openvino".format(self.model_name),
            "provider": "local",
            "size": "{}x{}".format(size, size),
            "steps": steps,
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
            "device": self.device,
            "cloud_called": False,
        }


_GENERATOR: LocalImageGenerator | None = None
_GENERATOR_LOCK = threading.Lock()


def local_image_loaded() -> bool:
    return _GENERATOR is not None and _GENERATOR.loaded


def get_local_image_generator() -> LocalImageGenerator:
    """Reuse one loaded diffusion pipeline instead of loading it per task."""

    global _GENERATOR
    with _GENERATOR_LOCK:
        if _GENERATOR is None:
            _GENERATOR = LocalImageGenerator()
        return _GENERATOR


def reset_local_image_generator() -> None:
    global _GENERATOR
    with _GENERATOR_LOCK:
        _GENERATOR = None
