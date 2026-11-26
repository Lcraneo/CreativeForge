"""本地 AI 推理模块（挑战一）。

    config       运行模式与模型目录
    manager      单例加载、任务锁、释放、provider 契约
    segmentation 预处理 / OpenVINO 推理 / 后处理
    provenance   推理记录（脱敏）
"""

from .config import LocalAIConfig, load_config
from .manager import (
    BusyError,
    LocalAIManager,
    LocalAIUnavailable,
    SegmentationResult,
    get_manager,
    reset_manager,
)
from .segmentation import ModelUnavailableError

__all__ = [
    "BusyError",
    "LocalAIConfig",
    "LocalAIManager",
    "LocalAIUnavailable",
    "ModelUnavailableError",
    "SegmentationResult",
    "get_manager",
    "load_config",
    "reset_manager",
]
