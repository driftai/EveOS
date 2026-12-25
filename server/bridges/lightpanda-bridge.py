#!/usr/bin/env python3
"""
Standalone Lightpanda bridge for EveOS.

Exposes only the Lightpanda endpoints needed by the HTML app so the user can
run it on demand without the full EveOS backend.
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

from server_modules import lightpanda
from server_modules import bridge_http
from server_modules import proxy

DEFAULT_PORT = 3037

logging.basicConfig(
    level=logging.INFO,
    format="[LightpandaBridge] %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger("LightpandaBridge")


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
        if parsed.path == "/api/lightpanda":
            lightpanda.handle_lightpanda_fetch(self, query)
            return
        self.send_json(b'{"error":"Unknown POST endpoint"}', HTTPStatus.NOT_FOUND)

    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == "/api/status":
            self.send_json({
                "status": "ok",
                "service": "lightpanda-bridge",
                "lightpandaAvailable": bool(lightpanda.is_lightpanda_available()),
                "port": self.server.server_address[1],
            })
            return
        if parsed.path == "/api/proxy":
            proxy.handle_proxy_request(self, query)
            return
        if parsed.path == "/api/lightpanda":
            lightpanda.handle_lightpanda_fetch(self, query)
            return
        self.send_json(b'{"error":"Unknown GET endpoint"}', HTTPStatus.NOT_FOUND)


def run_server(port):
    return bridge_http.serve_bridge(
        ReusableThreadingTCPServer, BridgeHandler, port, PROJECT_ROOT,
        "EveOS Lightpanda Standalone Bridge",
        (f"Local:   http://127.0.0.1:{port}/api/lightpanda?url=...",
         f"Status:  http://127.0.0.1:{port}/api/status",
         f"Binary:  {lightpanda._lightpanda_binary_path()}"),
        "Lightpanda bridge",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="EveOS standalone Lightpanda bridge")
    parser.add_argument("port", nargs="?", type=int, default=DEFAULT_PORT, help=f"HTTP port (default: {DEFAULT_PORT})")
    args = parser.parse_args()
    sys.exit(run_server(args.port))
