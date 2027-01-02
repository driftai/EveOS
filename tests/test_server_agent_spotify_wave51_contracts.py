"""Wave 51 HIGH behavioral contracts for server_controller, agent_management_api, spotify_presentation, and spotify_windows_output."""
from __future__ import annotations

from contextlib import contextmanager, redirect_stdout
from http import HTTPStatus
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server_modules import (  # noqa: E402
    agent_document_library,
    agent_management_api as am_api,
    agent_management_store,
    agent_portability,
    audioflix_spotify_browser as sp_browser,
    audioflix_spotify_presentation as sp_pres,
    audioflix_spotify_windows_output as sp_win,
    gemini_control,
    tlo_definition,
)


def _load_server_controller():
    path = ROOT / 'server' / 'gemini-backend' / 'scripts' / 'server_controller.py'
    spec = importlib.util.spec_from_file_location('wave51_srv_ctrl', path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class _FakeApiHandler:
    def __init__(self, *, host='127.0.0.1', headers=None, body=b''):
        self.client_address = (host, 41234)
        self.headers = dict(headers or {})
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.status = None
        self.close_connection = False

    def send_response(self, code):
        self.status = int(code)

    def send_header(self, _k, _v):
        pass

    def end_headers(self):
        pass

    def json_body(self):
        return json.loads(self.wfile.getvalue().decode('utf-8'))


class ServerControllerAndAgentApiTests(unittest.TestCase):
    def test_server_controller_run_menu_and_errors(self):
        mod = _load_server_controller()
        with mock.patch.object(mod.subprocess, 'run') as m_run:
            mod.run_menu()
            mod.run_menu('stop')
        self.assertEqual(m_run.call_count, 2)
        self.assertEqual(m_run.call_args_list[1].args[0][-1], 'stop')

        buf = io.StringIO()
        with mock.patch.object(mod.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'cmd')), \
                redirect_stdout(buf):
            mod.run_menu('status')
        self.assertIn('Error running menu', buf.getvalue())

        buf2 = io.StringIO()
        with mock.patch.object(Path, 'is_file', return_value=False), redirect_stdout(buf2):
            mod.run_menu()
        self.assertIn('Canonical Gemini menu not found', buf2.getvalue())

    def test_agent_management_api_auth_get_post_and_error_paths(self):
        # Authorization denies untrusted origin and remote hosts.
        h_evil = _FakeApiHandler(headers={'Origin': 'https://evil.example'})
        self.assertFalse(am_api.authorize_local_ui(h_evil))
        self.assertEqual(h_evil.status, HTTPStatus.FORBIDDEN)
        self.assertTrue(am_api.authorize_local_ui(_FakeApiHandler(headers={'Origin': 'http://127.0.0.1:8765'})))

        # _read_body edge cases.
        self.assertEqual(am_api._read_body(_FakeApiHandler(headers={'Content-Length': 'bad'}))[1], 'Empty request body')
        h_big = _FakeApiHandler(headers={'Content-Length': str(am_api.MAX_BODY_BYTES + 1)})
        self.assertIn('exceeds', am_api._read_body(h_big)[1])
        self.assertTrue(h_big.close_connection)
        self.assertEqual(am_api._read_body(_FakeApiHandler(headers={'Content-Length': '4'}, body=b'{bad'))[1], 'Invalid JSON body')
        self.assertEqual(am_api._read_body(_FakeApiHandler(headers={'Content-Length': '2'}, body=b'[]'))[1], 'Request body must be an object')

        # GET endpoints (all 6 + unknown + domain 400 + unexpected 500 + missing TLO).
        self.assertFalse(am_api.handle_get_request(_FakeApiHandler(), '/api/other', {}))
        with mock.patch.object(gemini_control, 'request_can_control', return_value=True), \
                mock.patch.object(agent_management_store, 'load_store', return_value=({'agents': [{'id': 'tlo'}]}, True)), \
                mock.patch.object(tlo_definition, 'load', return_value={'id': 'tlo'}), \
                mock.patch.object(agent_document_library, 'catalog', return_value=[{'path': 'a.md'}]), \
                mock.patch.object(agent_document_library, 'read', return_value={'path': 'a.md', 'text': 'hi'}), \
                mock.patch.object(agent_portability, 'export_bundle', return_value={'schema': 'v1'}), \
                mock.patch.object(agent_management_store, 'scoped_projection', return_value={'scope': 'default'}):
            for p, q in (
                (am_api.BASE_PATH, {}),
                (f'{am_api.BASE_PATH}/definition', {}),
                (f'{am_api.BASE_PATH}/documents', {}),
                (f'{am_api.BASE_PATH}/documents/file', {'path': ['a.md']}),
                (f'{am_api.BASE_PATH}/portable/export', {}),
                (f'{am_api.BASE_PATH}/projection', {'agentId': ['tlo']}),
            ):
                h = _FakeApiHandler()
                self.assertTrue(am_api.handle_get_request(h, p, q))
                self.assertEqual(h.status, HTTPStatus.OK)

        with mock.patch.object(agent_management_store, 'load_store', return_value=({'agents': []}, True)):
            h_400 = _FakeApiHandler()
            am_api.handle_get_request(h_400, f'{am_api.BASE_PATH}/definition', {})
            self.assertEqual(h_400.status, HTTPStatus.BAD_REQUEST)
        with mock.patch.object(agent_document_library, 'catalog', side_effect=RuntimeError('boom')), \
                mock.patch.object(am_api.logger, 'exception'):
            h_500 = _FakeApiHandler()
            am_api.handle_get_request(h_500, f'{am_api.BASE_PATH}/documents', {})
            self.assertEqual(h_500.status, HTTPStatus.INTERNAL_SERVER_ERROR)

        # POST endpoints (all 5 + unknown + bad body + domain 400 + unexpected 500).
        self.assertFalse(am_api.handle_post_request(_FakeApiHandler(), '/api/other'))
        h_empty = _FakeApiHandler()
        self.assertTrue(am_api.handle_post_request(h_empty, f'{am_api.BASE_PATH}/save'))
        self.assertEqual(h_empty.status, HTTPStatus.BAD_REQUEST)

        body = json.dumps({'bundle': {}, 'path': 'a.md', 'text': 'hi', 'expectedRevision': 'r1', 'agent': {'id': 'tlo'}}).encode('utf-8')
        hdr = {'Content-Length': str(len(body))}
        with mock.patch.object(agent_portability, 'preview', return_value={'changes': []}), \
                mock.patch.object(agent_portability, 'apply', return_value={'applied': True}), \
                mock.patch.object(agent_document_library, 'save', return_value={'path': 'a.md'}), \
                mock.patch.object(tlo_definition, 'save', return_value={'ok': True}), \
                mock.patch.object(agent_management_store, 'save_agent', return_value={'id': 'tlo'}):
            for p in (
                f'{am_api.BASE_PATH}/portable/preview',
                f'{am_api.BASE_PATH}/portable/apply',
                f'{am_api.BASE_PATH}/documents/file',
                f'{am_api.BASE_PATH}/definition',
                f'{am_api.BASE_PATH}/save',
            ):
                h = _FakeApiHandler(headers=hdr, body=body)
                self.assertTrue(am_api.handle_post_request(h, p))
                self.assertEqual(h.status, HTTPStatus.OK)

        with mock.patch.object(agent_management_store, 'save_agent', side_effect=agent_management_store.AgentStoreError('bad')):
            h = _FakeApiHandler(headers=hdr, body=body)
            am_api.handle_post_request(h, f'{am_api.BASE_PATH}/save')
            self.assertEqual(h.status, HTTPStatus.BAD_REQUEST)
        with mock.patch.object(agent_management_store, 'save_agent', side_effect=RuntimeError('crash')), \
                mock.patch.object(am_api.logger, 'exception'):
            h = _FakeApiHandler(headers=hdr, body=body)
            am_api.handle_post_request(h, f'{am_api.BASE_PATH}/save')
            self.assertEqual(h.status, HTTPStatus.INTERNAL_SERVER_ERROR)


