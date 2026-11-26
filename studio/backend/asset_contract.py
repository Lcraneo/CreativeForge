"""Source-artwork review revisions; no delivery/version-selection workflow."""

import copy
import hashlib
import json
import os

def digest_json(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def source_revision(asset):
    """Content identity excludes quality, selected animations and task state."""
    if not isinstance(asset, dict):
        return None
    source = copy.deepcopy(asset.get("source") or {})
    image = asset.get("image") or source.get("ai_image") or {}
    path = image.get("path") if isinstance(image, dict) else None
    if (not path or not os.path.isfile(path)) and isinstance(image, dict) and image.get("file"):
        from studio.backend.model_service.service import GENERATED_DIR

        path = os.path.join(GENERATED_DIR, os.path.basename(image["file"]))
    if path and os.path.isfile(path):
        with open(path, "rb") as handle:
            return "rev_" + hashlib.sha256(handle.read()).hexdigest()
    return "rev_" + digest_json(
        {"source": source, "image": image, "character": asset.get("character")}
    )



def adapt_asset(asset):
    if not isinstance(asset, dict):
        return asset
    result = copy.deepcopy(asset)
    revision = source_revision(result)
    result["revision_id"] = revision
    review = result.get("review")
    if isinstance(review, dict):
        review["stale"] = review.get("asset_revision") != revision
    for section in (result.get("quality") or {}).values():
        if isinstance(section, dict) and not section.get("method"):
            if section.get("status"):
                section["legacy_status"] = section["status"]
            if section.get("overall") is not None:
                section["legacy_overall"] = section.pop("overall")
            section.update(status="NOT_EVALUATED", evidence_kind="legacy_unverified")
    return result
