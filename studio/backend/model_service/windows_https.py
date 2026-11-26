"""Verified Windows HTTPS transport for OpenSSL EOF handshake failures.

Credentials and request bodies travel through stdin, never process arguments
or temporary files. curl retains certificate verification and a total deadline.
"""
import json
import os
import shutil
import subprocess
import time
import logging
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger(__name__)


def tls_eof(exc):
    return os.name == "nt" and "UNEXPECTED_EOF_WHILE_READING" in str(exc)


def request(method, url, *, headers=None, payload=None, timeout=60):
    if urlsplit(url).scheme != "https":
        raise ValueError("Windows compatibility transport requires HTTPS")
    executable = shutil.which("curl.exe")
    if not executable:
        raise RuntimeError("Windows HTTPS compatibility transport is unavailable")
    quote = lambda value: json.dumps(str(value), ensure_ascii=False)
    config = ["silent", "show-error", "location", "max-redirs = 3", 'proto = "=https"', 'proto-redir = "=https"',
              "url = " + quote(url), "request = " + quote(method),
              "max-time = " + str(float(timeout)), "connect-timeout = 15",
              'write-out = "\\nCF_HTTP_CODE:%{http_code}"']
    for key, value in (headers or {}).items():
        config.append("header = " + quote(f"{key}: {value}"))
    if payload is not None:
        config.append("data-binary = " + quote(json.dumps(payload, ensure_ascii=False)))
    started = time.monotonic()

    def run(extra=(), budget=timeout):
        data = "\n".join(config + ["max-time = " + str(float(budget))]) + "\n"
        return subprocess.run([executable, *extra, "--config", "-"], input=data.encode("utf-8"),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=float(budget) + 5,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    result = run()
    host = urlsplit(url).hostname or ""
    # Windows' offline CRL lookup is different from a revoked/untrusted cert.
    # Limit best-effort revocation to anonymous downloads from Alibaba OSS,
    # and only after this exact error. Chain and hostname checks remain on.
    if (result.returncode == 35 and b"CRYPT_E_REVOCATION_OFFLINE" in result.stderr
            and method.upper() == "GET" and ".oss-" in host and host.endswith(".aliyuncs.com")
            and not any(key.lower() == "authorization" for key in (headers or {}))):
        remaining = float(timeout) - (time.monotonic() - started)
        if remaining > 1:
            logger.warning("OSS download: CRL lookup offline; certificate chain/hostname checks retained")
            result = run(("--ssl-revoke-best-effort",), remaining)
    if result.returncode:
        raise httpx.ConnectError(f"Windows HTTPS request failed (curl exit {result.returncode})")
    body, marker, status = result.stdout.rpartition(b"\nCF_HTTP_CODE:")
    if not marker or len(status) != 3 or not status.isdigit():
        raise httpx.ConnectError("Windows HTTPS returned an invalid status")
    return httpx.Response(int(status), content=body, request=httpx.Request(method, url))


def post_json(url, *, headers, json, timeout):
    try:
        return httpx.post(url, headers=headers, json=json, timeout=timeout)
    except httpx.ConnectError as exc:
        if not tls_eof(exc):
            raise
        return request("POST", url, headers=headers, payload=json, timeout=timeout)


def get(url, *, headers=None, timeout=30):
    try:
        return httpx.get(url, headers=headers, timeout=timeout)
    except httpx.ConnectError as exc:
        if not tls_eof(exc):
            raise
        return request("GET", url, headers=headers, timeout=timeout)
