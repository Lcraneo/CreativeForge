REFERENCE_SIZE = 64.0


class AnimationEvaluator:
    """Writes the Animation Quality Score into CreativeAsset quality.animation."""

    def evaluate(self, anchors, motion_result, temporal_result):
        from core.evidence import report

        return report(
            "NOT_EVALUATED",
            "keypoint-metadata",
            issues=["Pixel evidence is required; keypoint hints alone do not validate animation"],
        )
