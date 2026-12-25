"""Shared server plumbing for the standalone bridges in server/bridges/."""
import errno
from http import HTTPStatus
import http.server
import json
import logging
import os
import socketserver
import sys

DISCONNECT_WINERRORS = (10053, 10054)
DISCONNECT_ERRNOS = (errno.EPIPE, errno.ECONNRESET, errno.ECONNABORTED)
ALLOWED_ORIGIN_PREFIXES = ("http://localhost", "http://127.0.0.1", "https://localhost", "https://127.0.0.1")


class ReusableThreadingTCPServer(socketserver.ThreadingTCPServer):
    """Threaded server that logs a client hanging up as info instead of a traceback."""
    allow_reuse_address = True
    logger = logging.getLogger("Bridge")

    def handle_error(self, request, client_address):
        _exc_type, exc, _tb = sys.exc_info()
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)) or (
                isinstance(exc, OSError) and (getattr(exc, "winerror", None) in DISCONNECT_WINERRORS
                                              or exc.errno in DISCONNECT_ERRNOS)):
            self.logger.info("Client disconnected: %s", client_address)
            return
        super().handle_error(request, client_address)


class BridgeHandlerBase(http.server.BaseHTTPRequestHandler):
    """Shared CORS, JSON response, and logging plumbing for standalone EveOS bridges."""
    logger = logging.getLogger("Bridge")

    def end_headers(self):
        origin = (self.headers.get("Origin") or "").strip()
        lower = origin.lower()
        if (not origin) or lower == "null" or lower.startswith("file://") or any(
                lower == host or lower.startswith(host + ":") for host in ALLOWED_ORIGIN_PREFIXES):
            self.send_header("Access-Control-Allow-Origin", origin or "*")
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Requested-With")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(HTTPStatus.NO_CONTENT)
        self.end_headers()

    def send_json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload).encode("utf-8") if not isinstance(payload, (bytes, bytearray)) else payload
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        self.logger.info(fmt % args)


def serve_bridge(server_cls, handler_cls, port, project_root, title, details, stop_label):
    os.environ.setdefault("EVEOS_PROJECT_ROOT", project_root)
    try:
        with server_cls(("127.0.0.1", port), handler_cls) as httpd:
            print(f"[OK] {title}")
            print("  ------------------------------")
            for line in details:
                print(f"  {line}")
            print("  ------------------------------")
            print("  Press Ctrl+C to stop the bridge")
            httpd.serve_forever()
    except KeyboardInterrupt:
        print(f"\n[OK] {stop_label} stopped")
        return 0
    except Exception as exc:
        print(f"[ERROR] {stop_label} failed: {exc}")
        return 1
    return 0
