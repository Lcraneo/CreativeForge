"""U²-Net + OpenVINO 本地主体分割：预处理、推理、后处理。"""

from __future__ import annotations

from io import BytesIO

import numpy as np
from PIL import Image, ImageFilter

INPUT_SIZE = 320
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


class ModelUnavailableError(RuntimeError):
    """模型文件缺失或无法加载。"""


def preprocess(image: Image.Image) -> np.ndarray:
    resized = image.convert("RGB").resize((INPUT_SIZE, INPUT_SIZE), Image.BILINEAR)
    arr = np.asarray(resized, dtype=np.float32) / 255.0
    arr = (arr - MEAN) / STD
    return np.ascontiguousarray(arr.transpose(2, 0, 1)[np.newaxis, ...])


def _fill_holes(mask: Image.Image, threshold: int = 128) -> Image.Image:
    """填充角色内部被打穿的暗区（兜帽内侧、鞋底等）。

    只有与图像边界连通的低 alpha 区才算真实背景。
    """
    from scipy import ndimage

    arr = np.asarray(mask)
    low = arr < threshold
    if not low.any():
        return mask
    labels, _ = ndimage.label(low)
    border = np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]])
    border_ids = np.unique(border[border != 0])
    holes = low & ~np.isin(labels, border_ids)
    if not holes.any():
        return mask
    out = arr.copy()
    out[holes] = 255
    return Image.fromarray(out, mode="L")


def postprocess(raw: np.ndarray, size: tuple[int, int]) -> Image.Image:
    mask = raw[0, 0]
    mask = (mask - mask.min()) / max(float(mask.max() - mask.min()), 1e-6)
    mask_img = Image.fromarray((mask * 255.0).astype(np.uint8), mode="L")
    mask_img = mask_img.resize(size, Image.BILINEAR)
    mask_img = _fill_holes(mask_img)
    return mask_img.filter(ImageFilter.GaussianBlur(radius=0.6))


def segment_bytes(compiled, input_layer, output_layer, source_bytes: bytes, size: int) -> Image.Image:
    """返回与 size×size 对齐的 L 模式 mask（255=主体）。"""
    original = Image.open(BytesIO(source_bytes))
    feed = preprocess(original)
    raw = compiled([feed])[output_layer]
    # Match artgen.sourceanim._fit: preserve aspect ratio and center the mask,
    # rather than stretching a portrait mask across a square canvas.
    scale = min(size / original.width, size / original.height)
    fitted_size = (max(1, round(original.width * scale)), max(1, round(original.height * scale)))
    fitted = postprocess(raw, fitted_size)
    canvas = Image.new("L", (size, size), 0)
    canvas.paste(fitted, ((size - fitted.width) // 2, (size - fitted.height) // 2))
    return canvas
