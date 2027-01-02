import codecs
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
QUAL_DIR = ROOT / 'tools' / 'qualification'
CAMOFOX_DIR = ROOT / 'tools' / 'camofox-runtime'
PIANO_DIR = ROOT / 'tools' / 'Piano-Auto-Player'


class TloAutorecoverAndInfraWave43Contracts(unittest.TestCase):
    def test_tlo_autorecover_policy_and_core_crlf_bom_regression(self):
        if str(QUAL_DIR) not in sys.path:
            sys.path.insert(0, str(QUAL_DIR))
        import tlo_autorecover_core as core
        import tlo_autorecover_policy as policy

        # Validation rejects bad classification, low confidence, rerun=False, bad count, unauthorized path, bad old/new, budget
        base = {'classification': 'SAFE_SMALL_RECOVERY', 'confidence': 'high', 'rerunSameCommand': True,
                'edits': [{'path': 'a.py', 'old': 'x', 'new': 'y'}]}
        with patch.object(policy, 'rel', side_effect=lambda p: p):
            for mut in (
                {'classification': 'OTHER'},
                {'confidence': 'low'},
                {'rerunSameCommand': False},
                {'edits': []},
                {'edits': ['not-a-dict']},
                {'edits': [{'path': 'evil.py', 'old': 'x', 'new': 'y'}]},
                {'edits': [{'path': 'a.py', 'old': '', 'new': 'y'}]},
                {'edits': [{'path': 'a.py', 'old': 'x', 'new': 123}]},
                {'edits': [{'path': 'a.py', 'old': 'x' * 15000, 'new': 'y' * 15000}]},
            ):
                bad = {**base, **mut}
                with self.assertRaises(core.RepairProposalRejected):
                    policy.validate_plan(bad, {'a.py'})

            # Regression: CRLF edits normalize cleanly to LF (never double-newline \r\n\n!)
            edits = policy.validate_plan({**base, 'edits': [{'path': 'a.py', 'old': 'line1\r\nline2', 'new': 'line1\r\nfixed'}]}, {'a.py'})
            self.assertEqual(edits[0]['old'], 'line1\nline2')
            self.assertEqual(edits[0]['new'], 'line1\nfixed')

        # Regression: decode -> apply_edits -> encode preserves CRLF and UTF-8 BOM without doubling newlines
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            target = troot / 'a.py'
            backup = troot / 'bak'
            original_bytes = codecs.BOM_UTF8 + b'line1\r\nline2\r\nline3\r\n'
            target.write_bytes(original_bytes)

            with patch.object(policy, 'ROOT', troot):
                changed = policy.apply_edits(edits, backup)
                self.assertEqual(changed, ['a.py'])
                self.assertEqual((backup / 'a.py').read_bytes(), original_bytes)
                self.assertEqual(target.read_bytes(), codecs.BOM_UTF8 + b'line1\r\nfixed\r\nline3\r\n')

                # Ambiguous anchor (0 matches) fails before modifying target
                with self.assertRaises(core.RepairProposalRejected):
                    policy.apply_edits([{'path': 'a.py', 'old': 'missing', 'new': 'z'}], backup)

            # write_json writes LF cleanly without \r\r\n
            jf = troot / 'out.json'
            core.write_json(jf, {'ok': True})
            self.assertNotIn(b'\r\r\n', jf.read_bytes())

    def test_audioflix_instagram_browser_extraction_cookies_and_fallbacks(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from server_modules import audioflix_instagram_browser as ig

        self.assertEqual(ig._clean_url('https:\\/\\/cdn.test\\/v.mp4?a=1\\u0026b=2'), 'https://cdn.test/v.mp4?a=1&b=2')
        self.assertEqual(ig._clean_url(''), '')
        self.assertTrue(ig._is_video_url('https://cdn.test/clip.mp4?x=1'))
        self.assertFalse(ig._is_video_url('blob:https://instagram.com/123'))

        # Cookie file parsing
        with tempfile.TemporaryDirectory() as tmp:
            cf = Path(tmp) / 'cookies.txt'
            cf.write_text(
                '# comment\n'
                'bad-line\n'
                '.instagram.com\tTRUE\t/\tTRUE\t1893456000\tsessionid\tabc123\n'
                'other.com\tFALSE\t/\tFALSE\t0\tskip\tx\n',
                encoding='utf-8',
            )
            with patch.object(os, "environ", os.environ | {'EVEOS_INSTAGRAM_COOKIES': str(cf)}):
                entries = ig._instagram_cookie_entries('https://www.instagram.com/reel/1/')
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]['name'], 'sessionid')
            self.assertTrue(entries[0]['secure'])

        # extract_camofox_video: unauthenticated path with cookies + cleanup
        req_log = []
        def fake_json_req(method, path, payload=None, timeout=20):
            req_log.append((method, path))
            if path == '/tabs': return {'tabId': 't1'}
            if path.endswith('/evaluate'):
                return {'result': {'title': 'Reel 1', 'thumbnail': 'https://cdn/t.jpg', 'videoUrls': ['https://cdn/reel.mp4']}}
            return {'ok': True}

        cleaned = []
        fake_camo_srv = SimpleNamespace(ensure_camofox_server=lambda: None, _json_request=fake_json_req, _cleanup_session=lambda u: cleaned.append(u))
        with patch.dict(sys.modules, {'server_modules.camofox_server': fake_camo_srv}), \
             patch.object(ig, '_browser_target', return_value=(9377, 'u1', False)), \
             patch.object(ig, '_browser_cookie_payload', return_value=([{'name': 'c', 'value': '1'}], True)):
            res = ig.extract_camofox_video('https://www.instagram.com/reel/1/')
        self.assertTrue(res['ok'])
        self.assertEqual(res['videoUrl'], 'https://cdn/reel.mp4')
        self.assertEqual(cleaned, ['u1'])

        # Authenticated browser path reusing existing tab & handling no-video result
        def fake_auth_req(method, _port, path, payload=None, timeout=20):
            if path.startswith('/tabs?'): return {'tabs': [{'tabId': 'auth-t1'}]}
            if path.endswith('/evaluate'): return {'result': {'videoUrls': []}}
            return {'ok': True}
        with patch.dict(sys.modules, {'server_modules.camofox_server': fake_camo_srv}), \
             patch.object(ig, '_browser_target', return_value=(9378, 'auth-u', True)), \
             patch.object(ig, '_request_json', side_effect=fake_auth_req):
            res2 = ig.extract_camofox_video('https://www.instagram.com/reel/2/')
        self.assertFalse(res2['ok'])
        self.assertTrue(res2['usedCookies'])

        # extract_lightpanda_video & render_instagram_html
        lp_html = (
            '<html><head><meta property="og:title" content="LP Reel">'
            '<meta property="og:image" content="https://cdn/img.jpg">'
            '<meta property="og:video" content="https://cdn/lp.mp4"></head><body>' + 'x' * 220 + '</body></html>'
        )
        fake_lp = SimpleNamespace(is_lightpanda_available=lambda: True, fetch_lightpanda_html=lambda *_a, **_kw: SimpleNamespace(stdout=lp_html))
        with patch.dict(sys.modules, {'server_modules.lightpanda_runtime': fake_lp}):
            lp_res = ig.extract_lightpanda_video('https://www.instagram.com/reel/3/')
            self.assertTrue(lp_res['ok'])
            self.assertEqual(lp_res['title'], 'LP Reel')
            self.assertIn('LP Reel', ig.render_instagram_html('https://www.instagram.com/reel/3/'))

        # render_instagram_html falls back to Camofox when Lightpanda unavailable
        fake_lp_off = SimpleNamespace(is_lightpanda_available=lambda: False, fetch_lightpanda_html=lambda *_a, **_kw: None)
        def fake_camo_html(_m, path, payload=None, timeout=20):
            if path == '/tabs': return {'tabId': 't2'}
            if path.endswith('/evaluate'): return {'result': '<html>camofox</html>'}
            return {}
        fake_camo_srv2 = SimpleNamespace(ensure_camofox_server=lambda: None, _json_request=fake_camo_html, _cleanup_session=lambda _u: None)
        with patch.dict(sys.modules, {'server_modules.lightpanda_runtime': fake_lp_off, 'server_modules.camofox_server': fake_camo_srv2}), \
             patch.object(ig, '_browser_target', return_value=(9377, 'u2', False)):
            self.assertEqual(ig.render_instagram_html('https://www.instagram.com/reel/4/'), '<html>camofox</html>')

    def test_camofox_fetch_browser_install_validation_and_rollback(self):
        if str(CAMOFOX_DIR) not in sys.path:
            sys.path.insert(0, str(CAMOFOX_DIR))
        import fetch_browser as fb

        fb.self_test()
        sys_name, arch, exe = fb.platform_target()
        self.assertIn(sys_name, ('win', 'lin', 'mac'))

        # Reject unexpected host/prefix
        with self.assertRaisesRegex(RuntimeError, 'unexpected asset URL'):
            fb.select_asset([{'draft': False, 'prerelease': False, 'assets': [{
                'name': f'camoufox-1.0-beta.1-{sys_name}.{arch}.zip',
                'browser_download_url': 'https://evil.example/camoufox.zip',
            }]}], sys_name, arch)

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            broot = troot / 'browser'
            self.assertFalse(fb.browser_ready(broot, exe))

            # Build valid archive > 1 MiB
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_STORED) as zf:
                zf.writestr(exe, b'E' * (1024 * 1024 + 64))
            archive_bytes = buf.getvalue()
            digest = 'sha256:' + hashlib.sha256(archive_bytes).hexdigest()
            rel_meta = [{'draft': False, 'prerelease': False, 'assets': [{
                'name': f'camoufox-135.0-beta.9-{sys_name}.{arch}.zip',
                'browser_download_url': f'https://github.com{fb.OFFICIAL_ASSET_PREFIX}v1/camoufox-135.0-beta.9-{sys_name}.{arch}.zip',
                'size': len(archive_bytes), 'digest': digest,
            }]}]

            with patch.object(fb, 'ROOT', troot), patch.object(fb, 'BROWSER_ROOT', broot), \
                 patch.object(fb, 'fetch_release_metadata', return_value=rel_meta), \
                 patch.object(fb.urllib.request, 'urlopen', side_effect=lambda *_a, **_kw: io.BytesIO(archive_bytes)):
                fb.install()
                self.assertTrue(fb.browser_ready(broot, exe))
                # Already ready short-circuit + --check mode
                fb.install()
                with patch.object(sys, 'argv', ['fetch_browser.py', '--check']):
                    self.assertEqual(fb.main(), 0)

            # Empty archive & too-small download rejected
            empty_zip = troot / 'empty.zip'
            with zipfile.ZipFile(empty_zip, 'w'):
                pass
            with self.assertRaisesRegex(RuntimeError, 'empty'):
                fb.extract_verified(empty_zip, troot / 'out')
            with patch.object(fb.urllib.request, 'urlopen', side_effect=lambda *_a, **_kw: io.BytesIO(b'tiny')):
                with self.assertRaisesRegex(RuntimeError, 'unexpectedly small'):
                    fb.download_archive('https://github.com/x', troot / 'small.zip', expected_size=4, expected_digest=None)

    def test_piano_window_focus_mocked_win32_contracts(self):
        if str(PIANO_DIR) not in sys.path:
            sys.path.insert(0, str(PIANO_DIR))
        from app import window_focus as wf

        wf.ensure_interactive_desktop()
        with patch.object(wf, 'IS_WINDOWS', False):
            self.assertEqual(wf.foreground_window(), 0)
            self.assertEqual(wf.list_windows(), [])
            self.assertEqual(wf.window_title(1), '')
            self.assertEqual(wf.window_class(1), '')
            self.assertEqual(wf.window_thread(1), (0, 0))
            self.assertEqual(wf._root(1), 0)
            self.assertEqual(wf.background_target_info(1)['source'], 'none')
            self.assertEqual(wf.resolve_window('x')[0], 0)
            self.assertFalse(wf.focus_window('x')[0])

        if wf.IS_WINDOWS:
            fake_u32 = MagicMock()
            fake_u32.GetForegroundWindow.side_effect = [100, 200, 200]
            fake_u32.IsWindow.return_value = 1
            fake_u32.GetWindowTextLengthW.return_value = 5
            def fill_text(_h, buf, _n): buf.value = 'Piano'; return 5
            def fill_cls(_h, buf, _n): buf.value = 'Edit'; return 4
            def fill_gui(_tid, ptr):
                ptr._obj.hwndFocus = 201
                return 1
            fake_u32.GetWindowTextW.side_effect = fill_text
            fake_u32.GetClassNameW.side_effect = fill_cls
            fake_u32.GetWindowThreadProcessId.return_value = 42
            fake_u32.GetGUIThreadInfo.side_effect = fill_gui
            fake_u32.GetAncestor.return_value = 200
            fake_u32.AttachThreadInput.return_value = 1
            fake_k32 = MagicMock()
            fake_k32.GetCurrentThreadId.return_value = 99

            with patch.object(wf, 'user32', fake_u32), patch.object(wf, 'kernel32', fake_k32):
                info = wf.background_target_info(200)
                self.assertEqual(info['recipient_hwnd'], 201)
                self.assertEqual(info['source'], 'thread-focus')
                self.assertEqual(info['class_name'], 'Edit')
                ok, title = wf.focus_window('', hwnd=200)
                self.assertTrue(ok)
                self.assertEqual(title, 'Piano')
                fake_u32.AttachThreadInput.assert_called()


if __name__ == '__main__':
    unittest.main()
