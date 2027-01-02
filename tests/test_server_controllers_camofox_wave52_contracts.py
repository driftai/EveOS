"""Wave 52 HIGH behavioral contracts for camofox_metadata and World Book / Local MoE / Bookmark Intel / Piano controllers."""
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
    bookmark_intel_control as bi_ctrl,
    camofox_metadata as cf_meta,
    eveos_console_prefs,
    eveos_exposure,
    gemini_control,
    local_moe_control as moe_ctrl,
    piano_player_control as piano_ctrl,
    world_book_control as wb_ctrl,
)


class _FakeHttpHandler:
    def __init__(self, host='127.0.0.1'):
        self.client_address = (host, 42000)
        self.headers = {}
        self.wfile = io.BytesIO()
        self.status = None

    def send_response(self, code):
        self.status = int(code)

    def send_header(self, _k, _v):
        pass

    def end_headers(self):
        pass

    def json_body(self):
        return json.loads(self.wfile.getvalue().decode('utf-8'))


class CamofoxMetadataContractsTests(unittest.TestCase):
    def test_snapshot_title_description_image_scoring_and_metadata_builder(self):
        self.assertTrue(cf_meta._looks_blocked_text('Attention Required! | Cloudflare'))
        self.assertEqual(cf_meta._clean_title('  Just a moment...  '), 'CLOUDFLARE_BLOCK')
        self.assertTrue(cf_meta._looks_generic_title('example.com', 'https://www.example.com/item-1'))
        self.assertTrue(cf_meta._looks_generic_title('item-1', 'https://www.example.com/item-1'))
        self.assertFalse(cf_meta._looks_generic_title('CLOUDFLARE_BLOCK', 'https://example.com'))

        snapshot = (
            '- heading "Home"\n'
            '- heading "Site Logo"\n'
            '- heading "Starlight Chronicles Vol 7 — Complete Orbital Edition"\n'
            '- link "Click here for something very long that should be ignored as description"\n'
            '- text: An epic sci-fi anthology exploring orbital stations and maps.\n'
        )
        images = [
            {'src': 'https://cdn.example.com/logo.png', 'width': 400, 'height': 400},
            {'src': 'https://example.com/favicon-32.png', 'width': 32, 'height': 32},
            {'src': 'https://example.com/related-sidebar.svg', 'width': 60, 'height': 60, 'className': 'sidebar'},
            {'src': 'https://example.com/cover-poster.jpg', 'width': 600, 'height': 800,
             'alt': 'Starlight Chronicles cover art', 'title': 'Starlight Chronicles', 'source': 'og_image'},
        ]
        meta = cf_meta._build_metadata_from_snapshot(
            'https://example.com/comics/starlight',
            snapshot, images, 'https://example.com/comics/starlight',
            dom_metadata={'coverCandidates': [{'src': 'https://example.com/small.png', 'width': 50, 'height': 50}]},
        )
        self.assertEqual(meta['title'], 'Starlight Chronicles Vol 7 — Complete Orbital Edition')
        self.assertIn('orbital stations', meta['description'])
        self.assertEqual(meta['coverUrl'], 'https://example.com/cover-poster.jpg')
        self.assertEqual(meta['icon'], 'https://example.com/favicon-32.png')
        self.assertFalse(meta['blocked'])
        self.assertTrue(meta['quality']['hasCover'] and meta['quality']['hasDescription'])

        # Generic snapshot title falls back to non-generic DOM title; blocked text forces CLOUDFLARE_BLOCK.
        dom_fallback = cf_meta._build_metadata_from_snapshot(
            'https://example.com/home', '- heading "Home"\n', [], '', dom_metadata={'title': 'Real DOM Title'},
        )
        self.assertEqual(dom_fallback['title'], 'Real DOM Title')
        blocked_meta = cf_meta._build_metadata_from_snapshot(
            'https://example.com/x', 'Verify you are human please', [], '',
        )
        self.assertTrue(blocked_meta['blocked'])
        self.assertEqual(blocked_meta['title'], 'CLOUDFLARE_BLOCK')
        self.assertIsNone(cf_meta._pick_cover([{'src': 'https://x/logo.png', 'width': 10, 'height': 10}], 'https://x/'))


