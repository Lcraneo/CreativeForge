"""Measure local CLIP prompt lengths without loading the image model."""

from functools import lru_cache
import logging
from pathlib import Path

from .config import image_model_dir, torch_image_model_dir

logger = logging.getLogger(__name__)


@lru_cache(maxsize=4)
def _clip_tokenizers(pipeline: Path):
    from transformers import CLIPTokenizer

    return tuple(
        CLIPTokenizer.from_pretrained(str(folder), local_files_only=True, verbose=False)
        for name in ("tokenizer", "tokenizer_2")
        if (folder := pipeline / name).is_dir()
    )


def local_image_token_counter(engine, native_status, torch_status):
    """Return a counter using the largest count across the installed encoders."""
    if engine == "torch-cuda":
        root, status = torch_image_model_dir(), torch_status
    elif engine == "openvino":
        root, status = image_model_dir(), native_status
    else:
        return None  # A configured gateway may not use CLIP.
    pipeline = root / status["pipeline_dir_name"] if status.get("pipeline_dir_name") else root
    if not (pipeline / "tokenizer" / "vocab.json").is_file():
        return None
    try:
        tokenizers = _clip_tokenizers(pipeline)
    except (ImportError, OSError, ValueError):
        logger.warning("Cannot read local CLIP tokenizer files from %s", pipeline)
        return None

    def count(text):
        return max(len(tokenizer.encode(text, add_special_tokens=False, verbose=False)) for tokenizer in tokenizers)

    return count
