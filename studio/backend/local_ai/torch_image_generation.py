"""PyTorch/CUDA 本地文生图（SDXL-Turbo）。

OpenVINO GPU 插件在这台 NVIDIA RTX 3050 上无法编译 SDXL/UNet 的部分算子，
因此本地 GPU 通道改用 PyTorch + CUDA。RTX 3050 只有 4GB 显存，默认用
bitsandbytes 4bit 量化 UNet，并把文本编码器/VAE 卸载到 CPU，保证能装下。
"""

from __future__ import annotations

import importlib.util
import os
import threading
import time
import uuid
from pathlib import Path

from PIL import Image

from .config import local_torch_image_model_status, torch_image_model_dir


class TorchImageModelUnavailable(RuntimeError):
    """PyTorch/CUDA 运行库或模型文件不可用。"""


def _int_env(name: str, default: int) -> int:
    try:
        value = int(str(os.environ.get(name) or "").strip())
        return value if value > 0 else default
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    try:
        return float(str(os.environ.get(name) or "").strip())
    except ValueError:
        return default


class TorchImageGenerator:
    """SDXL-Turbo on CUDA；加载失败时抛出明确原因，由上层决定是否回退。"""

    def __init__(self, model_dir: Path | None = None, device: str | None = None) -> None:
        self.model_dir = model_dir or torch_image_model_dir()
        self.requested_device = (
            device or os.environ.get("CF_LOCAL_AI_TORCH_DEVICE") or "cuda"
        ).strip().lower()
        self.device = "cpu"
        self.dtype = None
        self.quantized = False
        self.offloaded = False
        self.model_name = local_torch_image_model_status().get("model") or "sdxl-turbo"
        self._lock = threading.Lock()
        self._pipe = None
        self._load_error: str | None = None

    @property
    def loaded(self) -> bool:
        return self._pipe is not None

    def release(self) -> None:
        with self._lock:
            self._pipe = None
            try:
                import torch

                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:  # noqa: BLE001 - 释放失败不影响后续
                pass

    def _pipeline_dir(self) -> Path:
        status = local_torch_image_model_status()
        name = status.get("pipeline_dir_name")
        return self.model_dir / name if name else self.model_dir

    def _ensure_loaded(self):
        if self._pipe is not None:
            return self._pipe
        with self._lock:
            if self._pipe is not None:
                return self._pipe
            status = local_torch_image_model_status()
            if not status.get("ready"):
                self._load_error = "本地 SDXL-Turbo 模型未就绪：缺少模型文件或 PyTorch 运行时"
                raise TorchImageModelUnavailable(self._load_error)
            try:
                import torch
                from diffusers import StableDiffusionXLPipeline

                if self.requested_device.startswith("cuda") and torch.cuda.is_available():
                    self.device = "cuda"
                    self.dtype = torch.float16
                else:
                    self.device = "cpu"
                    self.dtype = torch.float32

                pipeline_dir = self._pipeline_dir()
                pipe = self._load_pipeline(StableDiffusionXLPipeline, pipeline_dir, torch)
                pipe.enable_vae_slicing()
                pipe.enable_attention_slicing()
                # VAE 必须与 latents 的 dtype 一致，否则 4bit/fp16 反解会报
                # "Input type Half and bias type float should be the same"。
                pipe.vae.to(self.dtype)

                if self.device == "cuda":
                    if self.quantized:
                        # 4GB 显存下 SDXL 常驻会 OOM；model offload 是唯一稳定方案。
                        # UNet 在去噪阶段常驻 GPU，采样时 nvidia-smi 可见 100% 峰值。
                        pipe.enable_model_cpu_offload()
                        self.offloaded = True
                    else:
                        try:
                            pipe.to("cuda")
                        except Exception:
                            # 4GB 显存装不下完整 SDXL：退回逐层卸载，保证能出图。
                            torch.cuda.empty_cache()
                            pipe.enable_sequential_cpu_offload()
                else:
                    pipe.to("cpu")

                self._pipe = pipe
                self._load_error = None
            except Exception as exc:  # noqa: BLE001 - 模型/显存/驱动错误
                self._load_error = "本地 PyTorch 生图模型加载失败：{}".format(
                    type(exc).__name__
                )
                raise TorchImageModelUnavailable(self._load_error) from exc
            return self._pipe

    def _load_pipeline(self, pipeline_cls, pipeline_dir: Path, torch):
        """优先加载 4bit 量化的 UNet；不可用时退回 fp16/CPU 卸载。"""

        kwargs = dict(
            torch_dtype=self.dtype,
            local_files_only=True,
            use_safetensors=True,
            variant="fp16" if self.device == "cuda" else None,
            safety_checker=None,
            requires_safety_checker=False,
        )
        if kwargs["variant"] is None:
            kwargs.pop("variant")
        if self.device == "cuda" and importlib.util.find_spec("bitsandbytes") is not None:
            try:
                from diffusers import PipelineQuantizationConfig

                quantization_config = PipelineQuantizationConfig(
                    quant_backend="bitsandbytes_4bit",
                    quant_kwargs={
                        "load_in_4bit": True,
                        "bnb_4bit_quant_type": "nf4",
                        "bnb_4bit_compute_dtype": torch.float16,
                    },
                    components_to_quantize=["unet"],
                )
                pipe = pipeline_cls.from_pretrained(
                    str(pipeline_dir), quantization_config=quantization_config, **kwargs
                )
                self.quantized = True
                return pipe
            except Exception:  # noqa: BLE001 - 量化不可用时继续尝试完整精度
                self.quantized = False
        try:
            return pipeline_cls.from_pretrained(str(pipeline_dir), **kwargs)
        except TypeError:
            kwargs.pop("safety_checker", None)
            kwargs.pop("requires_safety_checker", None)
            return pipeline_cls.from_pretrained(str(pipeline_dir), **kwargs)

    def generate(
        self,
        prompt: str,
        output_path: Path,
        size: int | None = None,
        seed: int = 0,
        negative_prompt: str | None = None,
        height: int | None = None,
    ) -> dict:
        if not prompt.strip():
            raise ValueError("prompt 不能为空")
        started = time.perf_counter()
        pipe = self._ensure_loaded()
        width = int(size or _int_env("CF_LOCAL_AI_IMAGE_SIZE", 512))
        # 512 方形很容易生成并排双人；竖版 512x768 能稳定出单人全身。
        height = height or _int_env(
            "CF_LOCAL_AI_IMAGE_HEIGHT", 768 if width == 512 else width
        )
        steps = _int_env("CF_LOCAL_AI_IMAGE_STEPS", 4)
        guidance = _float_env("CF_LOCAL_AI_IMAGE_GUIDANCE", 0.0)
        with self._lock:
            import torch

            generator = torch.Generator(device="cpu").manual_seed(int(seed))
            kwargs = dict(
                prompt=prompt,
                width=width,
                height=height,
                num_inference_steps=steps,
                guidance_scale=guidance,
                generator=generator,
            )
            if negative_prompt and guidance > 1.0:
                # Turbo 在 guidance=0 时不计算 CFG，负面提示词不会生效。
                kwargs["negative_prompt"] = negative_prompt
            result = pipe(**kwargs)
            image = result.images[0]
        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = output_path.with_name(
            ".{}.{}.tmp".format(output_path.stem, uuid.uuid4().hex)
        )
        try:
            image.convert("RGB").save(tmp_path, "PNG")
            tmp_path.replace(output_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink()
        return {
            "file": output_path.name,
            "url": "/api/generated/" + output_path.name,
            "model": "{}-torch".format(self.model_name),
            "provider": "local",
            "size": "{}x{}".format(width, height),
            "steps": steps,
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
            "device": self.device,
            "quantized": self.quantized,
            "offloaded": self.offloaded,
            "cloud_called": False,
        }


_TORCH_GENERATOR: TorchImageGenerator | None = None
_TORCH_GENERATOR_LOCK = threading.Lock()


def torch_image_loaded() -> bool:
    return _TORCH_GENERATOR is not None and _TORCH_GENERATOR.loaded


def get_torch_image_generator() -> TorchImageGenerator:
    global _TORCH_GENERATOR
    with _TORCH_GENERATOR_LOCK:
        if _TORCH_GENERATOR is None:
            _TORCH_GENERATOR = TorchImageGenerator()
        return _TORCH_GENERATOR


def reset_torch_image_generator() -> None:
    global _TORCH_GENERATOR
    with _TORCH_GENERATOR_LOCK:
        if _TORCH_GENERATOR is not None:
            _TORCH_GENERATOR.release()
        _TORCH_GENERATOR = None
