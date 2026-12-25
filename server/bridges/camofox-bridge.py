#!/usr/bin/env python3
"""
Standalone Camofox bridge for EveOS.

Starts the local camofox-browser server on demand and exposes a small CORS-safe
API that the file:// EveOS app can call directly.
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

from server_modules import camofox
from server_modules import bridge_http
from server_modules import proxy

DEFAULT_PORT = 3038

logging.basicConfig(
    level=logging.INFO,
    format="[CamofoxBridge] %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger("CamofoxBridge")


class ReusableThreadingTCPServer(bridge_http.ReusableThreadingTCPServer):
    logger = logger


class BridgeHandler(bridge_http.BridgeHandlerBase):
    logger = logger

    def do_POST(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == "/api/proxy":
            proxy.handle_proxy_post_request(self, query)
            return
        if parsed.path == "/api/camofox":
            camofox.handle_camofox_fetch(self, query)
            return
        self.send_json(b'{"error":"Unknown POST endpoint"}', HTTPStatus.NOT_FOUND)

    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == "/api/status":
            self.send_json({
                "status": "ok",
                "service": "camofox-bridge",
                "runtimeAvailable": bool(camofox.is_camofox_runtime_available()),
                "browserInstalled": bool(camofox.is_camofox_browser_installed()),
                "browserRoot": camofox._camofox_browser_root(),
                "bridgePort": self.server.server_address[1],
                "serverPort": camofox.current_camofox_server_port(),
            })
            return
        if parsed.path == "/api/proxy":
            proxy.handle_proxy_request(self, query)
            return
        if parsed.path == "/api/camofox":
            camofox.handle_camofox_fetch(self, query)
            return
        self.send_json(b'{"error":"Unknown GET endpoint"}', HTTPStatus.NOT_FOUND)


def run_server(port):
    return bridge_http.serve_bridge(
        ReusableThreadingTCPServer, BridgeHandler, port, PROJECT_ROOT,
        "EveOS Camofox Standalone Bridge",
        (f"Local:   http://127.0.0.1:{port}/api/camofox?url=...",
         f"Status:  http://127.0.0.1:{port}/api/status",
         f"Runtime: {camofox._runtime_root()}"),
        "Camofox bridge",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="EveOS standalone Camofox bridge")
    parser.add_argument("port", nargs="?", type=int, default=DEFAULT_PORT, help=f"HTTP port (default: {DEFAULT_PORT})")
    args = parser.parse_args()
    sys.exit(run_server(args.port))
