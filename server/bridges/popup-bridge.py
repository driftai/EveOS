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

logging.basicConfig(
    level=logging.INFO,
    format="[PopupBridge] %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger("PopupBridge")


class ReusableThreadingTCPServer(bridge_http.ReusableThreadingTCPServer):
    logger = logger


class BridgeHandler(bridge_http.BridgeHandlerBase):
    logger = logger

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

    @staticmethod
    def _extract_target_url(query):
        target = query.get("url")
        return str(target[0] or "").strip() if target else ""

    @staticmethod
    def _is_allowed_wikimedia_target(target_url):
        return bool(target_url) and proxy._is_wikimedia_request(target_url)

    def _send_target_error(self, target_url):
        self.send_json({
            "error": "Popup bridge only proxies wikipedia.org and wikimedia.org targets on /api/proxy",
            "url": target_url,
        }, HTTPStatus.FORBIDDEN)


def run_server(port):
    os.makedirs(LOG_DIR, exist_ok=True)
    if not any(isinstance(h, logging.FileHandler) for h in logger.handlers):
        logger.addHandler(logging.FileHandler(LOG_PATH, encoding="utf-8"))
    return bridge_http.serve_bridge(
        ReusableThreadingTCPServer, BridgeHandler, port, PROJECT_ROOT,
        "EveOS Popup Standalone Bridge",
        (f"View:    http://127.0.0.1:{port}/api/popup-view?url=...",
         f"Proxy:   http://127.0.0.1:{port}/api/popup-resource?url=...",
         f"WMF:     http://127.0.0.1:{port}/api/proxy?url=...",
         f"Search:  http://127.0.0.1:{port}/api/wikipedia/search?q=...",
         f"Status:  http://127.0.0.1:{port}/api/status",
         "Scope:   Popup rendering plus Wikimedia transport from file://"),
        "Popup bridge",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="EveOS standalone popup bridge")
    parser.add_argument("port", nargs="?", type=int, default=DEFAULT_PORT, help=f"HTTP port (default: {DEFAULT_PORT})")
    args = parser.parse_args()
    sys.exit(run_server(args.port))
