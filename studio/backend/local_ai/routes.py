"""本地 AI 状态接口：不返回密钥、绝对路径、用户目录。"""

from fastapi import APIRouter, HTTPException

from .config import (
    image_generation_settings,
    local_image_model_status,
    local_text_model_status,
    local_torch_image_model_status,
)
from .manager import get_manager


def build_local_ai_router(manager=None) -> APIRouter:
    router = APIRouter(prefix="/api/local-ai", tags=["local-ai"])
    active = manager or get_manager()

    @router.get("/status")
    def local_ai_status():
        status = active.status()
        image = image_generation_settings()
        image_model = local_image_model_status()
        torch_model = local_torch_image_model_status()
        openvino_ready = bool(image_model.get("ready"))
        torch_ready = bool(torch_model.get("ready"))
        status["image_generation"] = {
            "configured": bool(image.get("enabled")) or openvino_ready or torch_ready,
            "ready": openvino_ready or torch_ready,
            "provider": "local",
            "engine": (
                "torch-cuda" if torch_ready else "openvino" if openvino_ready else None
            ),
            "model": (
                torch_model.get("model")
                if torch_ready
                else image_model.get("model") or image.get("model")
            )
            or None,
            "format": (
                torch_model.get("format") if torch_ready else image_model.get("format")
            ),
            "missing": (
                []
                if openvino_ready or torch_ready
                else [
                    *image_model.get("missing", []),
                    *torch_model.get("missing", []),
                ]
            ),
            "openvino_ready": openvino_ready,
            "torch_ready": torch_ready,
        }
        text_model = local_text_model_status()
        status["text_enhancement"] = {
            "configured": True,
            "ready": text_model.get("ready", False),
            "provider": "local",
            "model": text_model.get("model"),
            "format": text_model.get("format"),
            "missing": text_model.get("missing", []),
        }
        return status

    @router.post("/release")
    def release_local_models():
        """Release loaded local models for memory-constrained demo machines."""

        if active.busy:
            raise HTTPException(status_code=409, detail="本地 AI 正在处理任务，完成后再释放模型")
        active.release()
        from .image_generation import local_image_loaded, reset_local_image_generator
        from .text_generation import local_text_loaded, reset_text_generator
        from .torch_image_generation import reset_torch_image_generator, torch_image_loaded

        # Query singleton state without constructing a generator. Calling the
        # getter here would load a multi-GB model merely to release it.
        image_was_loaded = local_image_loaded()
        text_was_loaded = local_text_loaded()
        torch_image_was_loaded = torch_image_loaded()
        reset_local_image_generator()
        reset_text_generator()
        reset_torch_image_generator()
        return {
            "status": "released",
            "busy": active.busy,
            "image_was_loaded": image_was_loaded,
            "text_was_loaded": text_was_loaded,
            "torch_image_was_loaded": torch_image_was_loaded,
        }

    return router
