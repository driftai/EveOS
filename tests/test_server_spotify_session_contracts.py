"""Exercise managed browser and direct routing without Windows, network or credentials."""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from server_modules import audioflix_spotify_browser as browser
from server_modules import audioflix_spotify_edge as edge
from server_modules import audioflix_spotify_engine_direct_worker as worker
from tools.smoke.audioflix_spotify_status_reads_smoke import FakeHelper, manager_for


class SessionSnapshotTests(unittest.TestCase):
    def test_match_and_reachability_use_the_same_helper_snapshot(self):
        helper = FakeHelper()
        manager = manager_for(helper)
        session = {'sessionId': manager._session_id}
        healthy = helper.request('GET', '/status')
        with patch.object(manager, '_request', side_effect=[healthy, ConnectionError('gone')]) as request:
            before = manager.session_status(session)
            self.assertTrue(before['sessionMatch'] and before['helperReachable'])
            self.assertEqual(request.call_count, 1)
            after = manager.session_status(session)
        self.assertEqual(request.call_count, 2)
        self.assertFalse(after['helperReachable'] or after['sessionMatch'])
        self.assertEqual(after['lastError'], 'gone')
        self.assertNotIn(manager._session_id, repr(before))
        self.assertNotIn(manager._token, repr(before))
        self.assertFalse(manager.session_status({'sessionId': 'wrong'})['sessionMatch'])

    def test_helper_transport_preserves_errors_and_rejects_non_object_responses(self):
        manager = browser.SpotifyBrowserManager()
        with self.assertRaisesRegex(RuntimeError, 'not running'):
            manager._request('GET', '/status')
        manager._port, manager._token = 31337, 'fake'
        with patch.object(browser.urllib.request, 'urlopen', side_effect=[
            io.BytesIO(b'{"ok":true}'), io.BytesIO(b'[]'),
            HTTPError('fixture', 409, '', {}, io.BytesIO(b'{"ok":false,"reason":"busy"}')),
            HTTPError('fixture', 502, '', {}, io.BytesIO(b'not json')),
        ]) as send:
            self.assertTrue(manager._request('POST', '/volume', {'volume': 0.5}, timeout=3)['ok'])
            req = send.call_args.args[0]
            self.assertEqual((req.full_url, req.method, json.loads(req.data)),
                             ('http://127.0.0.1:31337/volume', 'POST', {'volume': 0.5}))
            self.assertEqual(send.call_args.kwargs, {'timeout': 3})
            self.assertEqual(req.get_header('X-eveos-spotify-token'), 'fake')
            self.assertFalse(manager._request('GET', '/status')['ok'])
            self.assertEqual(manager._request('GET', '/status')['reason'], 'busy')
            with self.assertRaisesRegex(RuntimeError, 'HTTP 502'):
                manager._request('GET', '/status')

    def test_stale_session_cannot_send_volume_and_helper_errors_remain_bounded(self):
        manager = manager_for(FakeHelper())
        with patch.object(manager, '_request', side_effect=lambda method, *args, **kw: (
                {'ok': True} if method == 'GET' else {'ok': True, 'body': args[1]})) as send:
            self.assertFalse(manager.set_volume({'sessionId': 'stale', 'volume': 1})['ok'])
            self.assertEqual(send.call_count, 1)
            result = manager.qualify_volume({'volume': 8})
            self.assertEqual((result['sessionMatch'], result['body']['volume']), (True, 1))
            self.assertEqual(result['body']['sessionId'], manager._session_id)
            self.assertEqual(manager.list_playlist({'url': '   list  '})['body'], {'url': 'list'})
            auth = manager.auth({'openLogin': True, 'url': 'x'*2500})['body']
            self.assertEqual(auth, {'openLogin': True, 'url': 'x'*2000})
            for operation in (manager.auth, manager.list_playlist, manager.set_volume):
                send.side_effect = [{'ok': True}, OSError('z'*900)]
                failure = operation({'sessionId': manager._session_id})
                self.assertFalse(failure['ok'])
                self.assertEqual(failure['reason'], 'z'*300)
            send.side_effect = OSError('offline')
            for operation in (manager.auth, manager.list_playlist, manager.qualify_volume, manager.set_volume):
                self.assertFalse(operation()['ok'])

    def test_startup_caches_capabilities_and_cleans_up_after_launch_failure_or_shutdown(self):
        manager = browser.SpotifyBrowserManager()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = root / 'browser'
            env = dict(nodeAvailable=True, playwrightAvailable=True, helperExists=True)
            with (patch.object(browser, '_profile_dir', return_value=profile),
                  patch.object(browser, '_runtime_dir', return_value=root),
                  patch.object(browser, '_node_playwright_probe', side_effect=lambda: dict(env)) as probe,
                  patch.object(browser, '_allocate_loopback_port', return_value=31337),
                  patch.object(browser.subprocess, 'Popen', side_effect=OSError('blocked')) as launch,
                  patch.object(manager, '_request') as send):
                self.assertFalse(manager.start({'pageUrl': 'https://fixture.invalid'})['ok'])
                launch.assert_not_called()
                first = manager.environment_status()
                first.clear()
                self.assertTrue(manager.environment_status()['nodeAvailable'])
                self.assertEqual(probe.call_count, 1)
                for key in env:
                    env[key] = False
                    self.assertFalse(manager.start()['ok'])
                    env[key] = True
                launch.assert_not_called()
                self.assertIn('blocked', manager.start()['reason'])
                self.assertEqual((manager._log_handle, manager._port, manager._session_id), (None, 0, ''))
                child = Mock()
                child.poll.return_value = None
                launch.side_effect = None
                launch.return_value = child
                send.return_value = {'ok': True, 'state': 'ready', 'pageAttached': True}
                try:
                    result = manager.start()
                    self.assertTrue(result['managed'] and result['sessionPresent'])
                    self.assertNotIn(manager._token, launch.call_args.args[0])
                    self.assertEqual(launch.call_args.kwargs['env']['EVEOS_SPOTIFY_BROWSER_TOKEN'], manager._token)
                    self.assertTrue(manager.start({'pageUrl': 'http://localhost:8765/EveOS.html'})['ok'])
                    self.assertEqual(launch.call_count, 2)
                    self.assertIn('/open', [c.args[1] for c in send.call_args_list])
                    log = manager._log_handle
                    child.poll.side_effect = [None, 0, 0]
                    self.assertEqual(manager.stop()['state'], 'stopped')
                    self.assertTrue(log.closed)
                    self.assertTrue(manager.stop()['alreadyStopped'])
                    self.assertEqual((manager._process, manager._token, manager._session_id), (None, '', ''))
                    child.terminate.assert_not_called()
                finally:
                    if manager._log_handle:
                        manager._log_handle.close()


