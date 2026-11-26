import unittest
from unittest.mock import patch

import httpx

from studio.backend.model_service import service


class EditTransportRetryTests(unittest.TestCase):
    def test_download_failure_reuses_generated_image_instead_of_billing_again(self):
        response = httpx.Response(200, json={"output": {"choices": [{"message": {"content": [{"image": "https://image.test/result.png"}]}}]}},
                                  request=httpx.Request("POST", "https://api.test"))
        provider = service.ImageEditProvider({"api_key": "test-key", "edit_model": service.TURNAROUND_EDIT_MODEL})
        with patch.dict(service._image_cache, {}, clear=True), patch.object(service, "_save_image_cache"), \
             patch.object(service, "https_post", return_value=response) as post, \
             patch.object(provider, "_download", side_effect=[RuntimeError("SSL download failure"), "edit.png"]) as download:
            with self.assertRaises(RuntimeError):
                provider._edit_qwen("data:image/png;base64,source", "side and back")
            result = provider._edit_qwen("data:image/png;base64,source", "side and back")
            self.assertEqual(result["file"], "edit.png")
            self.assertEqual(post.call_count, 1)
            self.assertEqual(download.call_count, 2)
            self.assertFalse(service._image_cache)

    def test_image_download_uses_verified_compatibility_transport(self):
        import tempfile
        from pathlib import Path
        response = httpx.Response(200, content=b"image-bytes", request=httpx.Request("GET", "https://image.test"))
        with tempfile.TemporaryDirectory() as directory, patch.object(service, "GENERATED_DIR", directory), \
             patch.object(service, "https_get", return_value=response) as get:
            filename = service.ImageEditProvider({})._download("https://image.test")
            self.assertEqual((Path(directory) / filename).read_bytes(), b"image-bytes")
            get.assert_called_once_with("https://image.test", timeout=60)
