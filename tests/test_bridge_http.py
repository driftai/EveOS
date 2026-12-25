"""The standalone bridges share one server class: hang-ups are quiet, real errors still surface."""
import errno
import importlib.util
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BRIDGES = ('camofox', 'lightpanda', 'popup', 'wikimedia')


def load(name):
    spec = importlib.util.spec_from_file_location(name + '_bridge', ROOT / 'server/bridges' / f'{name}-bridge.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BridgeServer(unittest.TestCase):
    def test_every_bridge_uses_the_shared_server_with_its_own_logger(self):
        from server_modules import bridge_http
        for name in BRIDGES:
            with self.subTest(bridge=name):
                module = load(name)
                self.assertTrue(issubclass(module.ReusableThreadingTCPServer, bridge_http.ReusableThreadingTCPServer))
                self.assertIs(module.ReusableThreadingTCPServer.logger, module.logger)

    def test_hang_ups_are_logged_and_other_errors_reach_the_base_handler(self):
        from server_modules.bridge_http import ReusableThreadingTCPServer as Server
        server = Server.__new__(Server)
        server.logger = mock.Mock()
        hangups = (BrokenPipeError(), ConnectionResetError(), OSError(errno.ECONNABORTED, 'aborted'))
        for error in (*hangups, ValueError('real')):
            with self.subTest(error=type(error).__name__), mock.patch('sys.exc_info', return_value=(type(error), error, None)), \
                    mock.patch('socketserver.BaseServer.handle_error') as base:
                server.logger.reset_mock()
                server.handle_error(None, ('127.0.0.1', 1))
                self.assertEqual(base.called, isinstance(error, ValueError))
                self.assertEqual(server.logger.info.called, not isinstance(error, ValueError))

    def test_a_bridge_still_answers_its_file_origin_preflight(self):
        module = load('camofox')
        with module.ReusableThreadingTCPServer(('127.0.0.1', 0), module.BridgeHandler) as httpd:
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                request = urllib.request.Request(f'http://127.0.0.1:{httpd.server_address[1]}/api/camofox',
                                                 method='OPTIONS', headers={'Origin': 'null'})
                with opener.open(request, timeout=10) as response:
                    self.assertEqual((response.status, response.headers['Access-Control-Allow-Origin']), (204, 'null'))
            finally:
                httpd.shutdown()

    def test_consolidated_bridges_serve_status_and_json_404_via_shared_handler(self):
        import json, urllib.error
        from server_modules import bridge_http
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for name in ('camofox', 'lightpanda', 'wikimedia'):
            with self.subTest(bridge=name):
                module = load(name)
                self.assertTrue(issubclass(module.BridgeHandler, bridge_http.BridgeHandlerBase))
                with module.ReusableThreadingTCPServer(('127.0.0.1', 0), module.BridgeHandler) as httpd:
                    threading.Thread(target=httpd.serve_forever, daemon=True).start()
                    try:
                        base = f'http://127.0.0.1:{httpd.server_address[1]}'
                        with opener.open(base + '/api/status', timeout=10) as res:
                            payload = json.loads(res.read().decode('utf-8'))
                            self.assertEqual((res.status, payload['status'], payload['service']), (200, 'ok', f'{name}-bridge'))
                        with self.assertRaises(urllib.error.HTTPError) as err:
                            opener.open(base + '/api/does-not-exist', timeout=10)
                        self.assertEqual(err.exception.code, 404)
                        self.assertIn('error', json.loads(err.exception.read().decode('utf-8')))
                    finally:
                        httpd.shutdown()


if __name__ == '__main__':
    unittest.main()