class DirectRouteTests(unittest.TestCase):
    def test_only_exact_executable_and_profile_are_owned(self):
        def proc(pid, args, exe='beta', name='msedge.exe'):
            return Obj(info=dict(pid=pid, create_time=pid+100, name=name, exe=exe, cmdline=args))

        processes = [proc(1, ['--user-data-dir="mine"']), proc(2, ['--USER-DATA-DIR', '"mine"']),
                     proc(3, ['--user-data-dir=other']), proc(4, ['--user-data-dir']),
                     proc(5, [], exe='stable'), proc(6, [], name='other.exe'), Obj(info={'name': None})]
        with patch.dict(sys.modules, psutil=Obj(process_iter=lambda attrs: processes)):
            self.assertEqual(worker.find_beta(Path('mine'), Path('beta')), ({1: 101, 2: 102}, {3: 103, 4: 104}))

    def test_restore_respects_pid_reuse_external_changes_and_readback_failures(self):
        current = {1: 'target', 2: 'target', 3: 'manual', 4: 'target', 5: 'prior'}
        backend = Mock()
        backend.get.side_effect = current.__getitem__
        backend.set.side_effect = lambda pid, value: current.update({pid: value}) if pid != 4 else None
        def process(pid):
            if pid == 6:
                raise ProcessLookupError()
            return Obj(create_time=lambda: 500 if pid == 2 else 100)
        with patch.dict(sys.modules, psutil=Obj(Process=process)):
            result = worker.restored_route(backend, {pid: (100, 'prior') for pid in range(1, 7)}, 'target')
        # Already-restored and manually changed routes are no longer worker-owned.
        # Only a verified write earns a restoration receipt.
        self.assertEqual(result, ([1], [2, 4, 6]))
        self.assertEqual([c.args[0] for c in backend.get.call_args_list], [1, 1, 3, 4, 4, 5])
        self.assertEqual([c.args for c in backend.set.call_args_list], [(1, 'prior'), (4, 'prior')])
        self.assertEqual(current, {1: 'prior', 2: 'target', 3: 'manual', 4: 'target', 5: 'prior'})

    def test_device_enumeration_uses_active_owned_sessions_even_on_nondefault_endpoints(self):
        from contextlib import nullcontext
        def ctl(pid, state=1):
            return Obj(GetState=lambda: state, QueryInterface=lambda _: Obj(ProcessId=pid))
        sessions = [None, ctl(8, 0), ctl(42), ctl(8)]
        collection = Obj(GetCount=lambda: len(sessions), GetSession=sessions.__getitem__)
        device = Obj(AudioSessionManager=Obj(GetSessionEnumerator=lambda: collection))
        enumerator = Mock()
        enumerator.GetDevice.side_effect = [OSError('stale'), None, device]
        utilities = Obj(GetDeviceEnumerator=lambda: enumerator, CreateDevice=lambda value: value)
        modules = {'pycaw.pycaw': Obj(AudioUtilities=utilities), 'pycaw.utils': Obj(AudioSession=lambda x: x),
                   'pycaw.api.audiopolicy': Obj(IAudioSessionControl2=object())}
        devices = [Obj(id=str(i), name=name) for i, name in enumerate(
            ('disabled', 'default', 'CABLE Input (VB-Audio Virtual Cable)'))]
        backend = Obj(com_initialized=nullcontext, war=Obj(list_output_devices=lambda: devices))
        with patch.dict(sys.modules, modules):
            self.assertEqual(worker.active_sessions(backend, {}), [])
            self.assertEqual(worker.active_sessions(backend, {8: 100}), [(8, '2', Obj(ProcessId=8))])
        self.assertIs(edge._unique_cable(backend), devices[2])
        devices.append(devices[2])
        with self.assertRaisesRegex(RuntimeError, 'found 2'):
            edge._unique_cable(backend)

    def simulate(self, frames, overlap=False, write_ok=True):
        backend = Mock()
        backend.resolve.return_value = Obj(id='target', name='Speakers')
        current = {23: 'old'}
        backend.get.side_effect = current.__getitem__
        if write_ok:
            backend.set.side_effect = current.__setitem__
        native = Obj(NativeWindowsBackend=lambda: backend)
        process = Obj(Process=lambda pid: Obj(create_time=lambda: 100))
        stop = Mock()
        stop.wait.side_effect = [False] * len(frames) + [True]
        output = io.StringIO()
        observations = iter(frames)
        def find(*_):
            backend.active = next(observations)
            return ({23: 100} if backend.active is not None else {}, {33: 100})
        def sessions(_, pids):
            if 33 in pids:
                return [(33, 'other', None)] if overlap else []
            return [(23, backend.active, None), (99, 'foreign', None)]
        argv = ['worker', 'profile', 'Microsoft/Edge Beta/Application/msedge.exe', 'sd:2']
        with (patch.dict(sys.modules, {'server_modules.audioflix_spotify_windows_output': native, 'psutil': process}),
              patch.object(worker, 'os', Obj(name='nt')), patch.object(sys, 'argv', argv),
              patch.object(Path, 'is_file', return_value=True), patch.object(Path, 'is_dir', return_value=True),
              patch.object(worker, 'threading', Obj(Event=lambda: stop, Thread=Mock())),
              patch.object(worker, 'find_beta', side_effect=find), patch.object(worker, 'active_sessions', side_effect=sessions),
              redirect_stdout(output)):
            code = worker.main()
        self.assertEqual(current, {23: 'old'})
        return code, [json.loads(line) for line in output.getvalue().splitlines()], backend

    def test_route_needs_audible_confirmation_and_restores_exact_prior_output(self):
        code, events, backend = self.simulate([None, None, 'old', 'target', 'target'])
        self.assertEqual(code, 0)
        self.assertEqual([e['kind'] for e in events], ['ready', 'pending', 'pending', 'routed', 'restored'])
        self.assertEqual([e['reason'] for e in events[1:3]], ['awaiting-owned-beta-browser', 'no-confirmed-audio-session'])
        self.assertEqual(events[3]['pids'], [23])
        self.assertEqual(events[-1], {'kind': 'restored', 'count': 1, 'uncertainPids': []})
        self.assertEqual([c.args for c in backend.set.call_args_list], [(23, 'target'), (23, 'old')])

    def test_conflict_and_failed_readback_never_claim_a_route(self):
        code, rows, backend = self.simulate(['old'], overlap=True)
        self.assertEqual((code, rows[1]['code']), (9, 'another-edge-beta-audio-session-active'))
        backend.set.assert_not_called()
        code, rows, _ = self.simulate(['old'], write_ok=False)
        self.assertEqual((code, rows[1]['detail']), (8, 'readback-failed'))
        self.assertEqual([e['kind'] for e in rows], ['ready', 'error', 'restored'])
