"""Fail-closed facing checks for generated locomotion, including old caches.

Prompt following is not a validity check. Every delivered frame is inspected;
missing, ambiguous or failed inspection never authorizes an AI moving strip.
"""

import base64
import io
import json
import time

from PIL import Image, ImageDraw, ImageOps
import numpy as np

VERSION = 3
ACTIONS = frozenset(("walk", "run", "jump"))


class FacingValidationError(RuntimeError):
    pass


def _head_patch(image):
    rgba = np.asarray(image.convert("RGBA"))
    foreground = ((255 - rgba[:, :, :3].astype(float)).max(2) > 50) & (rgba[:, :, 3] > 128)
    y, x = np.where(foreground)
    if not len(x):
        raise FacingValidationError("朝向不明确：未能定位角色头部")
    bottom = int(y.min() + .23 * (y.max() - y.min()))
    head = image.crop((int(x.min()), int(y.min()), int(x.max()) + 1, max(int(y.min()) + 1, bottom))).convert("RGBA")
    white = Image.new("RGBA", head.size, "white")
    white.alpha_composite(head)
    head = white.convert("RGB")
    mask = (255 - np.asarray(head).astype(float)).max(2) > 50
    yy, xx = np.where(mask)
    if not len(xx):
        raise FacingValidationError("朝向不明确：头部不可见")
    return np.asarray(head.crop((xx.min(), yy.min(), xx.max() + 1, yy.max() + 1)).resize((64, 64))).astype(float)


def local_reference_check(frames, source):
    """Independent mirror comparison; a vision model cannot overrule this gate.

    Pixel differences are not a semantic facing classifier. Head tilt, stride
    and hair movement change this crop, so only a strong, close mirror match
    can veto. Other differences are evidence for the visual review, not failure.
    """
    reference = _head_patch(source)
    mirrored = reference[:, ::-1]
    asymmetric = float(abs(reference - mirrored).mean()) >= 8
    minimum_margin = float("inf")
    uncertain = []
    for index, (w, h, rgba) in enumerate(frames):
        patch = _head_patch(Image.frombytes("RGBA", (w, h), bytes(rgba)))
        same = float(abs(patch - reference).mean())
        opposite = float(abs(patch - mirrored).mean())
        minimum_margin = min(minimum_margin, opposite - same)
        if asymmetric and opposite <= 45 and same - opposite >= 15:
            raise FacingValidationError(f"第 {index + 1} 帧与反向头部明显匹配，疑似转身，未交付该动画")
        if same > 65 or opposite - same < 3:
            uncertain.append(index + 1)
    return {"mirror_margin_min": round(minimum_margin, 3), "reference_review_frames": uncertain}


def approved(meta):
    if meta.get("quality_blocked"):
        return False
    human = meta.get("human_facing_review") or {}
    if isinstance(human.get("approved"), bool):
        return human["approved"]
    if meta.get("source") != "video" or (meta.get("requested_action") or meta.get("action")) not in ACTIONS:
        return True
    check = meta.get("facing_validation") or {}
    return check.get("version") == VERSION and check.get("passed") is True


def motion_prompt(action, view, facing=None):
    if action not in ACTIONS:
        return ""
    if view == "side":
        direction = facing if facing in ("left", "right") else "the reference image's direction"
        return (
            f" Strict locomotion constraint: maintain a fixed SIDE PROFILE facing {direction} "
            "in EVERY frame, including take-off and landing. The nose, chest, hips and toes "
            "all point in that same direction for the entire action. The character moves "
            "forwards in its own facing direction while staying at the same screen position. "
            "Keep the same visible side of the face and torso continuously."
        )
    return " Keep the reference body's and face's viewing angle fixed in EVERY frame, including take-off and landing."


_SYSTEM = """Compare a reference character and NUMBERED animation frames for game locomotion.
Return ONLY JSON: {"frames":[{"index":0,"same_head_facing":true,"same_body_facing":true,
"back_to_camera":false,"head_clipped":false,"feet_clipped":false,"uncertain":false}]}.
Report EVERY numbered frame exactly once. Directions are screen directions of the character,
not camera directions. Compare to the REFERENCE; do NOT assign absolute left/right view labels.
The reference side view is the ground truth. 'body' means the chest/hips direction, not a swinging
arm or hair. same_head_facing is false for a real turn toward/away from the camera or reversal.
Look at nose, eyes, chest versus back, and feet. Do not assume the motion was obeyed.
Natural nodding, leaning, bouncing, swinging hair, and raising knees do NOT change left/right.
same_body_facing remains true for mild shoulder/hip twists during normal locomotion.
back_to_camera is true only when the back actually faces the viewer. Each tile includes an enlarged
HEAD crop as well as the full BODY. Check the full body too: a crop may include hair/neck.
uncertain is for genuinely unreadable orientation, not merely a different pose or natural motion.
"""


