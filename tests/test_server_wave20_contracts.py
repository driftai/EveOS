"""Behavioral contracts for python-server.py, audioflix_bridge.py, and Gemini HTTP handler."""
from http import HTTPStatus
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ENV_SETUP_DIR = ROOT / 'server' / 'gemini-backend' / 'environment_setup'
if str(ENV_SETUP_DIR) not in sys.path:
    sys.path.insert(0, str(ENV_SETUP_DIR))

import http_server_request_handler as gemini_http
from server_modules import audioflix_bridge

_PY_SERVER_SPEC = importlib.util.spec_from_file_location('eveos_python_server_under_test', ROOT / 'server' / 'python-server.py')
py_server = importlib.util.module_from_spec(_PY_SERVER_SPEC)
_PY_SERVER_SPEC.loader.exec_module(py_server)


class _FakeHeaders(dict):
    def get(self, key, default=None):
        low = key.lower()
        for k, v in self.items():
            if k.lower() == low:
                return v
        return default


def _make_handler(cls, path='/', *, headers=None, body=b'', client_ip='127.0.0.1', port=8765):
    h = SimpleNamespace() if cls is object else object.__new__(cls)
    h.path = path
    h.headers = _FakeHeaders(headers or {})
    if body and 'Content-Length' not in h.headers:
        h.headers['Content-Length'] = str(len(body))
    h.rfile = io.BytesIO(body)
    h.wfile = io.BytesIO()
    h.client_address = (client_ip, 54321)
    h.server = SimpleNamespace(server_address=('127.0.0.1', port))
    h._status = None
    h._resp_headers = []
    h._errors = []
    h._ended = False
    h.send_response = lambda code, *_a: setattr(h, '_status', int(code))
    h.send_header = lambda k, v: h._resp_headers.append((k, v))
    h.end_headers = lambda: setattr(h, '_ended', True)
    h.send_error = lambda code, msg='': h._errors.append((int(code), msg))
    return h


class GeminiHttpRequestHandlerContracts(unittest.TestCase):
    def test_cors_static_resolution_head_get_options_and_server_control_post(self):
        with tempfile.TemporaryDirectory() as tmp:
            static = Path(tmp)
            (static / 'gemini_chat_interface.html').write_text('<h1>Gemini</h1>', encoding='utf-8')
            sub = static / 'sub'
            sub.mkdir()
            (sub / 'a&b.txt').write_text('hello', encoding='utf-8')

            with patch.object(gemini_http, 'STATIC_DIR', str(static)):
                # OPTIONS + CORS allow localhost and omit untrusted origin
                opt = _make_handler(gemini_http.CORSRequestHandler, '/', headers={'Origin': 'http://127.0.0.1:8765'})
                opt.do_OPTIONS()
                self.assertEqual(opt._status, 200)
                self.assertIn(('Access-Control-Allow-Origin', 'http://127.0.0.1:8765'), opt._resp_headers)

                bad_origin = _make_handler(gemini_http.CORSRequestHandler, '/status', headers={'Origin': 'https://evil.invalid'})
                bad_origin.do_HEAD()
                self.assertEqual(bad_origin._status, 200)
                self.assertFalse(any(k == 'Access-Control-Allow-Origin' for k, _ in bad_origin._resp_headers))

                # HEAD existing, missing, and path traversal blocked with 403
                h_ok = _make_handler(gemini_http.CORSRequestHandler, '/sub/a%26b.txt?v=1')
                h_ok.do_HEAD()
                self.assertEqual(h_ok._status, 200)

                h_miss = _make_handler(gemini_http.CORSRequestHandler, '/missing.js')
                h_miss.do_HEAD()
                self.assertEqual(h_miss._errors[0][0], 404)

                h_trav = _make_handler(gemini_http.CORSRequestHandler, '/../../outside.txt')
                h_trav.do_HEAD()
                self.assertEqual(h_trav._errors[0][0], 403)

                # GET /status, root default html, directory listing (escaped), file bytes, 404, 403
                g_status = _make_handler(gemini_http.CORSRequestHandler, '/status')
                g_status.do_GET()
                self.assertEqual(json.loads(g_status.wfile.getvalue())['status'], 'running')

                g_root = _make_handler(gemini_http.CORSRequestHandler, '/')
                g_root.do_GET()
                self.assertIn(b'<h1>Gemini</h1>', g_root.wfile.getvalue())

                g_dir = _make_handler(gemini_http.CORSRequestHandler, '/sub')
                g_dir.do_GET()
                self.assertIn(b'a&amp;b.txt', g_dir.wfile.getvalue())

                g_miss = _make_handler(gemini_http.CORSRequestHandler, '/nope.txt')
                g_miss.do_GET()
                self.assertEqual(g_miss._errors[0][0], 404)

                g_trav = _make_handler(gemini_http.CORSRequestHandler, '/../secret.txt')
                g_trav.do_GET()
                self.assertEqual(g_trav._errors[0][0], 403)

                # POST /server-control invalid (400), start success (200), unknown (404)
                p_bad = _make_handler(gemini_http.CORSRequestHandler, '/server-control/explode')
                p_bad.do_POST()
                self.assertEqual(p_bad._status, 400)

                p_ok = _make_handler(gemini_http.CORSRequestHandler, '/server-control/start')
                fake_res = SimpleNamespace(returncode=0, stdout='started ok', stderr='')
                with patch.object(gemini_http.subprocess, 'run', return_value=fake_res) as run_mock:
                    p_ok.do_POST()
                self.assertEqual(p_ok._status, 200)
                self.assertEqual(json.loads(p_ok.wfile.getvalue())['status'], 'success')
                self.assertIn('1', run_mock.call_args.args[0])

                p_404 = _make_handler(gemini_http.CORSRequestHandler, '/other')
                p_404.do_POST()
                self.assertEqual(p_404._errors[0][0], 404)


