"""Shared server plumbing for the standalone bridges in server/bridges/."""
import errno
import logging
import socketserver
import sys

DISCONNECT_WINERRORS = (10053, 10054)
DISCONNECT_ERRNOS = (errno.EPIPE, errno.ECONNRESET, errno.ECONNABORTED)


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
