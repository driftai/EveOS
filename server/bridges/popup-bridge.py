#!/usr/bin/env python3
"""
Standalone popup bridge for EveOS.

This is the lightweight path for reliable in-site popup rendering from file://
without requiring the heavier Lightpanda or Camofox bridges.
"""

import argparse
import http.server
import json
import logging
import os
import sys
from http import HTTPStatus
from urllib.parse import parse_qs, urlparse

BRIDGE_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_DIR = os.path.dirname(BRIDGE_DIR)
PROJECT_ROOT = os.path.dirname(SERVER_DIR)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from server_modules import popup_viewer
from server_modules import bridge_http
from server_modules import proxy
from server_modules import wikipedia

DEFAULT_PORT = 3040
LOG_DIR = os.path.join(PROJECT_ROOT, "bin")
LOG_PATH = os.path.join(LOG_DIR, "popup_activity.log")

os.makedirs(LOG_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="[PopupBridge] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
    ],
)
logger = logging.getLogger("PopupBridge")


class ReusableThreadingTCPServer(bridge_http.ReusableThreadingTCPServer):
    logger = logger


class BridgeHandler(http.server.BaseHTTPRequestHandler):
    def end_headers(self):
        _o = (self.headers.get("Origin") or "").strip(); _lo = _o.lower()
        if (not _o) or _lo == "null" or _lo.startswith("file://") or any(_lo == _h or _lo.startswith(_h + ":") for _h in ("http://localhost", "http://127.0.0.1", "https://localhost", "https://127.0.0.1")):
            self.send_header("Access-Control-Allow-Origin", _o or "*")
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Requested-With")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(HTTPStatus.NO_CONTENT)
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        if parsed.path == "/api/status":
            body = json.dumps({
                "status": "ok",
                "service": "popup-bridge",
                "bridgePort": self.server.server_address[1],
                "scope": "External http(s) targets excluding localhost/private networks",
                "wikimediaTransport": True,
                "capabilities": [
                    "popup-view",
                    "popup-resource",
                    "wikimedia-proxy",
                    "wikipedia-search"
                ],
            }).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/proxy":
            target_url = self._extract_target_url(query)
            if not self._is_allowed_wikimedia_target(target_url):
                self._send_target_error(target_url)
                return
            proxy.handle_proxy_request(self, query)
            return

        if parsed.path == "/api/wikipedia/search":
            wikipedia.handle_wikipedia_search(self, query)
            return

        if parsed.path == "/api/popup-view" or parsed.path.startswith("/api/popup-view/"):
            popup_viewer.handle_popup_view(self, query)
            return

        if parsed.path == "/api/popup-resource" or parsed.path.startswith("/api/popup-resource/"):
            popup_viewer.handle_popup_resource_request(self, query)
            return

        self.send_response(HTTPStatus.NOT_FOUND)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"error":"Unknown GET endpoint"}')

    def do_POST(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        if parsed.path == "/api/proxy":
            target_url = self._extract_target_url(query)
            if not self._is_allowed_wikimedia_target(target_url):
                self._send_target_error(target_url)
                return
            proxy.handle_proxy_post_request(self, query)
            return

        if parsed.path == "/api/popup-resource" or parsed.path.startswith("/api/popup-resource/"):
            popup_viewer.handle_popup_resource_request(self, query)
            return

        self.send_response(HTTPStatus.NOT_FOUND)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"error":"Unknown POST endpoint"}')

    def log_message(self, fmt, *args):
        logger.info(fmt % args)

    @staticmethod
    def _extract_target_url(query):
        target = query.get("url")
        if not target:
            return ""
        return str(target[0] or "").strip()

    @staticmethod
    def _is_allowed_wikimedia_target(target_url):
        return bool(target_url) and proxy._is_wikimedia_request(target_url)

    def _send_target_error(self, target_url):
        self.send_response(HTTPStatus.FORBIDDEN)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        body = json.dumps({
            "error": "Popup bridge only proxies wikipedia.org and wikimedia.org targets on /api/proxy",
            "url": target_url,
        }).encode("utf-8")
        self.wfile.write(body)


def run_server(port):
    os.environ.setdefault("EVEOS_PROJECT_ROOT", PROJECT_ROOT)
    try:
        with ReusableThreadingTCPServer(("127.0.0.1", port), BridgeHandler) as httpd:
            print("[OK] EveOS Popup Standalone Bridge")
            print("  ------------------------------")
            print(f"  View:    http://127.0.0.1:{port}/api/popup-view?url=...")
            print(f"  Proxy:   http://127.0.0.1:{port}/api/popup-resource?url=...")
            print(f"  WMF:     http://127.0.0.1:{port}/api/proxy?url=...")
            print(f"  Search:  http://127.0.0.1:{port}/api/wikipedia/search?q=...")
            print(f"  Status:  http://127.0.0.1:{port}/api/status")
            print("  Scope:   Popup rendering plus Wikimedia transport from file://")
            print("  ------------------------------")
            print("  Press Ctrl+C to stop the bridge")
            httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[OK] Popup bridge stopped")
        return 0
    except Exception as exc:
        print(f"[ERROR] Popup bridge failed: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="EveOS standalone popup bridge")
    parser.add_argument("port", nargs="?", type=int, default=DEFAULT_PORT, help=f"HTTP port (default: {DEFAULT_PORT})")
    args = parser.parse_args()
    sys.exit(run_server(args.port))
