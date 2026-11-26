"""本地 AI 管理器：单例模型、任务锁、释放。

约束（16GB 内存：一次只跑一个本地 AI 任务）：
    - 模型懒加载，加载期间不阻塞健康检查；
    - 抢不到任务锁立即返回 BusyError，由路由转 409；
    - 同进程内只创建一个 OpenVINO compiled model；
    - 未注册外部 provider 且运行库缺失时如实报告未就绪，绝不回退云端。
"""

from __future__ import annotations

import importlib.util
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from .config import LocalAIConfig, load_config
from .segmentation import ModelUnavailableError, segment_bytes


class BusyError(RuntimeError):
    """已有本地 AI 任务在执行。"""


class LocalAIUnavailable(RuntimeError):
    """没有可用的本地推理 provider。"""


@dataclass
class SegmentationResult:
    png_bytes: bytes
    model: str
    device: str
    duration_ms: int


class LocalAIManager:
    def __init__(self, config: LocalAIConfig | None = None) -> None:
        self._config = config or load_config()
        self._load_lock = threading.Lock()
        self._task_lock = threading.Lock()
        self._compiled = None
        self._input_layer = None
        self._output_layer = None
        self._device_name: str | None = None
        self._execution_devices: list[str] = []
        self._load_error: str | None = None
        self._segmenter: Any = None
        self._inferences = 0
        self._last_warm = False

    # ---------------- 状态 ----------------
    @property
    def config(self) -> LocalAIConfig:
        return self._config

    @property
    def model_loaded(self) -> bool:
        return self._compiled is not None or self._segmenter is not None

    @property
    def device(self) -> str:
        if self._segmenter is not None:
            return getattr(self._segmenter, "device", None) or self._config.device
        return self._device_name or self._config.device

    @property
    def busy(self) -> bool:
        return self._task_lock.locked()

    def _runtime_installed(self) -> bool:
        if not importlib.util.find_spec("openvino"):
            return False
        return self._config.resolved_model_path.exists()

    def ready(self) -> bool:
        if self._segmenter is not None:
            return bool(getattr(self._segmenter, "ready", True))
        try:
            self._ensure_loaded()
        except ModelUnavailableError:
            return False
        return self._compiled is not None

    def status(self) -> dict[str, Any]:
        """对外状态：不含绝对路径、密钥、用户目录。"""
        if self._segmenter is not None:
            ready = bool(getattr(self._segmenter, "ready", True))
            reason = None if ready else "segmenter-not-ready"
        elif not self._runtime_installed():
            ready = False
            reason = "runtime-not-installed"
        else:
            # Health/status requests must not synchronously compile OpenVINO;
            # an explicit inference call performs lazy loading instead.
            ready = self._load_error is None
            reason = None if ready else "model-load-failed"
        return {
            "mode": self._config.mode,
            "ready": ready,
            "reason": reason,
            "model": "{}-openvino".format(self._config.model_name),
            "device": self.device,
            "model_loaded": self.model_loaded,
            "requested_device": self._config.device,
            "execution_devices": self._execution_devices,
            "inference_count": self._inferences,
            "cloud_fallback": self._config.cloud_fallback,
            "busy": self.busy,
            "error": None if ready else self._load_error,
        }

    # ---------------- 注册外部 provider（测试/降级用） ----------------
    def register_segmenter(self, segmenter: Any) -> None:
        self._segmenter = segmenter

    def segment(self, image_bytes: bytes) -> SegmentationResult:
        """通过已注册 provider 执行分割；未注册时直接失败，不静默回退。"""
        if self._segmenter is None:
            raise LocalAIUnavailable("本地分割 provider 未就绪")
        started = time.perf_counter()
        result = self._segmenter.segment(image_bytes)
        if isinstance(result, SegmentationResult) and result.duration_ms:
            return result
        return SegmentationResult(
            png_bytes=getattr(result, "png_bytes", result),
            model=getattr(result, "model", "local"),
            device=getattr(result, "device", self.device),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    # ---------------- 模型 ----------------
    def _ensure_loaded(self) -> None:
        if self._compiled is not None:
            return
        with self._load_lock:
            if self._compiled is not None:
                return
            path = self._config.resolved_model_path
            if not path.exists():
                self._load_error = "模型文件缺失（{}）".format(path.name)
                raise ModelUnavailableError(self._load_error)
            try:
                import openvino as ov

                core = ov.Core()
                model = core.read_model(str(path))
                compiled = core.compile_model(model, self._config.device)
                self._execution_devices = list(compiled.get_property("EXECUTION_DEVICES"))
                self._input_layer = compiled.input(0)
                self._output_layer = compiled.output(0)
                try:
                    self._device_name = core.get_property(
                        self._config.device, "FULL_DEVICE_NAME"
                    )
                except Exception:  # 属性查询失败不影响推理
                    self._device_name = self._config.device
                self._compiled = compiled
                self._load_error = None
            except ModelUnavailableError:
                raise
            except Exception as exc:  # 模型损坏 / 设备不可用
                self._load_error = "模型加载失败：{}".format(type(exc).__name__)
                raise ModelUnavailableError(self._load_error) from exc

    def release(self) -> None:
        """释放模型，用于内存紧张时手动回收。"""
        with self._load_lock:
            self._compiled = None
            self._input_layer = None
            self._output_layer = None
            self._device_name = None
            self._execution_devices = []

    @contextmanager
    def local_task(self, timeout: float = 0.0):
        """Reserve the single local-AI slot across text, image and cutout work."""

        if timeout > 0:
            acquired = self._task_lock.acquire(timeout=timeout)
        else:
            acquired = self._task_lock.acquire(blocking=False)
        if not acquired:
            raise BusyError("本地 AI 正在处理其他任务")
        try:
            yield
        finally:
            self._task_lock.release()

    # ---------------- 推理 ----------------
    def cutout_mask(self, source_bytes: bytes, size: int, timeout: float = 0.0):
        """同步执行一次分割。

        Raises:
            BusyError: 已有任务在执行
            ModelUnavailableError: 模型缺失/损坏
        """
        with self.local_task(timeout=timeout):
            warm = self.model_loaded
            self._ensure_loaded()
            mask = segment_bytes(
                self._compiled,
                self._input_layer,
                self._output_layer,
                source_bytes,
                size,
            )
            self._inferences += 1
            self._last_warm = warm
            return mask

    @property
    def last_warm_start(self) -> bool:
        return self._last_warm


_manager: LocalAIManager | None = None
_singleton_lock = threading.Lock()


def get_manager() -> LocalAIManager:
    global _manager
    with _singleton_lock:
        if _manager is None:
            _manager = LocalAIManager()
        return _manager


def reset_manager(config: LocalAIConfig | None = None) -> LocalAIManager:
    """测试用：重建单例。"""
    global _manager
    with _singleton_lock:
        _manager = LocalAIManager(config)
        return _manager