class WorldBookAndBookmarkIntelControlTests(unittest.TestCase):
    def test_world_book_port_prefix_fix_lifecycle_and_http_routes(self):
        # Regression: port 5000 must NOT match 127.0.0.1:50001 or remote :5000 (preventing taskkill on unrelated PIDs).
        sample_ns = (
            "  TCP    127.0.0.1:50001        0.0.0.0:0              LISTENING       7777\n"
            "  TCP    127.0.0.1:5000         0.0.0.0:0              LISTENING       8888\n"
            "  TCP    [::1]:5000             [::]:0                 LISTENING       9999\n"
            "  TCP    127.0.0.1:1234         127.0.0.1:5000         ESTABLISHED     6666\n"
        )
        with mock.patch.object(wb_ctrl, 'WORLD_BOOK_PORT', 5000), \
                mock.patch.object(wb_ctrl.os, 'name', 'nt'), \
                mock.patch.object(wb_ctrl.subprocess, 'run', return_value=mock.Mock(stdout=sample_ns)):
            self.assertEqual(wb_ctrl._listener_pids(), [8888, 9999])
        with mock.patch.object(wb_ctrl.os, 'name', 'posix'), \
                mock.patch.object(wb_ctrl.subprocess, 'run', return_value=mock.Mock(stdout='101 102')):
            self.assertEqual(wb_ctrl._listener_pids(), [101, 102])

        # Preference persistence, launch command, terminate guards, open_launcher, start/stop/restore, HTTP handlers.
        with tempfile.TemporaryDirectory() as tmp:
            pref = Path(tmp) / 'wb.json'
            with mock.patch.object(wb_ctrl, '_preference_path', return_value=pref):
                self.assertFalse(wb_ctrl._read_desired_state())
                wb_ctrl._write_desired_state(True)
                self.assertTrue(wb_ctrl._read_desired_state())

        self.assertFalse(wb_ctrl._terminate_pid(0))
        self.assertFalse(wb_ctrl._terminate_pid(os.getpid()))
        with mock.patch.object(wb_ctrl.os, 'name', 'posix'), mock.patch.object(wb_ctrl.os, 'kill'):
            self.assertTrue(wb_ctrl._terminate_pid(999991))

        # _health_payload falls back from /api/health to /api/config.
        c_bad = mock.Mock(getresponse=mock.Mock(return_value=mock.Mock(status=404, read=mock.Mock(return_value=b'{}'))))
        c_ok = mock.Mock(getresponse=mock.Mock(return_value=mock.Mock(
            status=200, read=mock.Mock(return_value=b'{"ok":true,"appVersion":"2.0"}'))))
        with mock.patch.object(wb_ctrl.http.client, 'HTTPConnection', side_effect=[c_bad, c_ok]):
            self.assertEqual(wb_ctrl._health_payload()['appVersion'], '2.0')

        # open_launcher branches: already running, non-nt, missing launcher, success.
        with mock.patch.object(wb_ctrl, '_status', return_value={'ok': True, 'running': True}):
            self.assertIn('already online', wb_ctrl.open_launcher()['message'])
        wb_launcher = wb_ctrl._launcher_path()
        with mock.patch.object(wb_ctrl, '_status', return_value={'ok': True, 'running': False}), \
                mock.patch.object(wb_ctrl, '_launcher_path', return_value=wb_launcher), \
                mock.patch.object(wb_ctrl.os, 'name', 'posix'):
            self.assertFalse(wb_ctrl.open_launcher()['ok'])
        with mock.patch.object(wb_ctrl, '_status', return_value={'ok': True, 'running': False}), \
                mock.patch.object(wb_ctrl.os, 'name', 'nt'), \
                mock.patch.object(wb_ctrl, '_powershell', return_value='pwsh.exe'), \
                mock.patch.object(wb_ctrl.subprocess, 'Popen'):
            self.assertEqual(wb_ctrl.open_launcher()['state'], 'selecting')

        # start_server (blocked + early exit) & stop_server (terminates listeners + kill fallback).
        fake_proc = mock.Mock(pid=3333)
        fake_proc.poll.return_value = 1
        with mock.patch.object(eveos_exposure, 'clear_state'), \
                mock.patch.object(wb_ctrl, '_write_desired_state'), \
                mock.patch.object(wb_ctrl, '_status', side_effect=[
                    {'ok': True, 'running': False, 'state': 'stopped'},
                    {'ok': True, 'running': False, 'state': 'stopped'},
                ]), \
                mock.patch.object(wb_ctrl, '_health_payload', return_value=None), \
                mock.patch.object(eveos_console_prefs, 'headless_for', return_value=True), \
                mock.patch.object(wb_ctrl.subprocess, 'Popen', return_value=fake_proc):
            res = wb_ctrl.start_server(persist=True)
            self.assertFalse(res['ok'])
            self.assertEqual(res['state'], 'error')

        live_proc = mock.Mock(pid=4444)
        live_proc.poll.return_value = None
        live_proc.wait.side_effect = subprocess.TimeoutExpired(['py'], 2)
        with mock.patch.object(wb_ctrl, '_PROCESS', live_proc), \
                mock.patch.object(wb_ctrl, '_write_desired_state'), \
                mock.patch.object(eveos_exposure, 'clear_state'), \
                mock.patch.object(wb_ctrl, '_health_payload', side_effect=[{'ok': True}, None]), \
                mock.patch.object(wb_ctrl, '_listener_pids', return_value=[4444]), \
                mock.patch.object(wb_ctrl, '_terminate_pid', return_value=True), \
                mock.patch.object(wb_ctrl, '_status', return_value={'ok': True, 'running': False}):
            self.assertTrue(wb_ctrl.stop_server(persist=False)['ok'])
            live_proc.kill.assert_called_once()

        # HTTP routes: GET status, POST forbidden/launch/start/stop/unknown.
        h = _FakeHttpHandler()
        with mock.patch.object(wb_ctrl, 'get_status', return_value={'ok': True}):
            self.assertTrue(wb_ctrl.handle_get_request(h, '/api/world-book/status'))
        self.assertFalse(wb_ctrl.handle_get_request(h, '/api/other'))
        self.assertFalse(wb_ctrl.handle_post_request(h, '/api/other'))
        h_forb = _FakeHttpHandler(host='10.0.0.9')
        self.assertTrue(wb_ctrl.handle_post_request(h_forb, '/api/world-book/start'))
        self.assertEqual(h_forb.status, 403)
        with mock.patch.object(gemini_control, 'request_can_control', return_value=True), \
                mock.patch.object(wb_ctrl, 'open_launcher', return_value={'ok': True}):
            h_ok = _FakeHttpHandler()
            self.assertTrue(wb_ctrl.handle_post_request(h_ok, '/api/world-book/launch'))
            self.assertEqual(h_ok.status, 200)

    def test_bookmark_intel_listener_pids_lifecycle_and_http_routes(self):
        # Windows LISTENING parse + POSIX lsof + _status wrapper PID fallback.
        ns_out = f"  TCP    127.0.0.1:{bi_ctrl.BOOKMARK_INTEL_PORT}    0.0.0.0:0    LISTENING    5511\n"
        with mock.patch.object(bi_ctrl.os, 'name', 'nt'), \
                mock.patch.object(bi_ctrl.subprocess, 'run', return_value=mock.Mock(stdout=ns_out)):
            self.assertEqual(bi_ctrl._listener_pids(), [5511])
        bi_root, bi_entry = bi_ctrl._tool_root(), bi_ctrl._entry_point()
        with mock.patch.object(bi_ctrl, '_tool_root', return_value=bi_root), \
                mock.patch.object(bi_ctrl, '_entry_point', return_value=bi_entry), \
                mock.patch.object(bi_ctrl.os, 'name', 'posix'), \
                mock.patch.object(bi_ctrl.subprocess, 'run', return_value=mock.Mock(stdout='6622')):
            self.assertEqual(bi_ctrl._listener_pids(), [6622])
            self.assertIn('--serve', bi_ctrl._launch_command())

        fake_proc = mock.Mock(pid=5522)
        fake_proc.poll.return_value = None
        with mock.patch.object(bi_ctrl, '_PROCESS', fake_proc), \
                mock.patch.object(bi_ctrl, '_health_payload', return_value={'ok': True, 'service': 'bookmark-intel', 'appVersion': '1.1'}), \
                mock.patch.object(bi_ctrl, '_port_open', return_value=True), \
                mock.patch.object(bi_ctrl, '_listener_pids', return_value=[]), \
                mock.patch.object(bi_ctrl, '_read_desired_state', return_value=True):
            st = bi_ctrl.get_status()
            self.assertEqual(st['pids'], [5522])
            self.assertEqual(st['state'], 'running')

        # start_server blocked & early exit; stop_server wrapper termination + clean release.
        with mock.patch.object(bi_ctrl, '_write_desired_state'), \
                mock.patch.object(bi_ctrl, '_status', return_value={'ok': True, 'running': False, 'state': 'blocked'}):
            self.assertFalse(bi_ctrl.start_server()['ok'])

        exited = mock.Mock(pid=5533)
        exited.poll.return_value = 1
        with mock.patch.object(bi_ctrl, '_write_desired_state'), \
                mock.patch.object(bi_ctrl, '_status', side_effect=[
                    {'ok': True, 'running': False, 'state': 'stopped'},
                    {'ok': True, 'running': False, 'state': 'stopped'},
                ]), \
                mock.patch.object(bi_ctrl, '_health_payload', return_value=None), \
                mock.patch.object(eveos_console_prefs, 'headless_for', return_value=True), \
                mock.patch.object(bi_ctrl.subprocess, 'Popen', return_value=exited):
            self.assertEqual(bi_ctrl.start_server()['state'], 'error')

        with mock.patch.object(bi_ctrl, '_PROCESS', fake_proc), \
                mock.patch.object(bi_ctrl, '_write_desired_state'), \
                mock.patch.object(bi_ctrl, '_health_payload', return_value={'ok': True}), \
                mock.patch.object(bi_ctrl, '_listener_pids', return_value=[5522]), \
                mock.patch.object(bi_ctrl, '_terminate_pid', return_value=True), \
                mock.patch.object(bi_ctrl, '_port_open', return_value=False), \
                mock.patch.object(bi_ctrl, '_status', return_value={'ok': True, 'running': False, 'state': 'stopped'}):
            self.assertTrue(bi_ctrl.stop_server()['ok'])

        # HTTP routes.
        h = _FakeHttpHandler()
        with mock.patch.object(bi_ctrl, 'get_status', return_value={'ok': True}):
            self.assertTrue(bi_ctrl.handle_get_request(h, '/api/bookmark-intel/status'))
        h_forb = _FakeHttpHandler(host='10.0.0.2')
        self.assertTrue(bi_ctrl.handle_post_request(h_forb, '/api/bookmark-intel/stop'))
        self.assertEqual(h_forb.status, 403)


