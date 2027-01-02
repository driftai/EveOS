"""Wave 50 CRITICAL/HIGH behavioral contracts for gemini_control and eve_state_store storage layers."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server_modules import (  # noqa: E402
    eve_state_store as store_mod,
    eve_state_store_files_folders as files_folders,
    eve_state_store_files_workspaces as files_ws,
    eve_state_store_layers_extract as layers_extract,
    eveos_console_prefs,
    gemini_control as gctrl,
    gemini_credentials,
)


class _FakeHttpHandler:
    def __init__(self, host='127.0.0.1', headers=None):
        self.client_address = (host, 40000)
        self.headers = dict(headers or {})
        self.wfile = io.BytesIO()
        self.status = None
        self.resp_headers = {}

    def send_response(self, code):
        self.status = int(code)

    def send_header(self, k, v):
        self.resp_headers[k] = v

    def end_headers(self):
        pass


class GeminiControlContractsTests(unittest.TestCase):
    def test_listener_pids_exact_port_match_and_status_lifecycle(self):
        # Regression: port 5000 must NOT false-match 127.0.0.1:50001 or remote address :5000.
        sample_netstat = (
            "  TCP    127.0.0.1:50001        0.0.0.0:0              LISTENING       1111\n"
            "  TCP    127.0.0.1:5000         0.0.0.0:0              LISTENING       2222\n"
            "  TCP    [::1]:5000             [::]:0                 LISTENING       3333\n"
            "  TCP    127.0.0.1:9999         127.0.0.1:5000         ESTABLISHED     4444\n"
        )
        with mock.patch.object(gctrl.os, 'name', 'nt'), \
                mock.patch.object(gctrl, '_netstat_text', return_value=sample_netstat):
            self.assertEqual(gctrl._listener_pids(5000, fresh=True), [2222, 3333])
            self.assertEqual(gctrl._listener_pids(50001, fresh=True), [1111])

        # POSIX lsof branch.
        with mock.patch.object(gctrl.os, 'name', 'posix'), \
                mock.patch.object(gctrl.subprocess, 'run', return_value=mock.Mock(stdout='901\n902\nbad\n')):
            self.assertEqual(gctrl._listener_pids(8765), [901, 902])

        # _netstat_text caching vs fresh refresh.
        with mock.patch.dict(gctrl._NETSTAT_CACHE, {'at': 0.0, 'text': ''}), \
                mock.patch.object(gctrl.subprocess, 'run', return_value=mock.Mock(stdout='NET1')) as m_run:
            self.assertEqual(gctrl._netstat_text(fresh=True), 'NET1')
            self.assertEqual(gctrl._netstat_text(fresh=False), 'NET1')
            self.assertEqual(m_run.call_count, 1)

        # _status_http_snapshot: valid, wrong service, wrong port, non-200, exception.
        def _conn_for(status, payload):
            conn = mock.Mock()
            resp = mock.Mock(status=status)
            resp.read.return_value = json.dumps(payload).encode('utf-8')
            conn.getresponse.return_value = resp
            return conn

        with mock.patch.object(gctrl.http.client, 'HTTPConnection', return_value=_conn_for(
                200, {'service': gctrl.SERVICE_NAME, 'websocketPort': gctrl.WEBSOCKET_PORT})):
            self.assertEqual(gctrl._status_http_snapshot()['service'], gctrl.SERVICE_NAME)
        with mock.patch.object(gctrl.http.client, 'HTTPConnection', return_value=_conn_for(200, {'service': 'other'})):
            self.assertIsNone(gctrl._status_http_snapshot())
        with mock.patch.object(gctrl.http.client, 'HTTPConnection', return_value=_conn_for(200, {'service': gctrl.SERVICE_NAME, 'websocketPort': 1})):
            self.assertIsNone(gctrl._status_http_snapshot())
        with mock.patch.object(gctrl.http.client, 'HTTPConnection', return_value=_conn_for(503, {})):
            self.assertIsNone(gctrl._status_http_snapshot())
        with mock.patch.object(gctrl.http.client, 'HTTPConnection', side_effect=OSError('refused')):
            self.assertIsNone(gctrl._status_http_snapshot())

        # _terminate_pid guards and platform branches.
        self.assertFalse(gctrl._terminate_pid(0))
        self.assertFalse(gctrl._terminate_pid(os.getpid()))
        with mock.patch.object(gctrl.os, 'name', 'nt'), \
                mock.patch.object(gctrl.subprocess, 'run', return_value=mock.Mock(returncode=0)):
            self.assertTrue(gctrl._terminate_pid(999999))
        with mock.patch.object(gctrl.os, 'name', 'posix'), \
                mock.patch.object(gctrl.os, 'kill') as m_kill:
            self.assertTrue(gctrl._terminate_pid(999999))
            m_kill.assert_called_once()

        # _status_payload states: running, conflict, starting, stopped.
        with mock.patch.object(gctrl, '_PROCESS', None):
            with mock.patch.object(gctrl, '_listener_pids', side_effect=[[55], [55]]), \
                    mock.patch.object(gctrl, '_status_http_snapshot', return_value={'service': gctrl.SERVICE_NAME}):
                self.assertEqual(gctrl.get_status()['state'], 'running')
            with mock.patch.object(gctrl, '_listener_pids', side_effect=[[77], []]), \
                    mock.patch.object(gctrl, '_status_http_snapshot', return_value=None):
                self.assertEqual(gctrl._status_payload()['state'], 'conflict')
            with mock.patch.object(gctrl, '_listener_pids', side_effect=[[], []]):
                self.assertEqual(gctrl._status_payload()['state'], 'stopped')

        # start_server: already running, conflict, missing script, spawn + early exit error.
        with mock.patch.object(gctrl, '_status_payload', return_value={'ok': True, 'running': True, 'state': 'running'}):
            self.assertIn('already running', gctrl.start_server()['message'])
        with mock.patch.object(gctrl, '_status_payload', return_value={'ok': True, 'running': False, 'portConflict': True, 'state': 'conflict'}):
            self.assertFalse(gctrl.start_server()['ok'])
        with mock.patch.object(gctrl, '_status_payload', return_value={'ok': True, 'running': False, 'portConflict': False, 'pids': [888]}), \
                mock.patch.object(gctrl, '_terminate_pid') as m_term, \
                mock.patch.object(gctrl.time, 'sleep'), \
                mock.patch.object(gctrl, '_main_script', return_value=Path('C:/nonexistent-gemini-main.py')):
            res = gctrl.start_server()
            self.assertEqual(res['state'], 'error')
            m_term.assert_called_once_with(888)

        fake_proc = mock.Mock(pid=4242)
        fake_proc.poll.return_value = 1
        with tempfile.TemporaryDirectory() as tmp:
            fake_script = Path(tmp) / 'main.py'
            fake_script.write_text('pass\n', encoding='utf-8')
            with mock.patch.object(gctrl, '_PROCESS', None), \
                    mock.patch.object(gctrl, '_main_script', return_value=fake_script), \
                    mock.patch.object(gctrl, '_status_payload', side_effect=[
                        {'ok': True, 'running': False, 'portConflict': False, 'pids': []},
                        {'ok': True, 'running': False, 'portConflict': False, 'pids': [], 'state': 'stopped'},
                    ]), \
                    mock.patch.object(eveos_console_prefs, 'headless_for', return_value=True), \
                    mock.patch.object(gemini_credentials, 'load_api_key', return_value='test-key'), \
                    mock.patch.object(gctrl.subprocess, 'Popen', return_value=fake_proc) as m_popen, \
                    mock.patch.object(gctrl, '_status_http_snapshot', return_value=None):
                res = gctrl.start_server()
                self.assertFalse(res['ok'])
                self.assertEqual(res['state'], 'error')
                self.assertEqual(m_popen.call_args.kwargs['env']['GOOGLE_API_KEY'], 'test-key')

        # stop_server: terminates owned proc (with TimeoutExpired -> kill) & handles portConflict.
        stuck_proc = mock.Mock(pid=5151)
        stuck_proc.poll.return_value = None
        stuck_proc.wait.side_effect = subprocess.TimeoutExpired(['py'], 2)
        with mock.patch.object(gctrl, '_PROCESS', stuck_proc), \
                mock.patch.object(gctrl, '_status_payload', side_effect=[
                    {'pids': [5151]}, {'pids': []}, {'ok': True, 'portConflict': True},
                ]), \
                mock.patch.object(gctrl, '_terminate_pid', return_value=True):
            res = gctrl.stop_server()
            self.assertFalse(res['ok'])
            stuck_proc.kill.assert_called_once()

        # request_can_control & send_json.
        self.assertTrue(gctrl.request_can_control(_FakeHttpHandler('::ffff:127.0.0.1', {'Origin': 'file://'})))
        self.assertTrue(gctrl.request_can_control(_FakeHttpHandler('127.0.0.1', {'Origin': 'http://localhost:8765'})))
        self.assertFalse(gctrl.request_can_control(_FakeHttpHandler('127.0.0.1', {'X-EveOS-Share': '1'})))
        self.assertFalse(gctrl.request_can_control(_FakeHttpHandler('127.0.0.1', {'Origin': 'https://evil.example'})))
        self.assertFalse(gctrl.request_can_control(_FakeHttpHandler('192.168.1.2')))
        h = _FakeHttpHandler()
        gctrl.send_json(h, {'ok': True}, status=201)
        self.assertEqual(h.status, 201)
        self.assertEqual(json.loads(h.wfile.getvalue().decode('utf-8')), {'ok': True})


class StorageLayerExtractFoldersWorkspacesTests(unittest.TestCase):
    def test_extract_layer_state_all_scopes_and_validation_errors(self):
        state = {
            'bookmarks': {
                'config': {'activeWorkspace': 'ws1', 'workspaces': [{'id': 'ws1', 'name': 'One', 'icon': '🏠'}]},
                'links': [
                    {'id': 'l1', 'workspace': 'ws1', 'category': 'Comics', 'folderId': 'f1', 'title': 'A', 'url': 'https://a'},
                    {'id': 'l2', 'workspace': 'ws1', 'category': 'Comics', 'folderId': 'f2', 'title': 'B', 'url': 'https://b'},
                    {'id': 'l3', 'workspace': 'ws2', 'category': 'Other', 'title': 'C', 'url': 'https://c'},
                ],
                'folders': {
                    'ws1::Comics': {
                        'nodes': [
                            {'id': 'f1', 'parentId': None, 'name': 'Root', 'order': 0},
                            {'id': 'f2', 'parentId': 'f1', 'name': 'Child', 'order': 1},
                        ],
                        'settings': {'clickBehaviorMode': 'default'},
                    },
                },
                'pins': [
                    {'id': 'p1', 'targetType': 'bookmark', 'targetId': 'l1'},
                    {'id': 'p2', 'targetType': 'folder', 'targetId': 'ws1::Comics::f2'},
                    {'id': 'p_malformed', 'targetType': 'folder', 'targetId': 'f-no-scope'},
                ],
            },
            'library': {
                'categories': {
                    'ws1::Comics': {'dataType': 'graphicNovels', 'entries': [{'id': 'e1', 'title': 'E1'}, {'id': 'e2', 'title': 'E2'}], 'folderView': {}},
                },
                'connections': [{'linkId': 'l1', 'entryId': 'e1', 'workspaceId': 'ws1', 'categoryName': 'Comics'}],
            },
            'metadata': {'version': layers_extract.DETACHED_VERSION},
            'knowledge': {},
            'audioflix': {'playlists': []},
            layers_extract.DETACHED: {'chains': []},
        }
        full = layers_extract.extract_layer_state(state, 'store')
        self.assertIn('audioflix', full)
        self.assertIn(layers_extract.DETACHED, full)
        self.assertEqual(full['metadata']['version'], layers_extract.DETACHED_VERSION)

        tab = layers_extract.extract_layer_state(state, 'tab', workspace_id='ws1')
        self.assertEqual([l['id'] for l in tab['bookmarks']['links']], ['l1', 'l2'])

        card = layers_extract.extract_layer_state(state, 'card', workspace_id='ws1', category_name='Comics')
        self.assertEqual(len(card['bookmarks']['links']), 2)

        folder = layers_extract.extract_layer_state(state, 'folder', workspace_id='ws1', category_name='Comics', folder_id='f1')
        self.assertEqual({l['id'] for l in folder['bookmarks']['links']}, {'l1', 'l2'})
        self.assertEqual([e['id'] for e in folder['library']['categories']['ws1::Comics']['entries']], ['e1'])

        bm = layers_extract.extract_layer_state(state, 'bookmark', workspace_id='ws1', category_name='Comics', bookmark_id='l1')
        self.assertEqual([l['id'] for l in bm['bookmarks']['links']], ['l1'])
        self.assertEqual(len(bm['bookmarks']['pins']), 1)

        with self.assertRaises(ValueError):
            layers_extract.extract_layer_state(state, 'invalid-scope')
        with mock.patch.object(layers_extract, '_normalize_state_payload', return_value={
            'bookmarks': {'links': [], 'config': {'activeWorkspace': ''}, 'folders': {}, 'pins': []},
            'library': {'categories': {}, 'connections': []}, 'knowledge': {},
        }):
            with self.assertRaises(ValueError):
                layers_extract.extract_layer_state({}, 'tab')
        with self.assertRaises(ValueError):
            layers_extract.extract_layer_state(state, 'card', workspace_id='ws1')
        with self.assertRaises(ValueError):
            layers_extract.extract_layer_state(state, 'folder', workspace_id='ws1', category_name='Comics')
        with self.assertRaises(ValueError):
            layers_extract.extract_layer_state(state, 'folder', workspace_id='ws1', category_name='NoCard', folder_id='f1')
        with self.assertRaises(ValueError):
            layers_extract.extract_layer_state(state, 'bookmark', workspace_id='ws1', category_name='Comics')
        with self.assertRaises(ValueError):
            layers_extract.extract_layer_state(state, 'bookmark', workspace_id='ws1', category_name='Comics', bookmark_id='missing')

    def test_files_folders_and_workspaces_normalization_merge_and_recovery(self):
        # Folder tree normalization: list input, dedup, self/orphan parent reset, invalid order.
        tree = files_folders.normalize_bookmark_folder_tree([
            {'id': 'a', 'parentId': 'a', 'name': 'Self', 'order': 'bad'},
            {'id': 'a', 'parentId': None, 'name': 'Dup'},
            {'id': '', 'parentId': 'missing', 'name': 'Orphan', 'order': 2},
        ])
        self.assertEqual(len(tree['nodes']), 2)
        self.assertTrue(all(n['parentId'] is None for n in tree['nodes']))
        self.assertIn('--', files_folders.build_bookmark_folder_dirname({'id': 'f1', 'name': 'My Folder'}))

        # Card folder merge, move_bookmark_file (same id newer/older + distinct id collision), normalize_workspace_card_layout.
        with tempfile.TemporaryDirectory() as tmp:
            cards_root = Path(tmp) / 'cards'
            src_card = cards_root / 'Legacy Card Alias'
            dst_card = cards_root / 'comics'
            (src_card / 'entries').mkdir(parents=True)
            (dst_card / 'entries').mkdir(parents=True)
            (src_card / 'card.json').write_text(json.dumps({'categoryName': 'Comics'}), encoding='utf-8')
            (dst_card / 'card.json').write_text(json.dumps({'categoryName': 'Comics'}), encoding='utf-8')
            (src_card / 'entries' / 'same.json').write_text(json.dumps({'id': 'b1', 'title': 'Newer'}), encoding='utf-8')
            (dst_card / 'entries' / 'same.json').write_text(json.dumps({'id': 'b1', 'title': 'Older'}), encoding='utf-8')
            os.utime(dst_card / 'entries' / 'same.json', (1000, 1000))
            os.utime(src_card / 'entries' / 'same.json', (2000, 2000))
            (src_card / 'entries' / 'clash.json').write_text(json.dumps({'id': 'b2', 'title': 'Two'}), encoding='utf-8')
            (dst_card / 'entries' / 'clash.json').write_text(json.dumps({'id': 'b3', 'title': 'Three'}), encoding='utf-8')
            (src_card / 'folders' / 'f1' / 'entries').mkdir(parents=True)
            (src_card / 'folders' / 'f1' / 'folder.json').write_text('{}', encoding='utf-8')
            (src_card / 'folders' / 'f1' / 'entries' / 'nested.json').write_text(json.dumps({'id': 'b4'}), encoding='utf-8')
            (src_card / '_library-unlinked.json').write_text(json.dumps({'entries': [{'id': 'u1'}, {'id': 'u2'}]}), encoding='utf-8')
            (dst_card / '_library-unlinked.json').write_text(json.dumps({'entries': [{'id': 'u1'}]}), encoding='utf-8')

            files_folders.normalize_workspace_card_layout(cards_root, 'main')
            canonical_dst = cards_root / files_folders.folder_name('Comics', 'card')
            self.assertEqual(files_folders.count_card_folder_nodes(canonical_dst), 1)
            self.assertEqual(files_folders.count_card_bookmarks(canonical_dst, {}), 4)
            merged_unlinked = json.loads((canonical_dst / '_library-unlinked.json').read_text(encoding='utf-8'))
            self.assertEqual([e['id'] for e in merged_unlinked['entries']], ['u1', 'u2'])

            # Legacy root bookmark fallback & rename to canonical folder.
            solo = cards_root / 'Custom Solo'
            solo.mkdir()
            (solo / 'bm1.json').write_text(json.dumps({'id': 'solo1'}), encoding='utf-8')
            self.assertEqual(files_folders.resolve_bookmark_folder(solo, {}), solo)
            files_folders.normalize_workspace_card_layout(cards_root, 'main')

        # Workspaces helpers: folder view, library index, nested subTabs, empty leftover suppression vs non-empty recovery.
        fv = files_ws.normalize_library_folder_view({'root': 'custom', 'chain': ['bad', {'selection': ''}, {'selection': 'Action'}], 'expanded': True})
        self.assertEqual(fv, {'root': 'custom', 'chain': [{'selection': 'Action'}], 'expanded': True})
        idx = files_ws.build_library_index({'main::Comics': {'dataType': 'manga', 'entries': [{'id': 'e1'}]}})
        self.assertIn('e1', idx['main::Comics']['entries'])
        ws_list = files_ws.build_workspaces({'workspaces': ['strws', 123, {'id': 'strws'}, {'id': 'p1', 'name': 'Parent', 'subTabs': [{'id': 'c1', 'name': 'Child'}]}]})
        self.assertEqual(files_ws.find_workspace_node(ws_list, 'c1')['name'], 'Child')
        self.assertIsNone(files_ws.find_workspace_node(ws_list, ''))
        self.assertEqual(len(files_ws.build_workspace_folder_parts(ws_list, 'c1')), 3)
        self.assertEqual(files_ws.build_workspace_folder_parts(ws_list, 'missing'), ())
        ws_map = files_ws.prepare_workspace_map(
            [{'id': 'l1', 'workspace': 'orphan_link_ws', 'category': 'Cat'}],
            ws_list,
            categories={'deleted_empty_ws::Card': {'entries': []}, 'recovered_ws::Card': {'entries': [{'id': 'x'}]}},
            folder_trees={'deleted_empty_ws::Card': {'nodes': []}, 'recovered_folders_ws::Card': {'nodes': [{'id': 'f1'}]}},
        )
        self.assertNotIn('deleted_empty_ws', ws_map)
        self.assertIn('recovered_ws', ws_map)
        self.assertIn('recovered_folders_ws', ws_map)
        self.assertIn('orphan_link_ws', ws_map)

    def test_eve_state_store_facade_progress_scoped_write_and_transaction_guards(self):
        # Progress lifecycle helpers.
        store_mod._begin_operation_progress(kind='backup', message='start')
        store_mod._update_operation_progress({'phase': 'copying'}, completed=1)
        cb = store_mod._make_progress_callback(kind='backup')
        cb({'unitsCompleted': 2})
        store_mod._finish_operation_progress(ok=True, kind='backup', message='done')
        prog = store_mod._get_operation_progress()
        self.assertEqual(prog['phase'], 'complete')
        self.assertIn('write_modular_state', store_mod._build_api_deps())

        with tempfile.TemporaryDirectory() as tmp:
            root_dir = Path(tmp) / 'store'
            with mock.patch.object(store_mod, '_TRANSACTION_MODE', False), \
                    store_mod._temporary_store_root(root_dir):
                with self.assertRaises(ValueError):
                    store_mod.write_modular_state(['not-a-dict'])
                with self.assertRaises(FileNotFoundError):
                    store_mod.normalize_modular_bookmark_filenames()
                # Scoped tab write creates merged state cleanly when store is initially absent.
                with mock.patch.dict(store_mod.ACTIVE_STORE_SELECTION, {'layer': 'tab', 'workspaceId': 'ws1', 'categoryName': '', 'folderId': '', 'bookmarkId': ''}):
                    status = store_mod.write_modular_state({
                        'bookmarks': {'config': {'activeWorkspace': 'ws1', 'workspaces': [{'id': 'ws1', 'name': 'W1'}]},
                                      'links': [{'id': 'l1', 'workspace': 'ws1', 'category': 'C1', 'title': 'T1', 'url': 'https://t1'}]},
                        'library': {'categories': {}, 'connections': []},
                    })
                    self.assertTrue((status.get('status') or status).get('exists'))
                    scoped = store_mod.read_modular_state(apply_selection=True)
                    self.assertEqual(len(scoped['bookmarks']['links']), 1)
                    self.assertTrue(store_mod.normalize_modular_bookmark_filenames()['exists'])

        # Transaction-mode guards hold direct/unscoped mutations cleanly.
        fake_facade = mock.Mock()
        fake_facade.selected.return_value = {'layer': 'tab'}
        fake_facade.load.return_value = (None, None)
        with mock.patch.object(store_mod, '_TRANSACTION_MODE', True), \
                mock.patch.object(store_mod, '_TRANSACTION_FACADE', fake_facade):
            with self.assertRaises(RuntimeError):
                with store_mod._temporary_store_root(Path('.')):
                    pass
            with self.assertRaises(RuntimeError):
                store_mod._ensure_clean_store()
            with self.assertRaises(RuntimeError):
                store_mod.write_modular_state({})
            with self.assertRaises(RuntimeError):
                store_mod.normalize_modular_bookmark_filenames()
            with self.assertRaises(RuntimeError):
                store_mod.read_modular_state(apply_selection=False)
            fake_facade.selected.return_value = {'layer': 'store'}
            with self.assertRaises(FileNotFoundError):
                store_mod.read_modular_state(apply_selection=True)


if __name__ == '__main__':
    unittest.main()
