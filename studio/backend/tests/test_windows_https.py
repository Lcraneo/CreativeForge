import subprocess
import unittest
from unittest.mock import patch

import httpx

from studio.backend.model_service import windows_https as transport


class WindowsHttpsTests(unittest.TestCase):
    def test_credentials_and_payload_use_stdin_and_cert_verification_stays_enabled(self):
        result = subprocess.CompletedProcess([], 0, b'{"ok":true}\nCF_HTTP_CODE:200', b'')
        with patch.object(transport.shutil, "which", return_value="curl.exe"), \
             patch.object(transport.subprocess, "run", return_value=result) as run:
            response = transport.request("POST", "https://api.example.test/v1", headers={"Authorization": "Bearer secret-key"},
                                         payload={"text": "character-private"}, timeout=20)
        self.assertEqual(response.status_code, 200)
        args, kwargs = run.call_args
        self.assertNotIn("secret-key", str(args))
        self.assertNotIn("character-private", str(args))
        config = kwargs["input"].decode()
        self.assertIn("secret-key", config)
        self.assertNotIn("insecure", config)
        self.assertNotIn("no-revoke", config)
        self.assertLessEqual(kwargs["timeout"], 25)

    def test_generic_http_errors_do_not_switch_transports(self):
        with patch.object(transport.httpx, "post", side_effect=httpx.ReadTimeout("slow")), \
             patch.object(transport, "request") as fallback:
            with self.assertRaises(httpx.ReadTimeout):
                transport.post_json("https://test", headers={}, json={}, timeout=1)
            fallback.assert_not_called()

    def test_only_known_eof_handshake_error_uses_windows_compatibility(self):
        response = httpx.Response(200)
        with patch.object(transport.httpx, "post", side_effect=httpx.ConnectError("[SSL: UNEXPECTED_EOF_WHILE_READING]")), \
             patch.object(transport.os, "name", "nt"), \
             patch.object(transport, "request", return_value=response) as fallback:
            self.assertIs(transport.post_json("https://test", headers={}, json={}, timeout=1), response)
            fallback.assert_called_once()

    def test_http_and_failed_curl_cannot_be_reported_as_success(self):
        with self.assertRaises(ValueError):
            transport.request("GET", "http://test")
        with patch.object(transport.shutil, "which", return_value="curl.exe"), \
             patch.object(transport.subprocess, "run", return_value=subprocess.CompletedProcess([], 35, b'', b'TLS error')):
            with self.assertRaises(httpx.ConnectError):
                transport.request("GET", "https://test")

    def test_offline_crl_retry_is_limited_to_anonymous_oss_downloads(self):
        offline = subprocess.CompletedProcess([], 35, b'', b'CRYPT_E_REVOCATION_OFFLINE')
        ok = subprocess.CompletedProcess([], 0, b'image\nCF_HTTP_CODE:200', b'')
        with patch.object(transport.shutil, "which", return_value="curl.exe"), \
             patch.object(transport.subprocess, "run", side_effect=[offline, ok]) as run:
            self.assertEqual(transport.request("GET", "https://bucket.oss-accelerate.aliyuncs.com/a.png").content, b'image')
            self.assertIn("--ssl-revoke-best-effort", run.call_args.args[0])
        for url, headers in [("https://api.example.test/a", {}),
                             ("https://bucket.oss-accelerate.aliyuncs.com/a", {"Authorization": "Bearer secret"})]:
            with patch.object(transport.shutil, "which", return_value="curl.exe"), \
                 patch.object(transport.subprocess, "run", return_value=offline) as run:
                with self.assertRaises(httpx.ConnectError):
                    transport.request("GET", url, headers=headers)
                self.assertEqual(run.call_count, 1)
