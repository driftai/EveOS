"""Drive real World Book and World Portal handlers with in-memory requests."""
import importlib.util
import io
import json
import sys
import tempfile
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


    def workspace(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        state = self.runtime['default_state']()
        state['project']['title'] = 'Before'
        state['imports'] = [{'id': 'local'}]
        self.enterContext(patch.dict(self.runtime, STATE=state, STATE_PATH=root/'state.json',
                                     CONFIG={'rootPath': str(root)}, CONFIG_PATH=root/'config.json',
                                     RECOVERY_ROLLBACKS_DIR=root/'rollbacks', IMPORTS_DIR=root/'imports'))
        return root, state

    def call(self, method, path, data=None, error=None):
        handler = self.handler('/api/' + path, json.dumps(data).encode() if data is not None else b'')
        getattr(handler, 'do_' + method)()
        if error is not None:
            handler.send_json.assert_not_called()
            handler.send_error_json.assert_called_once()
            self.assertEqual(handler.send_error_json.call_args.args[0], error)
            return
        handler.send_error_json.assert_not_called()
        handler.send_json.assert_called_once()
        result = handler.send_json.call_args.args[0]
        self.assertTrue(result['ok'])
        return result

    def test_failed_workspace_and_state_writes_leave_current_book_intact(self):
        root, state = self.workspace()
        rt = self.runtime
        folder = root/'new'
        folder.mkdir()
        original = json.dumps(state, sort_keys=True)
        config = dict(rt['CONFIG'])
        incoming = rt['default_state']()
        incoming['project']['title'] = 'Replacement'
        with patch.dict(rt, atomic_write_json=Mock(side_effect=OSError('disk full'))), patch('builtins.print'):
            for kind in ('state', 'config', 'restore_active_state', 'restore_worldbook_only'):
                with self.subTest(kind=kind), patch.dict(state, clear=False), patch.dict(rt['CONFIG']):
                    if kind == 'state':
                        self.call('POST', kind, {'state': incoming}, 500)
                    elif kind == 'config':
                        self.call('POST', kind, {'rootPath': str(folder)}, 500)
                    else:
                        with self.assertRaisesRegex(OSError, 'disk full'):
                            rt[kind](incoming)
                    self.assertIs(rt['STATE'], state)
                    self.assertEqual(state['project']['title'], 'Before')
                    self.assertEqual(json.dumps(state, sort_keys=True), original)
                    self.assertEqual(rt['CONFIG'], config)

    def test_save_and_restore_keep_imports_only_for_the_requested_scope(self):
        root, state = self.workspace()
        for invalid in [None, [], {'project': None}, {'virtualRoot': []}]:
            self.call('POST', 'state', {'state': invalid}, 400)
            self.assertEqual(state['project']['title'], 'Before')
        self.assertFalse((root/'state.json').exists())
        self.call('POST', 'state', {'state': {'imports': [{'id': 'kept'}], 'ui': {'sidebarWidth': 512}}})
        self.assertEqual(state['ui']['sidebarWidth'], 512)
        self.assertEqual(state['ui']['lastVirtualFolderId'], 'root')
        self.assertEqual(state['selectedVirtualId'], 'root')
        self.assertEqual(json.loads((root/'state.json').read_text('utf8')), state)
        rolled = self.call('POST', 'state/rollback', {'reason': 'before edit'})['rollback']
        stored = json.loads(Path(rolled['path']).read_text('utf8'))
        self.assertEqual((stored['reason'], stored['state']), ('before edit', state))
        incoming = self.runtime['default_state']()
        incoming['imports'] = [{'id': 'backup'}]
        incoming['project']['title'] = 'After'
        self.runtime['restore_worldbook_only'](incoming)
        self.assertEqual((state['project']['title'], state['ui']['sidebarWidth']), ('After', 512))
        self.assertEqual(state['imports'], [{'id': 'kept'}])
        self.runtime['restore_active_state'](incoming)
        self.assertEqual(state['imports'], [{'id': 'kept'}])
        self.runtime['restore_active_state'](incoming, preserve_imports=False)
        self.assertEqual(state['imports'], [{'id': 'backup'}])
        self.assertEqual(json.loads((root/'state.json').read_text('utf8')), state)

    def test_folder_rename_moves_only_descendant_metadata_and_preserves_utf8_notes(self):
        root, state = self.workspace()
        self.call('POST', 'config', {'rootPath': str(root/'missing')}, 404)
        self.call('POST', 'config', {'rootPath': str(root)})
        self.assertTrue(self.call('GET', 'config')['rootExists'])
        self.call('POST', 'create', {'name': 'Maps', 'kind': 'folder'})
        for name in ('', 'a/b', '..', 'notes.bin'):
            self.call('POST', 'create', {'name': name}, 400)
        self.call('POST', 'create', {'name': 'Maps', 'kind': 'folder'}, 409)
        note = self.call('POST', 'create', {'parentPath': 'Maps', 'name': ' A.md ', 'content': 'first'})['entry']
        self.assertEqual(note['relativePath'], 'Maps/A.md')
        self.assertEqual(self.call('GET', 'list?path=Maps')['entries'][0]['name'], 'A.md')
        self.call('POST', 'write', {'path': 'Maps/A.md', 'content': 'Café — 星'})
        self.assertFalse((root/'Maps/A.md.eve-tmp').exists())
        self.call('GET', 'read?path=Maps', error=404)
        state['fileMeta'] = {key: {'notes': key} for key in ['Maps', 'Maps/A.md', 'Maps2/B.md']}
        self.call('POST', 'rename', {'path': 'Maps', 'newName': 'Nested/Atlas'}, 400)
        changed = self.call('POST', 'rename', {'path': 'Maps', 'newName': 'Atlas'})
        self.assertEqual((changed['oldPath'], changed['newPath']), ('Maps', 'Atlas'))
        self.assertEqual({k: v['notes'] for k, v in state['fileMeta'].items()},
                         {'Atlas': 'Maps', 'Atlas/A.md': 'Maps/A.md', 'Maps2/B.md': 'Maps2/B.md'})
        read = self.call('GET', 'read?path=Atlas%2FA.md')
        self.assertEqual((read['editable'], read['content']), (True, 'Café — 星'))
        with patch.dict(self.runtime, open_external=Mock(), reveal_external=Mock()):
            for op in ('open', 'reveal'):
                self.call('POST', op, {'path': 'Atlas/A.md'})
                self.runtime[op + '_external'].assert_called_once_with(root/'Atlas/A.md')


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

    def test_short_upload_and_non_numeric_revision_never_reach_storage(self):
        png = b'\x89PNG\r\n\x1a\nfixture'
        headers = {'X-World-Portal-Source-Commit': 'abc', 'X-World-Portal-Revision': '7'}
        self.invoke('POST', 400, png, **headers, **{'Content-Length': str(len(png) + 1)})
        headers['X-World-Portal-Revision'] = 'broken'
        self.invoke('POST', 400, png, **headers)
        self.sync.store.assert_not_called()

    def test_failed_replacement_preserves_the_original_world_bytes_and_allows_retry(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        runtime = self.portal.OrogenSyncRuntime(directory)
        self.enterContext(patch.object(self.portal, 'OROGEN_SYNC', runtime))
        commit = 'ab' * 20
        self.enterContext(patch.object(self.portal, 'submodule_commit', return_value=commit))
        self.enterContext(patch('builtins.print'))
        headers = {'X-World-Portal-' + k: v for k, v in {
            'World-Key': 'New%20World', 'World-Name': 'My%20Map', 'Revision': '7', 'Sync-Token': 'sync-token-a',
            'Tool-Id': 'orogen', 'Handoff-Id': 'handoff-a', 'Source-Commit': commit.upper()
        }.items()}
        png = b'\x89PNG\r\n\x1a\noriginal'
        first = self.invoke('POST', 200, png, **headers)
        self.assertEqual((first['worldName'], first['worldKey'], first['revision']), ('My Map', 'New World', 7))
        self.assertEqual(first['sha256'], self.invoke('POST', 200, png, **headers)['sha256'])
        self.invoke('POST', 409, png + b'changed', **headers)
        headers['X-World-Portal-Revision'] = '8'
        original = next(directory.glob('*.png'))
        with patch.object(runtime, '_write_state', side_effect=OSError('disk full')):
            self.invoke('POST', 500, png + b'new', **headers)
        self.assertEqual(original.read_bytes(), png)
        self.assertEqual(list(directory.glob('*.png')), [original])
        query = '?worldKey=New%20World'
        self.assertEqual(self.invoke('GET', 200, query=query)['revision'], 7)
        retry = self.invoke('POST', 200, png + b'new', **headers)
        self.assertEqual(retry['revision'], 8)
        self.assertEqual([p.read_bytes() for p in directory.glob('*.png')], [png + b'new'])
        stale = self.invoke('DELETE', 409, query=query, **{'X-World-Portal-If-Token': 'old-token'})
        self.assertTrue(stale['syncing'])
        cleared = self.invoke('DELETE', 200, query=query, **{'X-World-Portal-If-Token': 'sync-token-a'})
        self.assertFalse(cleared['syncing'])
        self.assertFalse(list(directory.glob('*.png')))