def validate(frames, source_bytes, settings, action, view="side", source_facing=None):
    if action not in ACTIONS:
        return None
    if len(frames) < 4 or not source_bytes:
        raise FacingValidationError("动作朝向检查失败：缺少源图或有效帧，未交付该动画")
    from studio.backend.model_service.service import VisionChatProvider

    source = Image.open(io.BytesIO(source_bytes)).convert("RGBA")
    local_check = local_reference_check(frames, source)
    expected = source_facing if source_facing in ("left", "right") else "front"
    checked = []
    scoped = dict(settings or {})
    # The legacy qwen-vl-plus endpoint returns model_not_found on this account.
    # Keep user-selected contemporary models; migrate the obsolete default only.
    if scoped.get("provider") == "dashscope" and scoped.get("vl_model") in (None, "", "qwen-vl-plus"):
        chat_model = scoped.get("chat_model") or ""
        scoped["vl_model"] = chat_model if chat_model.startswith("qwen3-omni") else "qwen3-vl-flash"
    scoped["timeout"] = 30
    # One configured credential only: quality checks must not wait through a key pool.
    if scoped.get("api_key"):
        scoped["api_key_pool"] = []
    deadline = time.monotonic() + 120
    for start in range(0, len(frames), 6):
        batch = frames[start:start + 6]
        sheet = Image.new("RGB", (1080, 320 * (1 + (len(batch) + 2) // 3)), "#dedede")
        draw = ImageDraw.Draw(sheet)

        def tile(img, x, y, label):
            rgba = ImageOps.contain(img.convert("RGBA"), (180, 280))
            white = Image.new("RGBA", rgba.size, "white")
            white.alpha_composite(rgba)
            sheet.paste(white.convert("RGB"), (x + (180 - rgba.width) // 2, y + 28))
            draw.text((x + 4, y + 4), label, fill="black")
            head = Image.fromarray(_head_patch(img).astype("uint8")).resize((160, 160))
            sheet.paste(head, (x + 192, y + 28))
            draw.text((x + 192, y + 196), "HEAD CLOSEUP", fill="black")

        tile(source, 0, 0, "REFERENCE")
        for offset, (w, h, rgba) in enumerate(batch):
            tile(Image.frombytes("RGBA", (w, h), bytes(rgba)), (offset % 3) * 360,
                 320 + (offset // 3) * 320, f"FRAME {start + offset}")
        buffer = io.BytesIO()
        sheet.save(buffer, "PNG")
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("朝向复核超时，生成视频已缓存，可复核重试而无需重新生成")
            scoped["timeout"] = min(25, remaining)
            result = VisionChatProvider(scoped).chat(
                _SYSTEM, f"Action={action}; view={view}. Inspect all numbered frames.",
                base64.b64encode(buffer.getvalue()).decode("ascii"), temperature=0,
            )
            content = result.get("content") or ""
            data = json.loads(content[content.index("{"):content.rindex("}") + 1])
            entries = data["frames"]
            if len(entries) != len(batch) or sorted(e["index"] for e in entries) != list(range(start, start + len(batch))):
                raise ValueError("missing or duplicate frame verdicts")
            for entry in entries:
                required = {"same_head_facing": True, "same_body_facing": True, "back_to_camera": False,
                            "head_clipped": False, "feet_clipped": False, "uncertain": False}
                for field, wanted in required.items():
                    if type(entry.get(field)) is not bool or entry[field] is not wanted:
                        raise ValueError(f"第 {entry['index'] + 1} 帧：{field}")
            checked.extend(entries)
        except Exception as exc:
            raise FacingValidationError(
                "动作已生成，但朝向复核未通过：{}。已保留视频供复核，不必重复生成。".format(str(exc)[:140])
            ) from exc
    return {"version": VERSION, "passed": True, "facing": expected,
            "frames_checked": len(checked), "method": "reference-mirror-and-vision-all-frames", **local_check}
