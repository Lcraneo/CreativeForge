"""Upload-only character image intake for the tablet animation workflow."""

import hashlib
import io
import os
import time
import uuid
from typing import cast

from fastapi import APIRouter, File, HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD_BYTES = 12 * 1024 * 1024
SUPPORTED_FORMATS = {"PNG", "JPEG", "WEBP", "BMP", "GIF"}


def _normalize(data: bytes) -> tuple[bytes, dict]:
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("图片不能为空且大小不能超过 12 MB")
    try:
        with Image.open(io.BytesIO(data)) as opened:
            if opened.format not in SUPPORTED_FORMATS:
                raise ValueError("支持 PNG、JPEG、WebP、BMP 和 GIF 图片")
            if opened.width * opened.height > 24_000_000:
                raise ValueError("图片像素总量不能超过 2400 万")
            if min(opened.size) < 32:
                raise ValueError("图片宽高至少为 32 像素")
            image = ImageOps.exif_transpose(opened).convert("RGBA")
            original_size = list(image.size)
            image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
            alpha_min, alpha_max = cast(tuple[int, int], image.getchannel("A").getextrema())
            if alpha_max == 0:
                raise ValueError("图片完全透明，没有可见内容")
            output = io.BytesIO()
            image.save(output, "PNG")
            return output.getvalue(), {
                "width": image.width,
                "height": image.height,
                "original_size": original_size,
                "format": opened.format,
                "has_alpha": alpha_min < 255,
            }
    except (UnidentifiedImageError, OSError) as error:
        raise ValueError("图片无法解码或已损坏") from error


def build_character_router(runtime):
    router = APIRouter(prefix="/characters")

    @router.post("/upload", status_code=201)
    def upload_character(file: UploadFile = File(...)):
        from studio.backend import artifact_store
        from studio.backend.model_service.service import GENERATED_DIR

        try:
            payload = file.file.read(MAX_UPLOAD_BYTES + 1)
            data, dimensions = _normalize(payload)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        finally:
            file.file.close()

        digest = hashlib.sha256(data).hexdigest()
        filename = f"upload_{digest[:24]}.png"
        os.makedirs(GENERATED_DIR, exist_ok=True)
        path = os.path.join(GENERATED_DIR, filename)
        if not os.path.isfile(path):
            with open(path, "wb") as handle:
                handle.write(data)

        asset_id = "upload_" + uuid.uuid4().hex[:12]
        label = os.path.splitext(os.path.basename(file.filename or "人物图片"))[0][:100]
        image = {
            "file": filename,
            "url": "/api/generated/" + filename,
            "mime": "image/png",
            "provider": "upload",
            "model": "user-upload",
            "size": f"{dimensions['width']}x{dimensions['height']}",
            "width": dimensions["width"],
            "height": dimensions["height"],
        }
        asset = {
            "id": asset_id,
            "name": label,
            "type": "character",
            "role": "hero",
            "source": {"width": dimensions["width"], "height": dimensions["height"], "prompt": label, "ai_image": image},
            "image": image,
            "character_input": {**dimensions, "sha256": digest, "coverage": "auto"},
        }
        runtime.assets.save(asset)
        stamp = time.time()
        runtime.history.add({"id": asset_id, "task_id": asset_id, "asset_id": asset_id, "asset": asset, "goal": label, "name": label, "type": "character", "status": "uploaded", "created_at": stamp, "finished_at": stamp, "image": image, "character": {}, "scores": {}, "palette": []})
        artifact_store.upload_file(path)
        return asset

    return router
