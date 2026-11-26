from gimport.manifest.schema import validate_manifest


class RuntimeValidator:
    """Post-import validation: resource integrity, animation integrity and
    engine compatibility."""

    PASS_SCORE = 0.9

    def check(self, result):
        checks = []

        manifest = result.get("manifest", {})
        resources = manifest.get("resources", {})
        for key in ("texture", "animation", "prefab"):
            checks.append(
                {
                    "name": "resource:{}".format(key),
                    "passed": bool(resources.get(key)),
                    "detail": resources.get(key),
                }
            )

        contract = validate_manifest(manifest)
        checks.append(
            {
                "name": "manifest:contract",
                "passed": contract["valid"],
                "detail": contract["missing"],
            }
        )

        atlas_frames = result.get("atlas", {}).get("atlas", {}).get("frames", [])
        checks.append(
            {
                "name": "animation:frame_count",
                "passed": len(atlas_frames) > 0,
                "detail": len(atlas_frames),
            }
        )

        clip = result.get("animation", {})
        loop = clip.get("clip", {}).get("loop", clip.get("animation", {}).get("loop"))
        checks.append({"name": "animation:loop", "passed": isinstance(loop, bool), "detail": loop})

        engine_export = result.get("engine", {})
        checks.append(
            {
                "name": "engine:{}".format(engine_export.get("engine", "unknown")),
                "passed": bool(engine_export.get("resources")),
                "detail": engine_export.get("layout"),
            }
        )

        from core.evidence import check_frames

        media = check_frames(
            result.get("source_frames", []),
            action=result.get("source_action", "idle"),
            loop=result.get("source_loop"),
        )
        checks.append(
            {
                "name": "source:decoded_frames",
                "passed": media["status"] in {"PASS", "WARN"},
                "detail": media,
            }
        )
        return {
            "status": "NOT_EVALUATED" if all(c["passed"] for c in checks) else "FAIL",
            "structure_status": "PASS" if all(c["passed"] for c in checks) else "FAIL",
            "engine_status": "NOT_EVALUATED",
            "method": "manifest-and-source-checks",
            "metric_version": "media-v1",
            "score": None,
            "metrics": {
                "checks": checks,
                "engine_runtime": "NOT_EVALUATED",
                "source": media.get("metrics", {}),
            },
            "thresholds": media.get("thresholds", {}),
            "input_sha256": media.get("input_sha256", []),
            "issues": [
                "{}: {}".format(
                    c["name"],
                    "; ".join(media["issues"])
                    if c["name"] == "source:decoded_frames" else c.get("detail"),
                )
                for c in checks if not c["passed"]
            ],
            "checks": checks,
        }
