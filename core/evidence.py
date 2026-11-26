"""Evidence-backed checks. Metadata without measured input is never a pass."""

import hashlib
import io
import os

from PIL import Image

METRIC_VERSION = "media-v1"
STATUSES = {"PASS", "WARN", "FAIL", "NOT_EVALUATED", "NOT_APPLICABLE"}


def report(status, method, *, metrics=None, issues=None, hashes=None):
    if status not in STATUSES:
        raise ValueError("Unknown quality status")
    return {
        "status": status,
        "method": method,
        "metric_version": METRIC_VERSION,
        "overall": None,
        "metrics": metrics or {},
        "issues": issues or [],
        "input_sha256": hashes or [],
        "visual_status": "NOT_EVALUATED",
    }


def decode_image(value):
    if isinstance(value, dict):
        value = value.get("path") or value.get("image")
    if isinstance(value, (str, os.PathLike)):
        with open(value, "rb") as handle:
            value = handle.read()
    if not isinstance(value, bytes):
        raise ValueError("Real image bytes or a readable image path are required")
    with Image.open(io.BytesIO(value)) as handle:
        handle.load()
        image = handle.convert("RGBA")
    return image, hashlib.sha256(value).hexdigest()


def check_image(value):
    try:
        image, digest = decode_image(value)
    except (ValueError, OSError, TypeError) as error:
        return report("FAIL", "decoded-image", issues=[str(error)])
    alpha = image.getchannel("A")
    bbox = alpha.getbbox()
    metrics = {
        "width": image.width,
        "height": image.height,
        "foreground_bbox": bbox,
        "nonempty": bbox is not None,
        "has_transparency": alpha.getextrema()[0] < 255,
        "effective_colors": len(image.getcolors(image.width * image.height) or []),
    }
    return report(
        "PASS" if bbox else "FAIL",
        "decoded-image",
        metrics=metrics,
        hashes=[digest],
        issues=[] if bbox else ["Foreground is empty"],
    )


def check_frames(frames, action="walk", loop=None):
    if not frames:
        return report("FAIL", "decoded-frames", issues=["No frames supplied"])
    decoded, hashes, issues = [], [], []
    for index, frame in enumerate(frames):
        try:
            image, digest = decode_image(frame)
            if not image.getchannel("A").getbbox():
                issues.append("frame {}: empty foreground".format(index))
            decoded.append(image)
            hashes.append(digest)
        except (ValueError, OSError, TypeError) as error:
            issues.append("frame {}: {}".format(index, error))
    if issues or len({im.size for im in decoded}) != 1:
        if not issues:
            issues.append("Frame dimensions differ")
        return report("FAIL", "decoded-frames", issues=issues, hashes=hashes)
    from studio.backend.animation_service.motion_qa import post_validate

    raw = [(im.width, im.height, im.tobytes()) for im in decoded]
    qa = post_validate(raw, action=action, chain="sequence")
    metrics = (qa or {}).get("metrics", {})
    issues = (qa or {}).get("issues", [])
    touching = []
    for index, image in enumerate(decoded):
        box = image.getchannel("A").getbbox()
        if box and (box[0] == 0 or box[1] == 0 or box[2] == image.width or box[3] == image.height):
            touching.append(index)
    metrics.update(
        {
            "frame_count": len(decoded),
            "width": decoded[0].width,
            "height": decoded[0].height,
            "edge_touch_frames": touching,
        }
    )
    import numpy as np

    cyclic = loop if loop is not None else action in {"idle", "walk", "run"}
    if cyclic and len(decoded) > 1:
        seam = float(
            np.abs(
                np.asarray(decoded[0], dtype=float) - np.asarray(decoded[-1], dtype=float)
            ).mean()
        )
        metrics["loop_seam_mean_absolute_error"] = round(seam, 4)
        if seam > max(8.0, metrics.get("mean_energy", 0) * 3):
            issues.append("Loop seam exceeds calibrated continuity warning threshold")
            if qa and qa["grade"] == "pass":
                qa["grade"] = "warn"
    status = (qa or {}).get("grade", "not_evaluated").upper()
    if touching:
        issues.append("Foreground touches frame boundary: {} (manual review)".format(touching))
        if status == "PASS":
            status = "WARN"
    result = report(
        status, "decoded-frames+motion-qa", metrics=metrics, issues=issues, hashes=hashes
    )
    result["thresholds"] = {
        "frozen_ratio_warn": 0.35,
        "frozen_ratio_fail": 0.70,
        "all_static_energy_fail": 0.05,
        "loop_seam_warn": "max(8, mean_energy * 3); cyclic actions only",
    }
    return result