class PythonServerContracts(unittest.TestCase):
    def test_normalize_host_modular_store_and_api_get_post_routing(self):
        self.assertEqual(py_server.normalize_host('localhost'), '127.0.0.1')
        self.assertEqual(py_server.normalize_host('loopback'), '127.0.0.1')
        self.assertEqual(py_server.normalize_host('0.0.0.0'), '0.0.0.0')
        with self.assertRaises(ValueError):
            py_server.normalize_host('192.168.1.99')

        # configure_modular_store no-op + delegation
        py_server.configure_modular_store(None)
        with patch.object(py_server.eve_state_store, 'set_active_store_root', return_value='/tmp/store') as set_root:
            py_server.configure_modular_store('/tmp/store', True)
        set_root.assert_called_once_with('/tmp/store', create_if_missing=True, persist=True)

        # OPTIONS 204 and non-API POST 405
        h_opt = _make_handler(py_server.CORSHTTPRequestHandler, '/api/status')
        h_opt.do_OPTIONS()
        self.assertEqual(h_opt._status, HTTPStatus.NO_CONTENT)

        h_405 = _make_handler(py_server.CORSHTTPRequestHandler, '/EveOS.html')
        h_405.do_POST()
        self.assertEqual(h_405._errors[0][0], HTTPStatus.METHOD_NOT_ALLOWED)

        # GET routing
        sent = []
        fake_send_json = lambda h, payload, status=HTTPStatus.OK: sent.append((h.path, int(status), payload))
        with patch.object(py_server.gemini_control, 'send_json', side_effect=fake_send_json), \
             patch.object(py_server.eveos_server_status, 'build_status', return_value={'ok': True}), \
             patch.object(py_server.wikipedia, 'handle_wikipedia_search') as wiki_m, \
             patch.object(py_server.proxy, 'handle_proxy_request') as proxy_m, \
             patch.object(py_server.lightpanda, 'handle_lightpanda_fetch') as lp_m, \
             patch.object(py_server.popup_viewer, 'handle_popup_view') as pv_m, \
             patch.object(py_server.popup_viewer, 'handle_popup_resource_request') as pr_m, \
             patch.object(py_server.eve_state_store, 'handle_get_request', return_value=False), \
             patch.object(py_server.gemini_control, 'get_status', return_value={'running': False}), \
             patch.object(py_server.world_book_control, 'handle_get_request', return_value=False), \
             patch.object(py_server.bookmark_intel_control, 'handle_get_request', return_value=False), \
             patch.object(py_server.gemini_control, 'request_can_control', side_effect=[False, True]), \
             patch.object(py_server.gemini_credentials, 'get_status', return_value={'configured': True}), \
             patch.object(py_server.audioflix_bridge, 'handle_get_request', return_value=False):
            for p in ('/api/status', '/api/wikipedia/search?q=x', '/api/proxy?url=u', '/api/lightpanda?url=u',
                      '/api/popup-view?url=u', '/api/popup-resource/a', '/api/eve-state/modular/bad',
                      '/api/gemini-server/status', '/api/gemini-credentials/status', '/api/gemini-credentials/status',
                      '/api/audioflix/nope', '/api/unknown'):
                h = _make_handler(py_server.CORSHTTPRequestHandler, p)
                h.do_GET()
            wiki_m.assert_called_once()
            proxy_m.assert_called_once()
            lp_m.assert_called_once()
            pv_m.assert_called_once()
            pr_m.assert_called_once()
        gem_status = next(pl for p, _, pl in sent if p == '/api/gemini-server/status')
        self.assertEqual(gem_status['hostRunning'], True)
        cred_statuses = [st for p, st, _ in sent if p == '/api/gemini-credentials/status']
        self.assertEqual(cred_statuses, [403, 200])

        # POST routing
        sent.clear()
        with patch.object(py_server.gemini_control, 'send_json', side_effect=fake_send_json), \
             patch.object(py_server.proxy, 'handle_proxy_post_request') as proxy_p, \
             patch.object(py_server.popup_viewer, 'handle_popup_resource_request') as pr_p, \
             patch.object(py_server.eve_state_store, 'handle_post_request', return_value=False), \
             patch.object(py_server.world_book_control, 'handle_post_request', return_value=False), \
             patch.object(py_server.bookmark_intel_control, 'handle_post_request', return_value=False), \
             patch.object(py_server.gemini_control, 'request_can_control', side_effect=[False, True, True]), \
             patch.object(py_server.gemini_control, 'start_server', return_value={'ok': True}), \
             patch.object(py_server.gemini_credentials, 'read_json_body', return_value={'apiKey': 'test'}), \
             patch.object(py_server.gemini_credentials, 'save_api_key', return_value={'ok': False}), \
             patch.object(py_server.audioflix_bridge, 'handle_post_request', return_value=False):
            for p in ('/api/proxy', '/api/popup-resource', '/api/eve-state/modular/bad',
                      '/api/gemini-server/start', '/api/gemini-server/start', '/api/gemini-credentials',
                      '/api/audioflix/bad', '/api/unknown'):
                h = _make_handler(py_server.CORSHTTPRequestHandler, p, body=b'{}')
                h.do_POST()
            proxy_p.assert_called_once()
            pr_p.assert_called_once()
        self.assertEqual([(p, st) for p, st, _ in sent], [
            ('/api/gemini-server/start', 403),
            ('/api/gemini-server/start', 200),
            ('/api/gemini-credentials', 400),
        ])


