"""Drive real World Book and World Portal handlers with in-memory requests."""
import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

BOOK = Path(__file__).resolve().parents[1] / 'tools/World-Book'
PORTAL = BOOK / 'tools/World-Portal'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def request(cls, path, raw=b'', **headers):
    handler = object.__new__(cls)
    handler.path = path
    handler.headers = {'Content-Length': str(len(raw)), **headers}
    handler.rfile = io.BytesIO(raw)
    handler.wfile = io.BytesIO()
    handler.send_response = Mock()
    handler.send_header = Mock()
    handler.end_headers = Mock()
    return handler


class WorldBookHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = load('book_layers', BOOK / 'worldbook_runtime/bootstrap.py').load_runtime()

    def handler(self, path, raw=b''):
        handler = request(self.runtime['WorldBookHandler'], path, raw)
        handler.send_json = Mock()
        handler.send_error_json = Mock()
        return handler

    def test_health_preflight_is_restricted_to_allowed_origins_and_health_path(self):
        for path, allowed, expected in [('/api/health', False, 403), ('/api/state', True, 403),
                                        ('/api/health?check=1', True, 204)]:
            handler = self.handler(path)
            handler.allowed_health_origin = lambda: allowed
            handler.do_OPTIONS()
            handler.send_response.assert_called_once_with(expected)
            handler.end_headers.assert_called_once()
        handler = self.handler('/api/health')
        handler.do_GET()
        self.assertEqual(handler.send_json.call_args.args[0]['service'], 'world-book')

    def test_get_decodes_query_returns_state_copy_and_maps_workspace_errors(self):
        state = {'entries': ['original']}
        search = Mock(return_value=['result'])
        with patch.dict(self.runtime, STATE=state, search_workspace=search):
            handler = self.handler('/api/state')
            handler.do_GET()
            handler.send_json.call_args.args[0]['state']['entries'].clear()
            self.assertEqual(state['entries'], ['original'])
            handler = self.handler('/api/search?q=red+%26+blue')
            handler.do_GET()
            search.assert_called_once_with('red & blue')
            handler.send_json.assert_called_once_with({'ok': True, 'query': 'red & blue', 'entries': ['result']})
            for error, status in [(FileNotFoundError('missing'), 404), (ValueError('invalid'), 400)]:
                search.side_effect = error
                handler = self.handler('/api/search?q=a')
                handler.do_GET()
                handler.send_error_json.assert_called_once_with(status, str(error))

    def test_import_validates_body_before_delegating_and_reports_conflict(self):
        importer = Mock(return_value={'count': 1})
        with patch.dict(self.runtime, import_payload=importer, MAX_REQUEST_BYTES=40):
            for raw in [b'[]', b'{', b' ' * 41]:
                handler = self.handler('/api/import', raw)
                handler.do_POST()
                self.assertEqual(handler.send_error_json.call_args.args[0], 400)
            importer.assert_not_called()
            handler = self.handler('/api/import', b'{"snapshot":{"name":"Demo"}}')
            handler.do_POST()
            importer.assert_called_once_with({'name': 'Demo'}, 'archive')
            handler.send_json.assert_called_once_with({'ok': True, 'count': 1})
            importer.side_effect = FileExistsError('collision')
            handler = self.handler('/api/import', b'{"mode":"merge"}')
            handler.do_POST()
            handler.send_error_json.assert_called_once_with(409, 'collision')
            handler = self.handler('/api/unknown')
            handler.do_DELETE()
            self.assertEqual(handler.send_error_json.call_args.args[0], 404)


class WorldPortalSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(sys.modules, {
            'tools.outer_tool_runtime': load('portal_outer', PORTAL / 'tools/outer_tool_runtime.py'),
            'eveos_runtime': load('portal_host', PORTAL / 'eveos_runtime.py')
        }):
            cls.portal = load('portal_server', PORTAL / 'server.py')

    def setUp(self):
        self.sync = self.enterContext(patch.object(self.portal, 'OROGEN_SYNC'))
        self.enterContext(patch.object(self.portal, 'sync_supported', return_value=(True, 'ready')))
        self.enterContext(patch.object(self.portal, 'submodule_commit', return_value='abc'))
        self.sync.status.return_value = {'syncing': True, 'sourceCommit': 'old'}

    def invoke(self, method, status, raw=b'', query='', **headers):
        handler = request(self.portal.NoCacheHandler, self.portal.SYNC_ENDPOINT + query, raw, **headers)
        getattr(handler, 'do_' + method)()
        handler.send_response.assert_called_once_with(status)
        body = handler.wfile.getvalue()
        handler.send_header.assert_any_call('Content-Length', str(len(body)))
        return json.loads(body)

    def test_status_requires_world_and_invalidates_a_changed_source(self):
        self.assertFalse(self.invoke('GET', 400)['syncing'])
        result = self.invoke('GET', 200, query='?worldKey=New%20World')
        self.sync.status.assert_called_once_with('New World')
        self.assertFalse(result['syncing'])
        self.assertEqual(result['liveSourceCommit'], 'abc')
        self.assertIn('reload', result['reason'])

    def test_upload_refuses_unsupported_bad_length_wrong_format_and_stale_commit(self):
        with patch.object(self.portal, 'sync_supported', return_value=(False, 'missing')):
            self.assertEqual(self.invoke('POST', 409)['error'], 'missing')
        self.invoke('POST', 400, **{'Content-Length': 'bad'})
        self.invoke('POST', 413, **{'Content-Length': str(self.portal.MAX_SYNC_BYTES + 1)})
        self.invoke('POST', 415, b'not a png')
        failure = self.invoke('POST', 409, b'\x89PNG\r\n\x1a\n', **{'X-World-Portal-Source-Commit': 'old'})
        self.assertEqual(failure['liveSourceCommit'], 'abc')
        self.sync.store.assert_not_called()
