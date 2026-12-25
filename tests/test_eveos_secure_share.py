"""Behavioral contract tests for tools/batch/eveos-secure-share.py."""
from __future__ import annotations

import http.client
import http.server
import importlib.util
import json
import socket
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "tools" / "batch" / "eveos-secure-share.py"


def _load_share_module():
    spec = importlib.util.spec_from_file_location("eveos_secure_share_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _EchoUpstream(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _reply(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length).decode("utf-8") if length else ""
        payload = json.dumps({
            "method": self.command,
            "path": self.path,
            "shareHeader": self.headers.get("X-EveOS-Share", ""),
            "cookie": self.headers.get("Cookie", ""),
            "body": body,
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def do_GET(self): self._reply()
    def do_HEAD(self): self._reply()
    def do_POST(self): self._reply()


class SecureShareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load_share_module()
        cls.token = "tok_0123456789abcdef0123456789abcdef"
        cls.upstream = cls.mod.ShareServer(("127.0.0.1", 0), _EchoUpstream)
        cls.up_port = cls.upstream.server_address[1]
        cls.up_thread = threading.Thread(target=cls.upstream.serve_forever, daemon=True)
        cls.up_thread.start()

        cls.router = cls.mod.ShareServer(("127.0.0.1", 0), cls.mod.Router)
        cls.router_port = cls.router.server_address[1]
        origin_url = f"http://127.0.0.1:{cls.up_port}"
        cls.router.settings = {
            "origin": origin_url,
            "origin_parts": cls.mod.urlsplit(origin_url),
            "token": cls.token,
            "service": cls.mod.clean_service("AudioFlix! Main"),
        }
        cls.router_thread = threading.Thread(target=cls.router.serve_forever, daemon=True)
        cls.router_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.router.shutdown()
        cls.router.server_close()
        cls.upstream.shutdown()
        cls.upstream.server_close()

    def _request(self, method: str, path: str, headers: dict | None = None, body: bytes | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.router_port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            res = conn.getresponse()
            return res.status, dict(res.getheaders()), res.read()
        finally:
            conn.close()

    def test_helpers_sanitize_service_and_strip_access_query(self):
        self.assertEqual(self.mod.clean_service("Watch-Fusion_1!"), "watch-fusion_1")
        self.assertEqual(self.mod.clean_service("!!!"), "eveos")
        self.assertEqual(self.mod.strip_access("/app?a=1&access=secret&b=2#top"), "/app?a=1&b=2#top")
        self.assertEqual(self.mod.strip_access("/?access=secret"), "/")

    def test_health_endpoint_is_accessible_without_token(self):
        status, headers, raw = self._request("GET", "/__eveos_share_health")
        self.assertEqual(status, 200)
        data = json.loads(raw.decode("utf-8"))
        self.assertTrue(data["ok"])
        self.assertEqual(data["service"], "eveos-secure-share")
        self.assertEqual(headers.get("Cache-Control"), "no-store")

    def test_unauthenticated_request_is_denied_and_valid_access_sets_cookie(self):
        status, headers, raw = self._request("GET", "/api/state")
        self.assertEqual(status, 401)
        self.assertIn(b"Access link required", raw)
        self.assertEqual(headers.get("Cache-Control"), "no-store")

        status, headers, raw = self._request("GET", f"/api/state?view=1&access={self.token}")
        self.assertEqual(status, 303)
        self.assertEqual(headers.get("Location"), "/api/state?view=1")
        cookie_hdr = headers.get("Set-Cookie", "")
        self.assertIn(f"eveos_share_audioflixmain={self.token}", cookie_hdr)
        self.assertIn("HttpOnly", cookie_hdr)
        self.assertIn("SameSite=None", cookie_hdr)
        self.assertEqual(raw, b"")

    def test_cookie_auth_forwards_requests_and_strips_share_cookie(self):
        cookie = f"eveos_share_audioflixmain={self.token}; app_theme=dark"
        status, headers, raw = self._request("POST", "/api/echo?x=9", headers={"Cookie": cookie}, body=b"hello")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-EveOS-Selective-Share"), "audioflixmain")
        echoed = json.loads(raw.decode("utf-8"))
        self.assertEqual(echoed["method"], "POST")
        self.assertEqual(echoed["path"], "/api/echo?x=9")
        self.assertEqual(echoed["shareHeader"], "1")
        self.assertEqual(echoed["cookie"], "app_theme=dark")
        self.assertEqual(echoed["body"], "hello")

    def test_rejects_chunked_encoding_and_reports_502_for_unreachable_origin(self):
        cookie = f"eveos_share_audioflixmain={self.token}"
        status, _, _ = self._request("POST", "/api/chunked", headers={"Cookie": cookie, "Transfer-Encoding": "chunked"})
        self.assertEqual(status, 411)

        dead_port = _free_port()
        dead_router = self.mod.ShareServer(("127.0.0.1", 0), self.mod.Router)
        dead_router.settings = {
            "origin": f"http://127.0.0.1:{dead_port}",
            "origin_parts": self.mod.urlsplit(f"http://127.0.0.1:{dead_port}"),
            "token": self.token,
            "service": "deadsvc",
        }
        t = threading.Thread(target=dead_router.serve_forever, daemon=True)
        t.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", dead_router.server_address[1], timeout=10)
            try:
                conn.request("GET", "/api/down", headers={"Cookie": f"eveos_share_deadsvc={self.token}"})
                res = conn.getresponse()
                payload = json.loads(res.read().decode("utf-8"))
                self.assertEqual(res.status, 502)
                self.assertFalse(payload["ok"])
            finally:
                conn.close()
        finally:
            dead_router.shutdown()
            dead_router.server_close()


if __name__ == "__main__":
    unittest.main()
