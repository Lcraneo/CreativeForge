"""Offline tests for the challenge-one local AI boundary.

These tests must not import OpenVINO, download weights, or access the network.
Run with: ``python -m unittest studio.backend.tests.test_local_ai_contract -v``
"""

import unittest
from dataclasses import dataclass
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from studio.backend.local_ai.config import load_config
from studio.backend.local_ai.manager import (
    LocalAIManager,
    LocalAIUnavailable,
    SegmentationResult,
)
from studio.backend.local_ai.routes import build_local_ai_router


@dataclass
class _FakeSegmenter:
    model_name: str = "fake-u2net"
    device: str = "CPU"
    ready: bool = True

    def segment(self, image_bytes: bytes) -> SegmentationResult:
        return SegmentationResult(b"png:" + image_bytes, self.model_name, self.device, 7)


class LocalAIConfigTests(unittest.TestCase):
    def test_defaults_preserve_existing_hybrid_application(self):
        config = load_config({})
        self.assertEqual(config.mode, "hybrid")
        self.assertEqual(config.runtime, "openvino")
        self.assertEqual(config.device, "CPU")
        self.assertEqual(config.segment_model, "u2net")
        self.assertTrue(config.cloud_fallback)

    def test_local_mode_never_enables_cloud_fallback(self):
        config = load_config({"CF_AI_MODE": "local"})
        self.assertEqual(config.mode, "local")
        self.assertFalse(config.cloud_fallback)

    def test_invalid_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            load_config({"CF_AI_MODE": "silent-cloud-fallback"})


class LocalAIManagerTests(unittest.TestCase):
    def test_missing_runtime_is_reported_without_importing_it(self):
        manager = LocalAIManager(load_config({"CF_AI_MODE": "local"}))
        with mock.patch.object(manager, "_runtime_installed", return_value=False):
            status = manager.status()
        self.assertFalse(status["ready"])
        self.assertEqual(status["reason"], "runtime-not-installed")
        self.assertFalse(status["cloud_fallback"])

    def test_registered_provider_drives_status_and_inference(self):
        manager = LocalAIManager(load_config({"CF_AI_MODE": "local"}))
        manager.register_segmenter(_FakeSegmenter())
        self.assertTrue(manager.status()["ready"])
        result = manager.segment(b"input")
        self.assertEqual(result.png_bytes, b"png:input")
        self.assertEqual(result.model, "fake-u2net")

    def test_unavailable_provider_fails_instead_of_using_cloud(self):
        manager = LocalAIManager(load_config({"CF_AI_MODE": "local"}))
        with self.assertRaises(LocalAIUnavailable):
            manager.segment(b"input")


class LocalAIStatusRouteTests(unittest.TestCase):
    def test_status_contract_contains_no_model_path_or_secret(self):
        config = load_config(
            {
                "CF_AI_MODE": "local",
                "CF_LOCAL_AI_SEGMENT_MODEL_PATH": "C:/secret/models/u2net.onnx",
            }
        )
        manager = LocalAIManager(config)
        manager.register_segmenter(_FakeSegmenter())
        app = FastAPI()
        app.include_router(build_local_ai_router(manager))

        response = TestClient(app).get("/api/local-ai/status")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["mode"], "local")
        self.assertEqual(body["device"], "CPU")
        serialized = str(body).lower()
        self.assertNotIn("secret", serialized)
        self.assertNotIn("model_path", serialized)
        self.assertNotIn("api_key", serialized)


if __name__ == "__main__":
    unittest.main()
