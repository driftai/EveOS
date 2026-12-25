#!/usr/bin/env python3
"""
Standalone Wikimedia bridge for EveOS.

Provides a small CORS-safe local service that keeps Wikimedia/Wikipedia requests
policy-compliant while the UI itself still runs from file://.
"""

import argparse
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

from server_modules import bridge_http
from server_modules import proxy
from server_modules import wikipedia

DEFAULT_PORT = 3039

logging.basicConfig(
    level=logging.INFO,
    format="[WikimediaBridge] %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger("WikimediaBridge")


def _extract_target_url(query):
    target = query.get("url")
    return str(target[0] or "").strip() if target else ""


def _is_allowed_target(target_url):
    return bool(target_url) and proxy._is_wikimedia_request(target_url)


class ReusableThreadingTCPServer(bridge_http.ReusableThreadingTCPServer):
    logger = logger


class BridgeHandler(bridge_http.BridgeHandlerBase):
    logger = logger

    def do_POST(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == "/api/proxy":
            target_url = _extract_target_url(query)
            if not _is_allowed_target(target_url):
                self._send_target_error(target_url)
                return
            proxy.handle_proxy_post_request(self, query)
            return
        self.send_json(b'{"error":"Unknown POST endpoint"}', HTTPStatus.NOT_FOUND)

    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == "/api/status":
            self.send_json({
                "status": "ok",
                "service": "wikimedia-bridge",
                "bridgePort": self.server.server_address[1],
                "scope": ["wikipedia.org", "wikimedia.org"],
                "userAgent": proxy.WMF_USER_AGENT,
            })
            return
        if parsed.path == "/api/proxy":
            target_url = _extract_target_url(query)
            if not _is_allowed_target(target_url):
                self._send_target_error(target_url)
                return
            proxy.handle_proxy_request(self, query)
            return
        if parsed.path == "/api/wikipedia/search":
            wikipedia.handle_wikipedia_search(self, query)
            return
        self.send_json(b'{"error":"Unknown GET endpoint"}', HTTPStatus.NOT_FOUND)

    def _send_target_error(self, target_url):
        self.send_json({
            "error": "Wikimedia bridge only proxies wikipedia.org and wikimedia.org targets",
            "url": target_url,
        }, HTTPStatus.FORBIDDEN)


def run_server(port):
    return bridge_http.serve_bridge(
        ReusableThreadingTCPServer, BridgeHandler, port, PROJECT_ROOT,
        "EveOS Wikimedia Standalone Bridge",
        (f"Local:   http://127.0.0.1:{port}/api/proxy?url=...",
         f"Search:  http://127.0.0.1:{port}/api/wikipedia/search?q=...",
         f"Status:  http://127.0.0.1:{port}/api/status",
         "Scope:   wikipedia.org + wikimedia.org only"),
        "Wikimedia bridge",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="EveOS standalone Wikimedia bridge")
    parser.add_argument("port", nargs="?", type=int, default=DEFAULT_PORT, help=f"HTTP port (default: {DEFAULT_PORT})")
    args = parser.parse_args()
    sys.exit(run_server(args.port))