class AudioflixBridgeContracts(unittest.TestCase):
    def test_auth_gates_and_get_post_dispatch(self):
        # _can_control allows loopback (including IPv4-mapped IPv6) and chrome-extension; blocks remote/external
        self.assertTrue(audioflix_bridge._can_control(_make_handler(object, client_ip='::ffff:127.0.0.1', headers={'Origin': 'chrome-extension://abc'})))
        self.assertTrue(audioflix_bridge._can_control(_make_handler(object, client_ip='::1', headers={'Origin': 'http://localhost:8765'})))
        self.assertFalse(audioflix_bridge._can_control(_make_handler(object, client_ip='10.0.0.5')))
        self.assertFalse(audioflix_bridge._can_control(_make_handler(object, client_ip='127.0.0.1', headers={'Origin': 'https://evil.example'})))

        # _can_cli_control requires no Origin header
        self.assertTrue(audioflix_bridge._can_cli_control(_make_handler(object, client_ip='127.0.0.1')))
        self.assertFalse(audioflix_bridge._can_cli_control(_make_handler(object, client_ip='127.0.0.1', headers={'Origin': 'http://127.0.0.1:8765'})))

        # _can_start_provider_capture enforces JSON + v1 header + same-origin or valid file-auth
        ok_http = _make_handler(object, headers={
            'Content-Type': 'application/json; charset=utf-8', 'X-EveOS-Provider-Capture': 'v1',
            'Origin': 'http://127.0.0.1:8765', 'Host': '127.0.0.1:8765', 'Sec-Fetch-Site': 'same-origin',
        }, port=8765)
        self.assertTrue(audioflix_bridge._can_start_provider_capture(ok_http))

        wrong_port = _make_handler(object, headers={
            'Content-Type': 'application/json', 'X-EveOS-Provider-Capture': 'v1',
            'Origin': 'http://127.0.0.1:9999', 'Host': '127.0.0.1:8765', 'Sec-Fetch-Site': 'same-origin',
        }, port=8765)
        self.assertFalse(audioflix_bridge._can_start_provider_capture(wrong_port))

        file_req = _make_handler(object, headers={
            'Content-Type': 'application/json', 'X-EveOS-Provider-Capture': 'v1',
            'Origin': 'null', 'Sec-Fetch-Site': 'none', 'X-EveOS-Provider-File-Auth': 'secret-token',
        })
        with patch.object(audioflix_bridge._file_auth, 'verify', return_value=True):
            self.assertTrue(audioflix_bridge._can_start_provider_capture(file_req))
        with patch.object(audioflix_bridge._file_auth, 'verify', return_value=False):
            self.assertFalse(audioflix_bridge._can_start_provider_capture(file_req))

        # _send_json adds chrome-extension CORS + _read_json parses dict
        h_json = _make_handler(object, headers={'Origin': 'chrome-extension://xyz'}, body=b'{"a":1}')
        self.assertEqual(audioflix_bridge._read_json(h_json), {'a': 1})
        audioflix_bridge._send_json(h_json, {'ok': True})
        self.assertIn(('Access-Control-Allow-Origin', 'chrome-extension://xyz'), h_json._resp_headers)

        # GET dispatch
        with patch('server_modules.audioflix_spotify_http.handle_get_request', return_value=False), \
             patch('server_modules.audioflix_spotify_edge_http.handle_get_request', return_value=False), \
             patch.object(audioflix_bridge, 'list_devices', return_value={'ok': True, 'devices': ['d1']}), \
             patch.object(audioflix_bridge, 'get_voice_debug', return_value=[]):
            h_st = _make_handler(object)
            self.assertTrue(audioflix_bridge.handle_get_request(h_st, '/api/audioflix/status', {}))
            self.assertEqual(json.loads(h_st.wfile.getvalue())['devices'], [])

            h_dev = _make_handler(object)
            self.assertTrue(audioflix_bridge.handle_get_request(h_dev, '/api/audioflix/devices', {'refresh': ['1']}))
            self.assertEqual(json.loads(h_dev.wfile.getvalue())['devices'], ['d1'])

            h_dbg = _make_handler(object)
            self.assertTrue(audioflix_bridge.handle_get_request(h_dbg, '/api/audioflix/voice-debug', {}))
            self.assertEqual(h_dbg._status, 200)

            h_forb = _make_handler(object, client_ip='10.1.1.1')
            self.assertTrue(audioflix_bridge.handle_get_request(h_forb, '/api/audioflix/voice-debug', {}))
            self.assertEqual(h_forb._status, 403)

            self.assertFalse(audioflix_bridge.handle_get_request(_make_handler(object), '/api/audioflix/unknown', {}))

        # POST dispatch: provider-capture auth & size cap, qualify-volume CLI-only, action dispatch & error 400
        with patch('server_modules.audioflix_spotify_http.handle_post_request', return_value=False), \
             patch('server_modules.audioflix_spotify_edge_http.handle_post_request', return_value=False):
            h_cap_denied = _make_handler(object, body=b'{}')
            self.assertTrue(audioflix_bridge.handle_post_request(h_cap_denied, '/api/audioflix/provider-capture/start'))
            self.assertEqual(h_cap_denied._status, 403)

            h_cap_big = _make_handler(object, headers={
                'Content-Type': 'application/json', 'X-EveOS-Provider-Capture': 'v1',
                'Origin': 'http://127.0.0.1:8765', 'Host': '127.0.0.1:8765',
                'Content-Length': str(200 * 1024),
            })
            self.assertTrue(audioflix_bridge.handle_post_request(h_cap_big, '/api/audioflix/provider-capture/start'))
            self.assertEqual(h_cap_big._status, 413)

            h_qv_browser = _make_handler(object, headers={'Origin': 'http://127.0.0.1:8765'}, body=b'{}')
            self.assertTrue(audioflix_bridge.handle_post_request(h_qv_browser, '/api/audioflix/spotify-browser/qualify-volume'))
            self.assertEqual(h_qv_browser._status, 403)

            with patch.object(audioflix_bridge, 'warm', return_value={'ok': True}):
                h_warm = _make_handler(object, body=b'{}')
                self.assertTrue(audioflix_bridge.handle_post_request(h_warm, '/api/audioflix/warm'))
                self.assertEqual(h_warm._status, 200)

            with patch.object(audioflix_bridge, 'warm', side_effect=RuntimeError('boom')):
                h_err = _make_handler(object, body=b'{}')
                self.assertTrue(audioflix_bridge.handle_post_request(h_err, '/api/audioflix/warm'))
                self.assertEqual(h_err._status, 400)

            self.assertFalse(audioflix_bridge.handle_post_request(_make_handler(object), '/api/audioflix/unknown'))


if __name__ == '__main__':
    unittest.main()