class SpotifyPresentationAndWindowsOutputTests(unittest.TestCase):
    def test_spotify_presentation_modes_window_lookup_and_lifecycle(self):
        self.assertIn('/tools/audioflix/spotify-engine.html', sp_pres._normalize_engine_url('http://127.0.0.1:8765/audioflix-spotify-engine.html'))
        self.assertIn('playwright=headless', sp_pres._page_for_mode('http://127.0.0.1:8765/tools/audioflix/spotify-engine.html', 'headless'))
        self.assertNotIn('playwright=headless', sp_pres._page_for_mode('http://127.0.0.1:8765/tools/audioflix/spotify-engine.html?playwright=headless', 'hidden'))
        self.assertTrue(sp_pres._is_headless({'browserChannel': 'msedge-headless'}))

        # _managed_profile_process: matching, missing, timeout, non-nt.
        with mock.patch.object(sp_pres.os, 'name', 'nt'), \
                mock.patch.object(sp_pres.subprocess, 'run', return_value=mock.Mock(stdout='msedge.exe --user-data-dir="C:\\Prof\\Spot"')):
            self.assertTrue(sp_pres._managed_profile_process(123, 'C:/Prof/Spot'))
        with mock.patch.object(sp_pres.os, 'name', 'nt'), \
                mock.patch.object(sp_pres.subprocess, 'run', side_effect=subprocess.TimeoutExpired(['pwsh'], 2)):
            self.assertFalse(sp_pres._managed_profile_process(123, 'C:/Prof/Spot'))
        self.assertFalse(sp_pres._managed_profile_process(0, 'C:/Prof/Spot'))

        # _apply_window_mode: headless, window found, window missing.
        self.assertEqual(sp_pres._apply_window_mode('headless')['windowFound'], False)
        with mock.patch.object(sp_pres.os, 'name', 'nt'), \
                mock.patch.object(sp_pres, '_find_engine_window', return_value=0):
            self.assertIn('warning', sp_pres._apply_window_mode('hidden'))
        fake_u32 = mock.Mock()
        with mock.patch.object(sp_pres.os, 'name', 'nt'), \
                mock.patch.object(sp_pres, '_find_engine_window', return_value=777), \
                mock.patch.object(sp_pres.ctypes, 'windll', mock.Mock(user32=fake_u32)):
            res = sp_pres._apply_window_mode('window')
            self.assertTrue(res['windowFound'])
            fake_u32.ShowWindowAsync.assert_called_once()

        # status, ensure_engine, set_presentation (invalid + headless/window switch), stop_engine, restore_for_auth.
        prev_mode = sp_pres._mode
        try:
            sp_pres._mode = 'hidden'
            sp_pres._forget_window()
            self.assertFalse(sp_pres.set_presentation({'mode': 'invalid'})['ok'])
            with mock.patch.object(sp_browser, 'status', return_value={'browserRunning': True, 'browserChannel': 'msedge', 'helperReachable': True, 'pageUrl': sp_pres._DEFAULT_ENGINE_URL}), \
                    mock.patch.object(sp_browser, 'stop', return_value={'ok': True}) as m_stop, \
                    mock.patch.object(sp_browser, 'start', return_value={'ok': True, 'helperReachable': True}) as m_start, \
                    mock.patch.object(sp_pres, '_apply_window_mode', return_value={'ok': True, 'presentation': 'headless', 'windowFound': False}):
                self.assertEqual(sp_pres.status()['presentation'], 'hidden')
                res_h = sp_pres.set_presentation({'mode': 'headless'})
                self.assertEqual(res_h['previousPresentation'], 'hidden')
                self.assertEqual(res_h['presentation'], 'headless')
                self.assertGreaterEqual(m_stop.call_count, 1)
                self.assertIn('playwright=headless', m_start.call_args.args[0]['pageUrl'])
                res_auth = sp_pres.restore_for_auth()
                self.assertEqual(res_auth['presentation'], 'window')
                res_stop = sp_pres.stop_engine()
                self.assertEqual(res_stop['presentation'], 'window')
        finally:
            sp_pres._mode = prev_mode
            sp_pres._forget_window()

    def test_spotify_windows_output_resolve_native_backend_and_owned_route(self):
        # resolve_output guards + exact & MME prefix matching.
        pa = mock.Mock()
        ep1 = types.SimpleNamespace(id='dev-1', name='Speakers (Realtek High Definition Audio)')
        ep2 = types.SimpleNamespace(id='dev-2', name='Headphones (USB Studio DAC Pro Audio)')
        with self.assertRaises(ValueError):
            sp_win.resolve_output('bad', pa, [ep1])
        pa.query_devices.return_value = {'max_output_channels': 0, 'name': ep1.name}
        with self.assertRaises(ValueError):
            sp_win.resolve_output('sd:1', pa, [ep1])
        pa.query_devices.return_value = {'max_output_channels': 2, 'name': 'Short'}
        with self.assertRaises(ValueError):
            sp_win.resolve_output('sd:1', pa, [ep1])
        pa.query_devices.return_value = {'max_output_channels': 2, 'name': ep1.name}
        self.assertEqual(sp_win.resolve_output('sd:1', pa, [ep1, ep2]).id, 'dev-1')
        pa.query_devices.return_value = {'max_output_channels': 2, 'name': ep1.name[:28]}
        self.assertEqual(sp_win.resolve_output('sd:1', pa, [ep1, ep2]).id, 'dev-1')
        with self.assertRaises(ValueError):
            sp_win.resolve_output('sd:1', pa, [ep1, types.SimpleNamespace(id='dup', name=ep1.name)])

        # NativeWindowsBackend: non-win32 guard, mocked init + get/set/resolve/volume.
        with mock.patch.object(sp_win.sys, 'platform', 'linux'):
            with self.assertRaises(RuntimeError):
                sp_win.NativeWindowsBackend()

        @contextmanager
        def _fake_com():
            yield

        class _FakeFactory:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def get_persisted_default_endpoint(self, pid, flow, role): return f'packed:{pid}'
            def set_persisted_default_endpoint(self, pid, flow, role, dev): set_calls.append((pid, role, dev))

        set_calls = []
        fake_vol = mock.Mock()
        fake_session_obj = mock.Mock(ProcessId=101, SimpleAudioVolume=fake_vol)
        fake_ctl = mock.Mock()
        fake_enum = mock.Mock()
        fake_enum.GetCount.return_value = 2
        fake_enum.GetSession.side_effect = [None, fake_ctl]
        fake_wrapped = mock.Mock(AudioSessionManager=mock.Mock(GetSessionEnumerator=mock.Mock(return_value=fake_enum)))
        fake_au = mock.Mock(
            GetDeviceEnumerator=mock.Mock(return_value=mock.Mock(GetDevice=mock.Mock(return_value=object()))),
            CreateDevice=mock.Mock(return_value=fake_wrapped),
        )
        fake_proc = mock.Mock(pid=100, children=mock.Mock(return_value=[mock.Mock(pid=101)]))
        backend = object.__new__(sp_win.NativeWindowsBackend)
        backend.sd = pa
        backend.war = mock.Mock(list_output_devices=mock.Mock(return_value=[ep1]))
        backend.com_initialized = _fake_com
        backend.PolicyConfigFactory = _FakeFactory
        backend.pack_render_device_id = lambda x: f'P({x})'
        backend.unpack_device_id = lambda x: f'U({x})'
        backend.flow, backend.role = 0, 1
        self.assertEqual(backend.get(100), 'U(packed:100)')
        fake_pycaw_const = types.SimpleNamespace(ERole=types.SimpleNamespace(eConsole=types.SimpleNamespace(value=0), eMultimedia=types.SimpleNamespace(value=1)))
        fake_pycaw_mod = types.ModuleType('pycaw')
        fake_pycaw_pycaw = types.ModuleType('pycaw.pycaw')
        fake_pycaw_pycaw.AudioUtilities = fake_au
        fake_pycaw_utils = types.ModuleType('pycaw.utils')
        fake_pycaw_utils.AudioSession = lambda _x: fake_session_obj
        fake_pycaw_api = types.ModuleType('pycaw.api.audiopolicy')
        fake_pycaw_api.IAudioSessionControl2 = object()
        fake_psutil = types.ModuleType('psutil')
        fake_psutil.Process = lambda _pid: fake_proc
        with mock.patch.dict(sys.modules, {
            'pycaw': fake_pycaw_mod, 'pycaw.constants': fake_pycaw_const,
            'pycaw.pycaw': fake_pycaw_pycaw, 'pycaw.utils': fake_pycaw_utils,
            'pycaw.api': types.ModuleType('pycaw.api'), 'pycaw.api.audiopolicy': fake_pycaw_api,
            'psutil': fake_psutil,
        }):
            backend.set(100, 'dev-1')
            self.assertEqual(len(set_calls), 2)
            self.assertEqual(sp_win.NativeWindowsBackend.process_ids(100), [100, 101])
            self.assertEqual(backend.volume(100, 0.5, 'dev-1'), 1)
            fake_vol.SetMasterVolume.assert_called_once_with(0.5, None)

        # OwnedWindowsRoute edge cases: preflight error, mismatch rollback, volume 2-arg fallback, manual override restore.
        state = {10: 'old-dev', 11: 'old-dev'}
        class _FakeBackend:
            def resolve(self, _sd): return ep1
            def process_ids(self, root): return [root, root + 1]
            def get(self, pid): return state[pid]
            def set(self, pid, dev): state[pid] = dev
            def volume(self, pid, gain): return 2  # 2-arg legacy signature
        route = sp_win.OwnedWindowsRoute(_FakeBackend())
        with self.assertRaises(ValueError):
            route.apply(0, 'sd:1')
        with self.assertRaises(RuntimeError):
            route.volume(0.5)
        self.assertEqual(route.restore()['status'], 'not-owned')
        applied = route.apply(10, 'sd:1')
        self.assertTrue(applied['ok'])
        with self.assertRaises(RuntimeError):
            route.apply(99, 'sd:1')
        self.assertEqual(route.volume(1.5), {'ok': True, 'status': 'applied', 'sessions': 2, 'gain': 1.0})
        state[10] = 'user-manual-override'
        restored = route.restore()
        self.assertEqual(restored['preservedPids'], [10])
        self.assertEqual(restored['restoredPids'], [11])
        self.assertEqual(state[10], 'user-manual-override')
        self.assertEqual(state[11], 'old-dev')


if __name__ == '__main__':
    unittest.main()
