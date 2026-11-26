import io
import json
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageOps

from studio.backend.animation_service import facing_guard as guard
from studio.backend.animation_service.service import AnimationService, collect_ai_strips
from studio.backend.animation_service.playtest_strip import cache_names


class FacingGuardTests(unittest.TestCase):
    def setUp(self):
        image = Image.new("RGBA", (48, 80), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((12, 2, 24, 16), fill="#623819")
        draw.rectangle((24, 8, 30, 12), fill="#d19c79")
        draw.rectangle((15, 20, 25, 74), fill="#504060")
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        self.source = buffer.getvalue()
        self.frames = [(48, 80, image.tobytes())] * 4

    def verdict(self, count=4):
        return {"frames": [
            {"index": i, "same_head_facing": True, "same_body_facing": True,
             "back_to_camera": False, "head_clipped": False, "feet_clipped": False, "uncertain": False}
            for i in range(count)
        ]}

    def inspect(self, verdict):
        with patch.object(guard, "local_reference_check", return_value={}), patch("studio.backend.model_service.service.VisionChatProvider.chat",
                   return_value={"content": json.dumps(verdict)}):
            return guard.validate(self.frames, self.source, {}, "walk", "side", "right")

    def test_local_mirror_gate_rejects_a_turn_even_if_vision_would_approve(self):
        source = Image.new("RGBA", (48, 80), "white")
        draw = ImageDraw.Draw(source)
        draw.rectangle((12, 2, 24, 16), fill="#623819")
        draw.rectangle((24, 8, 30, 12), fill="#d19c79")
        draw.rectangle((15, 20, 25, 74), fill="#504060")
        frame = (48, 80, source.tobytes())
        self.assertGreater(guard.local_reference_check([frame] * 4, source)["mirror_margin_min"], 3)
        reversed_frame = (48, 80, ImageOps.mirror(source).tobytes())
        with self.assertRaises(guard.FacingValidationError):
            guard.local_reference_check([frame, frame, reversed_frame, frame], source)

    def test_uniform_side_facing_is_approved(self):
        check = self.inspect(self.verdict())
        self.assertEqual(check["frames_checked"], 4)
        self.assertTrue(check["passed"])

    def test_one_turned_frame_blocks_the_entire_animation(self):
        for field, value in (("same_head_facing", False), ("same_body_facing", False),
                             ("back_to_camera", True), ("head_clipped", True), ("feet_clipped", True)):
            with self.subTest(field=field):
                verdict = self.verdict()
                verdict["frames"][2][field] = value
                with self.assertRaises(guard.FacingValidationError):
                    self.inspect(verdict)

    def test_missing_duplicate_low_confidence_and_wrong_source_are_rejected(self):
        bad = [self.verdict(count=3), self.verdict(), self.verdict(), self.verdict()]
        bad[1]["frames"][2]["index"] = 1
        bad[2]["frames"][2]["uncertain"] = True
        bad[3]["frames"][2]["same_head_facing"] = "true"
        for verdict in bad:
            with self.assertRaises(guard.FacingValidationError):
                self.inspect(verdict)

    def test_inspection_failure_is_not_success(self):
        with patch("studio.backend.model_service.service.VisionChatProvider.chat", side_effect=TimeoutError):
            with self.assertRaises(guard.FacingValidationError):
                guard.validate(self.frames, self.source, {}, "run", "side", "right")

    def test_legacy_cache_is_blocked_everywhere_until_reviewed(self):
        meta = {"id": "old", "source": "video", "asset_id": "person", "requested_action": "walk",
                "view": "side", "created_at": 1, "frame_urls": ["/api/animation/f.png"] * 4}
        with tempfile.TemporaryDirectory() as directory:
            from pathlib import Path
            path = Path(directory) / "old.json"
            path.write_text(json.dumps(meta))
            (Path(directory) / "f.png").write_bytes(self.source)
            service = AnimationService(directory)
            self.assertEqual(collect_ai_strips(directory, "person", ["walk"]), {})
            self.assertEqual(service.existing_ai_actions("person"), set())
            self.assertEqual(service.animations_for_asset("person"), [])
            self.assertEqual(cache_names(meta), [])
            meta["facing_validation"] = self.inspect(self.verdict())
            path.write_text(json.dumps(meta))
            self.assertIn("walk", collect_ai_strips(directory, "person", ["walk"]))
            self.assertEqual(service.existing_ai_actions("person"), {"walk"})
            self.assertEqual(len(service.animations_for_asset("person")), 1)

    def test_human_facing_review_can_release_failed_automatic_gate(self):
        meta = {
            "source": "video",
            "requested_action": "run",
            "facing_validation": {"version": guard.VERSION, "passed": False},
            "human_facing_review": {"approved": True},
        }
        self.assertTrue(guard.approved(meta))
        meta["human_facing_review"]["approved"] = False
        self.assertFalse(guard.approved(meta))

    def test_generation_persists_rejected_frames_for_human_review(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(AnimationService, "_crop_to_subject", return_value=(self.source, None)), \
             patch("studio.backend.animation_service.service.generate_video_with_policy", return_value=(b"video", "flash")), \
             patch.object(AnimationService, "_slice_video", return_value=(self.frames, {})), \
             patch("studio.backend.animation_service.service.validate_facing", side_effect=guard.FacingValidationError("turned")), \
              patch.object(AnimationService, "_persist", return_value={}) as persist, \
             patch("artgen.compose_animation", return_value={
                 "frames": [Image.new("RGBA", (384, 384), "white").tobytes()] * 4,
                 "gif": b"gif", "sheet": b"sheet", "action": "walk", "fps": 12,
                 "duration": 1.0, "frame_count": 4, "size": 384, "loop": True,
                 "style": {}, "character": {}, "consistency": {}, "per_frame": [],
                 "sheet_size": [1536, 384],
             }):
            result = AnimationService(directory).create_video(
                self.source, {}, action="walk", view="side", equipment_aware=False
            )
            self.assertTrue(result["facing_validation"]["passed"] is False)
            self.assertTrue(result["human_review_required"])
            persist.assert_called_once()

    def test_absolute_view_labels_are_not_used_to_reject_the_reference(self):
        verdict = self.verdict()
        verdict["source_facing"] = "left"  # VLM camera/view convention is not playback direction.
        self.assertTrue(self.inspect(verdict)["passed"])

    def test_batch_rejection_retains_preview_instead_of_failing_on_missing_facing(self):
        from pathlib import Path
        image = Image.open(io.BytesIO(self.source)).convert("RGBA").resize((384, 384))
        frames = [(384, 384, image.tobytes())] * 4
        with tempfile.TemporaryDirectory() as directory, \
             patch("studio.backend.animation_service.service.generate_video_with_policy", return_value=(b"cached", "flash")), \
             patch.object(AnimationService, "_slice_video", return_value=frames), \
             patch("studio.backend.animation_service.service.validate_facing", side_effect=guard.FacingValidationError("turned")), \
             patch("studio.backend.animation_service.service._persist_tasks"), \
             patch.object(AnimationService, "_upload_persisted"):
            service = AnimationService(directory)
            service.action_batches = {"test": {"tasks": [{"action": "run", "status": "pending"}]}}
            service._run_action_batch("test", "person", {"side": self.source},
                                      {"equipment_aware": False}, ["run"],
                                      views_by_action={"run": "side"}, facing_by_view={"side": "right"})
            task = service.action_batches["test"]["tasks"][0]
            self.assertEqual(task["status"], "done", task)
            self.assertTrue(task["facing_review_required"])
            meta = json.loads((Path(directory) / (task["animation_id"] + ".json")).read_text(encoding="utf-8"))
            self.assertEqual(meta["source_facing"], "right")
            self.assertFalse(guard.approved(meta))
            self.assertEqual(service.review_candidates("person", ["run"])[0]["animation_id"], meta["id"])

    def test_jump_reference_reserves_headroom_and_keeps_rightward_source(self):
        from studio.backend.animation_service.service import prepare_motion_reference
        source = Image.new("RGB", (100, 200), "white")
        ImageDraw.Draw(source).rectangle((40, 5, 70, 195), fill="black")
        buffer = io.BytesIO(); source.save(buffer, "PNG")
        padded = Image.open(io.BytesIO(prepare_motion_reference(buffer.getvalue(), "jump")))
        import numpy as np
        ys, xs = np.where(np.asarray(padded).min(2) < 100)
        self.assertGreater(ys.min(), 40)
        self.assertLess(ys.max(), 190)
        self.assertEqual(prepare_motion_reference(buffer.getvalue(), "walk"), buffer.getvalue())

    def test_clean_front_replaces_scene_for_animation_without_changing_side(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / "scene.png"
            front = Path(directory) / "front.png"
            side = Path(directory) / "side.png"
            original.write_bytes(b"scene")
            front.write_bytes(b"person only")
            side.write_bytes(self.source)
            asset = {"image": {"path": str(original)}, "design_views": {
                "front": {"path": str(front), "character_only": True},
                "side": {"path": str(side), "facing": "right"}}}
            service = AnimationService(directory)
            self.assertEqual(service._asset_render(asset, "front"), b"person only")
            self.assertEqual(service._asset_render(asset, "side"), self.source)
            self.assertEqual(asset["image"]["path"], str(original))

    def test_clean_front_blocks_old_scene_from_playback_and_export_only(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "frame.png").write_bytes(self.source)
            base = {"source": "video", "asset_id": "person", "frame_urls":
                    ["/api/animation/frame.png"] * 4}
            front = {**base, "id": "front", "view": "front", "requested_action": "idle"}
            side = {**base, "id": "side", "view": "side", "requested_action": "walk",
                    "facing_validation": {"version": guard.VERSION, "passed": True}}
            for meta in (front, side):
                (root / (meta["id"] + ".json")).write_text(json.dumps(meta))
            service = AnimationService(directory)
            service.invalidate_front_references("person")
            self.assertEqual(service.existing_ai_actions("person"), {"walk"})
            self.assertEqual([m["id"] for m in service.animations_for_asset("person")], ["side"])
            self.assertEqual(set(collect_ai_strips(directory, "person", ["idle", "walk"])), {"walk"})
            self.assertFalse(guard.approved(json.loads((root / "front.json").read_text(encoding="utf-8"))))


if __name__ == "__main__":
    unittest.main()
