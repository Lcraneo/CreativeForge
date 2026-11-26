"""统一质量门：对 PReCon / FAlign / GImport 写入的质量分节做检查（Q2 起六维）。

评分维度（``quality.<section>.overall``，可缺省）：
- pixel / animation / engine

结构维度（信息缺失 = SKIP，与"无下游处理器 = 合法完成"的 Phase 4 决策一致；
一旦信息存在且矛盾 = FAIL 进 RETRY）：
- structure    ``manifest`` 存在时必须有非空 ``asset_id``（资产身份证）
- timeline     ``animation.frames`` 存在时：fps 为正，且帧时长总和与
               ``帧数 / fps`` 的推导周期偏差 ≤ 25%
- performance  ``meta.performance`` 存在时：execution_ms ≤ 120000、
                peak_mb ≤ 128（与 tests/release L4 同源阈值；
                creative_agent 目前打 execution_ms 戳，内存项留给发布门）
- source_image  当资产声明了 AI 原画时，必须能读取真实文件且不能是近纯白空图。
"""

import os

QUALITY_THRESHOLDS = {"pixel": 0.8, "animation": 0.85, "engine": 0.9}

PERFORMANCE_BUDGETS = {"execution_ms": 120000, "peak_mb": 128}

TIMELINE_TOLERANCE = 0.25


class QualityGate:
    def check(self, asset):
        asset = asset or {}
        quality = asset.get("quality", {})

        scores = {}  # No aggregate of incomparable or historical scores.
        evaluations = {}
        for section in QUALITY_THRESHOLDS:
            value = quality.get(section) or {}
            evaluations[section] = (
                value.get("status") if value.get("method") else None
            ) or "NOT_EVALUATED"
        retry = [section for section, state in evaluations.items() if state == "FAIL"]

        checks = {
            "structure": self._check_structure(asset),
            "timeline": self._check_timeline(asset),
            "performance": self._check_performance(asset),
            "source_image": self._check_source_image(asset),
        }
        for name, verdict in checks.items():
            if verdict["verdict"] == "FAIL":
                retry.append(name)

        status = (
            "RETRY"
            if retry
            else (
                "NOT_EVALUATED"
                if "NOT_EVALUATED" in evaluations.values()
                else "WARN" if "WARN" in evaluations.values() else "PASS"
            )
        )
        return {
            "scores": scores,
            "evaluations": evaluations,
            "method": "evidence-gate-v1",
            "thresholds": dict(QUALITY_THRESHOLDS),
            "checks": checks,
            "retry": retry,
            "status": status,
        }

    def _check_structure(self, asset):
        manifest = asset.get("manifest")
        if not isinstance(manifest, dict) or not manifest:
            return {"verdict": "SKIP", "detail": "manifest 未产出"}
        asset_id = str(manifest.get("asset_id") or "").strip()
        if not asset_id:
            return {"verdict": "FAIL", "detail": "manifest 缺少 asset_id"}
        return {"verdict": "PASS", "detail": asset_id}

    def _check_timeline(self, asset):
        animation = asset.get("animation")
        frames = animation.get("frames") if isinstance(animation, dict) else None
        if not isinstance(frames, list) or not frames:
            return {"verdict": "SKIP", "detail": "无动画帧序列"}

        fps = animation.get("fps")
        if not isinstance(fps, (int, float)) or fps <= 0:
            return {"verdict": "FAIL", "detail": "fps 缺失或非正"}

        durations = [
            float(frame.get("duration"))
            for frame in frames
            if isinstance(frame, dict) and frame.get("duration") is not None
        ]
        if not durations:
            return {"verdict": "PASS", "detail": "帧无时长提示，无矛盾可查"}

        expected = len(frames) / fps
        actual = sum(durations)
        tolerance = max(1.0 / fps, expected * TIMELINE_TOLERANCE)
        if abs(actual - expected) > tolerance:
            return {
                "verdict": "FAIL",
                "detail": "帧时长总和 {:.2f}s 与 fps 推导周期 {:.2f}s 偏差超 25%".format(
                    actual, expected
                ),
            }
        return {"verdict": "PASS", "detail": "{:.2f}s ≈ {:.2f}s".format(actual, expected)}

    def _check_performance(self, asset):
        performance = (asset.get("meta") or {}).get("performance")
        if not isinstance(performance, dict) or not performance:
            return {"verdict": "SKIP", "detail": "无性能打点"}

        failures = []
        execution_ms = performance.get("execution_ms")
        if execution_ms is not None and execution_ms > PERFORMANCE_BUDGETS["execution_ms"]:
            failures.append(
                "execution_ms {} > {}".format(execution_ms, PERFORMANCE_BUDGETS["execution_ms"])
            )
        peak_mb = performance.get("peak_mb")
        if peak_mb is not None and peak_mb > PERFORMANCE_BUDGETS["peak_mb"]:
            failures.append("peak_mb {} > {}".format(peak_mb, PERFORMANCE_BUDGETS["peak_mb"]))

        if failures:
            return {"verdict": "FAIL", "detail": "; ".join(failures)}
        return {"verdict": "PASS", "detail": "预算内"}

    def _check_source_image(self, asset):
        """Fail closed for a broken AI source instead of passing a fake sprite.

        This is intentionally a deterministic file-level gate.  Human visual
        attributes such as weapon identity or number of people still require a
        visual review/model; a successful PNG write must never claim those.
        """
        image = asset.get("image") or (asset.get("source") or {}).get("ai_image")
        if not isinstance(image, dict):
            return {"verdict": "SKIP", "detail": "未声明 AI 原画，使用离线管线"}
        path = image.get("path")
        if not path:
            # Runtime assets normally carry an absolute path.  A bare filename
            # is only resolvable inside the Studio generated directory.
            filename = image.get("file")
            if filename:
                try:
                    from studio.backend.model_service.service import GENERATED_DIR

                    path = os.path.join(GENERATED_DIR, os.path.basename(str(filename)))
                except ImportError:
                    path = None
        if not path or not os.path.isfile(path):
            return {"verdict": "FAIL", "detail": "AI 原画文件不存在或不可读"}
        try:
            from PIL import Image

            with Image.open(path) as handle:
                handle.load()
                width, height = handle.size
                if width < 96 or height < 96:
                    return {"verdict": "FAIL", "detail": "AI 原画尺寸过小（{}×{}）".format(width, height)}
                histogram = handle.convert("L").histogram()
                non_white_ratio = sum(histogram[:245]) / float(width * height)
        except Exception as error:  # noqa: BLE001 - malformed image is a QA failure
            return {"verdict": "FAIL", "detail": "AI 原画无法解码：{}".format(error)}
        if non_white_ratio < 0.003:
            return {
                "verdict": "FAIL",
                "detail": "AI 原画接近纯白/空白（非白像素 {:.2%}）".format(non_white_ratio),
            }
        return {"verdict": "PASS", "detail": "{}×{}，非白像素 {:.2%}".format(width, height, non_white_ratio)}