class LocalMoeAndPianoControlTests(unittest.TestCase):
    def test_local_moe_status_start_stop_and_launchers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'config').mkdir()
            (root / 'state').mkdir()
            (root / 'app').mkdir()
            (root / 'app' / 'main.py').write_text('pass\n', encoding='utf-8')
            (root / 'config' / 'models.json').write_text(json.dumps({
                'default_model_id': 'm1', 'models': [{'id': 'm1', 'display_name': 'Model One', 'validation': 'ok'}],
            }), encoding='utf-8')
            with mock.patch.object(moe_ctrl, '_tool_root', return_value=root):
                self.assertEqual(moe_ctrl._configured_model()['label'], 'Model One')
                self.assertIn('run-harness', ' '.join(moe_ctrl._launch_command()))

                # _status conflict / external / needs-setup / stopped states.
                with mock.patch.object(moe_ctrl, '_port_open', side_effect=[True, False, False]), \
                        mock.patch.object(moe_ctrl, '_managed_runtime_pid', return_value=None):
                    st_conf = moe_ctrl._status(health=None, harness_pid=None)
                    self.assertEqual(st_conf['state'], 'blocked')

                with mock.patch.object(moe_ctrl, '_port_open', return_value=False), \
                        mock.patch.object(moe_ctrl, '_managed_runtime_pid', return_value=None), \
                        mock.patch.object(moe_ctrl, '_setup_ready', return_value=False):
                    self.assertIn('setup', moe_ctrl._status(health=None, harness_pid=None)['message'])

                # stop_server: external refusal, orphaned runtime cleanup, already stopped, full managed stop.
                with mock.patch.object(moe_ctrl, '_harness_health', return_value={'info': {'title': 'Local MoE Harness'}}), \
                        mock.patch.object(moe_ctrl, '_managed_harness_pid', return_value=None), \
                        mock.patch.object(moe_ctrl, '_managed_runtime_pid', return_value=None), \
                        mock.patch.object(moe_ctrl, '_live_details', return_value={}):
                    self.assertEqual(moe_ctrl.stop_server()['state'], 'external')

                with mock.patch.object(moe_ctrl, '_harness_health', return_value=None), \
                        mock.patch.object(moe_ctrl, '_managed_harness_pid', return_value=None), \
                        mock.patch.object(moe_ctrl, '_managed_runtime_pid', return_value=9001), \
                        mock.patch.object(moe_ctrl, '_terminate_owned_runtime', return_value=True), \
                        mock.patch.object(moe_ctrl, '_port_open', return_value=False):
                    self.assertIn('orphaned runtime stopped', moe_ctrl.stop_server()['message'])

                with mock.patch.object(moe_ctrl, '_harness_health', return_value=None), \
                        mock.patch.object(moe_ctrl, '_managed_harness_pid', return_value=9002), \
                        mock.patch.object(moe_ctrl, '_managed_runtime_pid', return_value=None), \
                        mock.patch.object(moe_ctrl, '_terminate_owned', return_value=True), \
                        mock.patch.object(moe_ctrl, '_port_open', return_value=False):
                    self.assertIn('stopped', moe_ctrl.stop_server()['message'])

                # start_server: needs-setup & early exit error.
                with mock.patch.object(moe_ctrl, '_status', return_value={'ok': True, 'running': False, 'state': 'stopped', 'setupReady': False}):
                    self.assertEqual(moe_ctrl.start_server()['state'], 'needs-setup')

                # open_launcher (stopped vs running) & open_setup (missing vs present).
                with mock.patch.object(moe_ctrl, 'get_status', return_value={'ok': True, 'running': False, 'url': 'http://127.0.0.1:8000/'}):
                    self.assertFalse(moe_ctrl.open_launcher()['ok'])
                with mock.patch.object(moe_ctrl, 'get_status', return_value={'ok': True, 'running': True, 'url': 'http://127.0.0.1:8000/'}), \
                        mock.patch.object(moe_ctrl.webbrowser, 'open') as m_open:
                    self.assertIn('Opened', moe_ctrl.open_launcher()['message'])
                    m_open.assert_called_once()
                with mock.patch.object(moe_ctrl, 'get_status', return_value={'ok': True, 'running': False}):
                    self.assertEqual(moe_ctrl.open_setup()['state'], 'error')

    def test_piano_player_control_status_launchers_and_start_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            pref = Path(tmp) / 'piano.json'
            with mock.patch.object(piano_ctrl, '_preference', return_value=pref):
                self.assertFalse(piano_ctrl._desired())
                piano_ctrl._write_desired(True)
                self.assertTrue(piano_ctrl._desired())

        c_ok = mock.Mock(getresponse=mock.Mock(return_value=mock.Mock(
            status=200, read=mock.Mock(return_value=b'{"ok":true,"service":"piano-auto-player","appVersion":"1.4"}'))))
        with mock.patch.object(piano_ctrl.http.client, 'HTTPConnection', return_value=c_ok):
            self.assertEqual(piano_ctrl._health()['appVersion'], '1.4')

        with mock.patch.object(piano_ctrl, '_status', return_value={'ok': True, 'running': True}):
            self.assertIn('already online', piano_ctrl.open_launcher()['message'])
        p_launcher, p_setup = piano_ctrl._launcher(), piano_ctrl._setup_entry()
        with mock.patch.object(piano_ctrl, '_status', return_value={'ok': True, 'running': False}), \
                mock.patch.object(piano_ctrl, '_launcher', return_value=p_launcher), \
                mock.patch.object(piano_ctrl, '_setup_entry', return_value=p_setup), \
                mock.patch.object(piano_ctrl.os, 'name', 'posix'):
            self.assertFalse(piano_ctrl.open_launcher()['ok'])
            self.assertFalse(piano_ctrl.open_setup()['ok'])
        with mock.patch.object(piano_ctrl, '_status', return_value={'ok': True, 'running': False}), \
                mock.patch.object(piano_ctrl.os, 'name', 'nt'), \
                mock.patch.object(piano_ctrl.subprocess, 'Popen'):
            self.assertEqual(piano_ctrl.open_launcher()['state'], 'selecting')
            self.assertTrue(piano_ctrl.open_setup()['ok'])

        exited = mock.Mock(pid=7100)
        exited.poll.return_value = 1
        with mock.patch.object(eveos_exposure, 'clear_state'), \
                mock.patch.object(piano_ctrl, '_write_desired'), \
                mock.patch.object(piano_ctrl, '_status', side_effect=[
                    {'ok': True, 'running': False, 'state': 'stopped'},
                    {'ok': True, 'running': False, 'state': 'stopped'},
                ]), \
                mock.patch.object(piano_ctrl, '_health', return_value=None), \
                mock.patch.object(eveos_console_prefs, 'headless_for', return_value=True), \
                mock.patch.object(piano_ctrl.subprocess, 'Popen', return_value=exited):
            self.assertEqual(piano_ctrl.start_server()['state'], 'error')

        live = mock.Mock(pid=7101)
        live.poll.return_value = None
        live.wait.side_effect = subprocess.TimeoutExpired(['py'], 2)
        with mock.patch.object(piano_ctrl, '_PROCESS', live), \
                mock.patch.object(piano_ctrl, '_write_desired'), \
                mock.patch.object(eveos_exposure, 'clear_state'), \
                mock.patch.object(piano_ctrl, '_health', side_effect=[{'ok': True}, None]), \
                mock.patch.object(piano_ctrl, '_pids', return_value=[7101]), \
                mock.patch.object(piano_ctrl, '_terminate', return_value=True), \
                mock.patch.object(piano_ctrl, '_status', return_value={'ok': True, 'running': False}):
            self.assertTrue(piano_ctrl.stop_server()['ok'])
            live.kill.assert_called_once()


if __name__ == '__main__':
    unittest.main()
