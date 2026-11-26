"""推理记录：只包含可公开的模型/设备/耗时信息，绝不输出密钥与绝对路径。"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field


@dataclass
class ExecutionRecord:
    mode: str
    model: str
    device: str
    duration_ms: int
    cloud_called: bool
    warm_start: bool
    source: str = "local"
    warnings: list[str] = field(default_factory=list)

    def public(self) -> dict:
        return asdict(self)


def build_execution_record(
    *,
    mode: str,
    model: str,
    device: str,
    started_at: float,
    cloud_called: bool,
    warm_start: bool,
    warnings: list[str] | None = None,
) -> ExecutionRecord:
    duration_ms = int((time.perf_counter() - started_at) * 1000)
    return ExecutionRecord(
        mode=mode,
        model=model,
        device=device,
        duration_ms=duration_ms,
        cloud_called=cloud_called,
        warm_start=warm_start,
        warnings=list(warnings or []),
    )
