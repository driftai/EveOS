"""Wave 49B HIGH behavioral contracts for require-eveos-control-plane, Instagram import/public, and Audioflix bridge."""
from __future__ import annotations

from contextlib import ExitStack, redirect_stdout
from http import HTTPStatus
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server_modules import (  # noqa: E402
    audioflix_bridge as bridge,
    audioflix_bridge_ports,
    audioflix_hotkeys,
    audioflix_instagram_import as ig_import,
    audioflix_instagram_playback as ig_playback,
    audioflix_instagram_public as ig_public,
    audioflix_instagram_public_proxy as ig_proxy,
    audioflix_instagram_session as ig_session,
    audioflix_localize,
    audioflix_piano_native,
    audioflix_piano_queue,
    audioflix_playlist,
    audioflix_provider_capture,
    audioflix_soundlab_recording,
    audioflix_spotify,
    audioflix_spotify_browser,
    audioflix_spotify_edge_http,
    audioflix_spotify_fallback,
    audioflix_spotify_http,
    audioflix_spotify_presentation,
    audioflix_ytdl,
)


def _load_control_plane_audit():
    path = ROOT / 'tools' / 'audit' / 'require-eveos-control-plane.py'
    spec = importlib.util.spec_from_file_location('wave49_req_cp', path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class _FakeHandler:
    def __init__(self, *, client_host='127.0.0.1', headers=None, body=b'', server_port=8765):
        self.client_address = (client_host, 51234)
        self.headers = dict(headers or {})
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.server = mock.Mock(server_address=('127.0.0.1', server_port))
        self.status = None
        self.resp_headers = {}

    def send_response(self, code):
        self.status = int(code)

    def send_header(self, k, v):
        self.resp_headers[k] = v

    def end_headers(self):
        pass

    def json_body(self):
        return json.loads(self.wfile.getvalue().decode('utf-8'))


class ControlPlaneAndInstagramImportTests(unittest.TestCase):
    def test_require_eveos_control_plane_port_and_health_checks(self):
        mod = _load_control_plane_audit()
        with mock.patch.object(os, "environ", os.environ | {'GEMINI_CONTROL_PORT': '9123'}):
            self.assertEqual(mod.resolve_port(), 9123)
        with mock.patch.object(os, "environ", os.environ | {'GEMINI_CONTROL_PORT': ''}):
            self.assertIsInstance(mod.resolve_port(), int)

        class _Resp:
            def __init__(self, data):
                self._raw = json.dumps(data).encode('utf-8')
            def read(self, n=-1):
                return self._raw
            def __enter__(self): return self
            def __exit__(self, *a): return False

        buf = io.StringIO()
        with mock.patch.object(mod, 'resolve_port', return_value=8790), \
                mock.patch.object(mod, 'urlopen', return_value=_Resp({'service': 'eveos-control-plane', 'running': True})), \
                redirect_stdout(buf):
            mod.main()
        self.assertIn('EVEOS_CONTROL_PLANE_READY port=8790', buf.getvalue())

        with mock.patch.object(mod, 'resolve_port', return_value=8790), \
                mock.patch.object(mod, 'urlopen', side_effect=OSError('refused')):
            with self.assertRaises(SystemExit) as ctx:
                mod.main()
            self.assertIn('EVEOS_CONTROL_PLANE_REQUIRED', str(ctx.exception))

        with mock.patch.object(mod, 'resolve_port', return_value=8790), \
                mock.patch.object(mod, 'urlopen', return_value=_Resp({'service': 'other', 'running': False})):
            with self.assertRaises(SystemExit) as ctx:
                mod.main()
            self.assertIn('EVEOS_CONTROL_PLANE_REQUIRED', str(ctx.exception))

    def test_instagram_import_list_collection_resolves_and_records_warnings(self):
        self.assertEqual(ig_import.list_collection({'source': ''})['ok'], False)
        u1 = 'https://www.instagram.com/reel/ABC123xyz/'
        u2 = 'https://www.instagram.com/p/DEF456uvw/'

        def _fake_resolve(req):
            if req['url'] == u1:
                return {'ok': True, 'title': 'Clip One', 'artist': 'Creator', 'thumbnail': 'https://img/1.jpg',
                        'duration': 14.5, 'videoUrl': 'https://cdn/1.mp4', 'width': 720, 'height': 1280, 'source': 'polaris'}
            return {'ok': False, 'reason': 'private post'}

        with mock.patch.object(ig_playback, 'resolve_video', side_effect=_fake_resolve):
            res = ig_import.list_collection({'source': f'{u1}\n{u2}', 'title': '  My Reels  '})
        self.assertTrue(res['ok'])
        self.assertEqual(res['title'], 'My Reels')
        self.assertEqual((res['resolvedCount'], res['totalCount']), (1, 2))
        self.assertEqual(res['entries'][0]['resolvedVideoUrl'], 'https://cdn/1.mp4')
        self.assertEqual(res['entries'][1]['metadataWarning'], 'private post')
        self.assertIn('ABC123xyz', res['playlistId'])


class InstagramPublicResolverTests(unittest.TestCase):
    def test_public_resolver_helpers_polaris_graphql_embed_and_proxy_fallbacks(self):
        with mock.patch.object(os, "environ", os.environ | {'EVEOS_INSTAGRAM_GRAPHQL_DOC_ID': '99999'}):
            self.assertEqual(ig_public._doc_ids(), ['99999'])
        with mock.patch.object(os, "environ", os.environ | {'EVEOS_INSTAGRAM_GRAPHQL_DOC_ID': ''}):
            self.assertEqual(len(ig_public._doc_ids()), 2)

        self.assertGreater(ig_public.shortcode_to_pk('ABC'), 0)
        self.assertIn('X-CSRFToken', ig_public._headers('tok', lsd='lsd1'))
        self.assertEqual(ig_public._extract_lsd('["LSD",[],{"token":"t1"}'), 't1')
        self.assertEqual(ig_public._extract_lsd('"LSD",[],{"token":"t2"}'), 't2')
        self.assertEqual(ig_public._extract_lsd('<script id="__eqmc">{"l":"t3"}</script>'), 't3')
        self.assertEqual(ig_public._extract_lsd('<script id="__eqmc">{bad</script>'), '')
        self.assertEqual(ig_public._extract_lsd('no token'), '')

        # _bootstrap_logged_out_session: ok vs non-ok ruling.
        with mock.patch.object(ig_public, '_request', side_effect=[
            b'["LSD",[],{"token":"lsd_ok"}]',
            b'{"status":"ok"}',
        ]):
            lsd, mid = ig_public._bootstrap_logged_out_session(object(), 'ABC')
            self.assertEqual(lsd, 'lsd_ok')
            self.assertTrue(mid.isdigit())
        with mock.patch.object(ig_public, '_request', side_effect=[
            b'["LSD",[],{"token":"lsd_no"}]',
            b'{"status":"fail"}',
        ]):
            self.assertEqual(ig_public._bootstrap_logged_out_session(object(), 'ABC'), ('lsd_no', ''))

        # _logged_out_polaris: direct, carousel_media, edge_sidecar_to_children, gated.
        cookie = mock.Mock(name='c', value='csrf123')
        cookie.name = 'csrftoken'
        for product, want_src in (
            ({'video_url': 'https://cdn.example/v1.mp4', 'image_versions2': {'candidates': [{'url': 'https://t.jpg', 'width': 400, 'height': 600}]}},
             'instagram-polaris-logged-out'),
            ({'carousel_media': [{'video_versions': [{'url': 'https://cdn.example/media/v2'}]}]},
             'instagram-polaris-logged-out-carousel'),
            ({'edge_sidecar_to_children': {'edges': [{'node': {'video_versions': [{'url': 'https://cdn.example/media/v3'}]}}]}},
             'instagram-polaris-logged-out-carousel'),
        ):
            payload = json.dumps({'data': {'xig_polaris_media': {'if_not_gated_logged_out': product}}}).encode('utf-8')
            with mock.patch.object(ig_public, '_new_session', return_value=(object(), [cookie])), \
                    mock.patch.object(ig_public, '_bootstrap_logged_out_session', return_value=('lsd1', '12345')), \
                    mock.patch.object(ig_public, '_request', return_value=payload):
                res = ig_public._logged_out_polaris('ABC')
                self.assertEqual(res['source'], want_src)

        with mock.patch.object(ig_public, '_new_session', return_value=(object(), [])), \
                mock.patch.object(ig_public, '_bootstrap_logged_out_session', return_value=('', '')):
            self.assertIsNone(ig_public._logged_out_polaris('ABC'))

        # _parse_graphql_payload & _graphql fallback across doc_ids.
        self.assertEqual(ig_public._parse_graphql_payload({'data': {'xdt_shortcode_media': {'id': 1}}}), {'id': 1})
        self.assertEqual(ig_public._parse_graphql_payload({'data': {'xdt_api__v1__media__shortcode__web_info': {'items': [{'id': 2}]}}}), {'id': 2})
        self.assertIsNone(ig_public._parse_graphql_payload({}))
        with mock.patch.object(ig_public, '_request', side_effect=[
            OSError('first fails'),
            json.dumps({'data': {'shortcode_media': {'video_url': 'https://cdn/g.mp4'}}}).encode('utf-8'),
        ]):
            self.assertEqual(ig_public._graphql('ABC', 'c')['video_url'], 'https://cdn/g.mp4')

        # _embed: /p/ fails -> /reel/ succeeds.
        embed_html = '<meta property="og:video:secure_url" content="https://cdn.example/embed.mp4"><title>EmbedClip</title>'
        with mock.patch.object(ig_public, '_request', side_effect=[OSError('p fail'), embed_html.encode('utf-8')]):
            emb = ig_public._embed('ABC')
            self.assertEqual(emb['source'], 'instagram-embed')
            self.assertEqual(emb['videoUrl'], 'https://cdn.example/embed.mp4')

        # resolve_public cascade: empty -> polaris -> graphql carousel -> embed -> proxy -> failure.
        self.assertFalse(ig_public.resolve_public('')['ok'])
        with mock.patch.object(ig_public, '_logged_out_polaris', return_value=None), \
                mock.patch.object(ig_public, '_graphql', return_value={'edge_sidecar_to_children': {'edges': [{'node': {'video_versions': [{'url': 'https://cdn/media/s'}]}}]} }):
            self.assertEqual(ig_public.resolve_public('ABC')['source'], 'instagram-graphql-carousel')
        with mock.patch.object(ig_public, '_logged_out_polaris', return_value=None), \
                mock.patch.object(ig_public, '_graphql', return_value=None), \
                mock.patch.object(ig_public, '_embed', return_value=None), \
                mock.patch.object(ig_proxy, 'resolve_public', return_value={'ok': True, 'videoUrl': 'https://cdn/p.mp4', 'source': 'proxy'}):
            self.assertEqual(ig_public.resolve_public('ABC')['source'], 'proxy')
        with mock.patch.object(ig_public, '_logged_out_polaris', return_value=None), \
                mock.patch.object(ig_public, '_graphql', return_value=None), \
                mock.patch.object(ig_public, '_embed', return_value=None), \
                mock.patch.object(ig_proxy, 'resolve_public', return_value={'ok': False}):
            self.assertFalse(ig_public.resolve_public('ABC')['ok'])


class AudioflixBridgeHttpAndFacadeTests(unittest.TestCase):
    def test_security_gates_get_post_and_route_helpers(self):
        # _send_json CORS for chrome-extension, _read_json valid/invalid.
        h_ext = _FakeHandler(headers={'Origin': 'chrome-extension://abc123'})
        bridge._send_json(h_ext, {'ok': True})
        self.assertEqual(h_ext.resp_headers.get('Access-Control-Allow-Origin'), 'chrome-extension://abc123')
        self.assertEqual(bridge._read_json(_FakeHandler(headers={'Content-Length': '9'}, body=b'{"a":123}')), {'a': 123})
        self.assertEqual(bridge._read_json(_FakeHandler(headers={'Content-Length': '5'}, body=b'[1,2]')), {})
        self.assertEqual(bridge._read_json(_FakeHandler(headers={'Content-Length': 'bad'}, body=b'{')), {})

        # _can_control & _can_cli_control.
        self.assertTrue(bridge._can_control(_FakeHandler(client_host='::ffff:127.0.0.1', headers={'Origin': 'chrome-extension://id'})))
        self.assertFalse(bridge._can_control(_FakeHandler(client_host='10.0.0.5')))
        self.assertTrue(bridge._can_cli_control(_FakeHandler(headers={})))
        self.assertFalse(bridge._can_cli_control(_FakeHandler(headers={'Origin': 'http://127.0.0.1:8765'})))

        # _can_start_provider_capture: bad content-type, missing header, file:// with/without key, localhost origin/host/fetch-site checks.
        self.assertFalse(bridge._can_start_provider_capture(_FakeHandler(headers={'Content-Type': 'text/plain'})))
        self.assertFalse(bridge._can_start_provider_capture(_FakeHandler(headers={'Content-Type': 'application/json'})))
        file_hdr = {'Content-Type': 'application/json', 'X-EveOS-Provider-Capture': 'v1', 'Origin': 'null',
                    'Sec-Fetch-Site': 'none', 'X-EveOS-Provider-File-Auth': 'secret'}
        with mock.patch.object(bridge._file_auth, 'verify', return_value=True):
            self.assertTrue(bridge._can_start_provider_capture(_FakeHandler(headers=file_hdr)))
        loc_hdr = {'Content-Type': 'application/json', 'X-EveOS-Provider-Capture': 'v1',
                   'Origin': 'http://127.0.0.1:8765', 'Host': '127.0.0.1:8765', 'Sec-Fetch-Site': 'same-origin'}
        self.assertTrue(bridge._can_start_provider_capture(_FakeHandler(headers=loc_hdr, server_port=8765)))
        self.assertFalse(bridge._can_start_provider_capture(_FakeHandler(headers={**loc_hdr, 'Host': '127.0.0.1:9999'}, server_port=8765)))
        self.assertFalse(bridge._can_start_provider_capture(_FakeHandler(headers={**loc_hdr, 'Origin': 'http://u:p@127.0.0.1:8765'}, server_port=8765)))
        self.assertFalse(bridge._can_start_provider_capture(_FakeHandler(headers={**loc_hdr, 'Sec-Fetch-Site': 'cross-site'}, server_port=8765)))

        # GET dispatch across status, devices, voice-debug, hotkeys, spotify-browser, resolve-url, playlist, spotify-playlist, port, unknown.
        with mock.patch.object(audioflix_spotify_http, 'handle_get_request', return_value=False), \
                mock.patch.object(audioflix_spotify_edge_http, 'handle_get_request', return_value=False), \
                mock.patch.object(bridge, 'list_devices', return_value={'ok': True, 'devices': ['d1']}), \
                mock.patch.object(bridge, 'get_voice_debug', return_value=[{'id': 1}]), \
                mock.patch.object(audioflix_hotkeys, 'status', return_value={'ok': True, 'bindings': {}}), \
                mock.patch.object(audioflix_spotify_presentation, 'status', return_value={'ok': True, 'mode': 'hidden'}), \
                mock.patch.object(audioflix_ytdl, 'handle_resolve_request') as m_ytdl, \
                mock.patch.object(audioflix_playlist, 'handle_playlist_request') as m_pl, \
                mock.patch.object(audioflix_bridge_ports, 'handle_port_get_request', return_value=True):
            for p, q in (
                ('/api/audioflix/status', {}), ('/api/audioflix/devices', {'refresh': ['1']}),
                ('/api/audioflix/voice-debug', {}), ('/api/audioflix/hotkeys/status', {}),
                ('/api/audioflix/spotify-browser/status', {}), ('/api/audioflix/resolve-url', {'url': ['x']}),
                ('/api/audioflix/playlist', {'url': ['x']}), ('/api/audioflix/port/test', {}),
            ):
                h = _FakeHandler()
                self.assertTrue(bridge.handle_get_request(h, p, q))
            self.assertEqual(m_ytdl.call_count, 1)
            self.assertEqual(m_pl.call_count, 1)
            # Remote caller denied on protected GET route.
            h_rem = _FakeHandler(client_host='192.168.1.9')
            self.assertTrue(bridge.handle_get_request(h_rem, '/api/audioflix/voice-debug', {}))
            self.assertEqual(h_rem.status, HTTPStatus.FORBIDDEN)
            self.assertFalse(bridge.handle_get_request(_FakeHandler(), '/api/audioflix/unknown', {}))

            # spotify-playlist: invalid input, managed browser import, fallback unmanaged.
            with mock.patch.object(audioflix_spotify, 'normalize_playlist_input', return_value={'ok': False}):
                h = _FakeHandler()
                bridge.handle_get_request(h, '/api/audioflix/spotify-playlist', {'url': ['bad']})
                self.assertEqual(h.status, HTTPStatus.BAD_REQUEST)
            with mock.patch.object(audioflix_spotify, 'normalize_playlist_input', return_value={'ok': True, 'url': 'https://open.spotify.com/playlist/1', 'embedUrl': 'e'}), \
                    mock.patch.object(audioflix_spotify_browser, 'status', return_value={'helperReachable': True}), \
                    mock.patch.object(audioflix_spotify_browser, 'list_playlist', return_value={'ok': True, 'tracks': []}):
                h = _FakeHandler()
                bridge.handle_get_request(h, '/api/audioflix/spotify-playlist', {'url': ['p1']})
                self.assertTrue(h.json_body()['managedBrowserImport'])
            with mock.patch.object(audioflix_spotify, 'normalize_playlist_input', return_value={'ok': True, 'url': 'u'}), \
                    mock.patch.object(audioflix_spotify_browser, 'status', return_value={'helperReachable': False}), \
                    mock.patch.object(audioflix_spotify, 'list_playlist', return_value={'ok': True, 'tracks': []}):
                h = _FakeHandler()
                bridge.handle_get_request(h, '/api/audioflix/spotify-playlist', {'url': ['p1']})
                self.assertTrue(h.json_body()['ok'])

        # POST dispatch: provider-capture/piano-native auth, size guard, queue/native/capture, qualify-volume CLI gate, action table + 400 error.
        with mock.patch.object(audioflix_spotify_http, 'handle_post_request', return_value=False), \
                mock.patch.object(audioflix_spotify_edge_http, 'handle_post_request', return_value=False):
            h_forb = _FakeHandler(headers={'Content-Length': '2'}, body=b'{}')
            bridge.handle_post_request(h_forb, '/api/audioflix/provider-capture/start')
            self.assertEqual(h_forb.status, HTTPStatus.FORBIDDEN)

            h_big = _FakeHandler(headers={**loc_hdr, 'Content-Length': str(200 * 1024)}, body=b'{}')
            bridge.handle_post_request(h_big, '/api/audioflix/provider-capture/start')
            self.assertEqual(h_big.status, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)

            with mock.patch.object(audioflix_piano_queue, 'handle', return_value={'ok': True, 'q': 1}), \
                    mock.patch.object(audioflix_piano_native, 'handle', return_value={'ok': True, 'n': 1}), \
                    mock.patch.object(audioflix_provider_capture, 'handle', return_value={'ok': True, 'c': 1}):
                for route, key in (
                    ('/api/audioflix/piano-native/queue-status', 'q'),
                    ('/api/audioflix/piano-native/status', 'n'),
                    ('/api/audioflix/provider-capture/status', 'c'),
                ):
                    h = _FakeHandler(headers={'Content-Length': '2'}, body=b'{}')
                    bridge.handle_post_request(h, route)
                    self.assertEqual(h.json_body()[key], 1)

            # qualify-volume denies browser Origin, allows CLI localhost.
            h_tab = _FakeHandler(headers={'Origin': 'http://127.0.0.1:8765', 'Content-Length': '2'}, body=b'{}')
            bridge.handle_post_request(h_tab, '/api/audioflix/spotify-browser/qualify-volume')
            self.assertEqual(h_tab.status, HTTPStatus.FORBIDDEN)
            with mock.patch.object(audioflix_spotify_browser, 'qualify_volume', return_value={'ok': True}):
                h_cli = _FakeHandler(headers={'Content-Length': '2'}, body=b'{}')
                bridge.handle_post_request(h_cli, '/api/audioflix/spotify-browser/qualify-volume')
                self.assertEqual(h_cli.status, HTTPStatus.OK)

            # Facade wrapper helpers + action dispatch + exception -> 400.
            patches = [
                (audioflix_hotkeys, 'set_bindings', {'ok': 1}),
                (audioflix_hotkeys, 'clear_all', {'ok': 2}),
                (audioflix_hotkeys, 'set_bypassed', {'ok': 3}),
                (audioflix_localize, 'localize_one', {'ok': 4}),
                (audioflix_spotify_fallback, 'localize_one', {'ok': 5}),
                (audioflix_localize, 'scan_dir', {'ok': 6}),
                (audioflix_localize, 'link_into', {'ok': 7}),
                (audioflix_localize, 'read_wpl', {'ok': 8}),
                (audioflix_spotify, 'session_action', {'ok': 9}),
                (audioflix_spotify_browser, 'status', {'helperReachable': True}),
                (audioflix_spotify_browser, 'auth', {'ok': 10}),
                (audioflix_spotify_browser, 'session_status', {'ok': 11}),
                (audioflix_spotify_browser, 'set_volume', {'ok': 12}),
                (audioflix_spotify_presentation, 'ensure_engine', {'ok': 13}),
                (audioflix_spotify_presentation, 'set_presentation', {'ok': 14}),
                (audioflix_spotify_presentation, 'stop_engine', {'ok': 15}),
                (audioflix_spotify_presentation, 'restore_for_auth', None),
                (ig_session, 'import_cookies', {'ok': 16}),
                (ig_session, 'connect_browser', {'ok': 17}),
                (ig_session, 'status', {'ok': 18}),
                (ig_session, 'clear', {'ok': 19}),
                (ig_import, 'list_collection', {'ok': 20}),
                (ig_playback, 'resolve_video', {'ok': 21}),
                (audioflix_soundlab_recording, 'save_recording', {'ok': 22}),
            ]
            with ExitStack() as stack:
                for mod_obj, attr_name, ret_val in patches:
                    stack.enter_context(mock.patch.object(mod_obj, attr_name, return_value=ret_val))
                for route in (
                    '/api/audioflix/hotkeys/set', '/api/audioflix/hotkeys/clear', '/api/audioflix/hotkeys/bypass',
                    '/api/audioflix/localize', '/api/audioflix/localize-spotify-fallback', '/api/audioflix/localize-scan',
                    '/api/audioflix/localize-link', '/api/audioflix/wpl-read', '/api/audioflix/spotify-session',
                    '/api/audioflix/spotify-browser/start', '/api/audioflix/spotify-browser/presentation',
                    '/api/audioflix/spotify-browser/stop', '/api/audioflix/spotify-browser/session-status',
                    '/api/audioflix/spotify-browser/volume', '/api/audioflix/spotify-browser/auth',
                    '/api/audioflix/instagram-session', '/api/audioflix/instagram-session/connect-browser',
                    '/api/audioflix/instagram-session/status', '/api/audioflix/instagram-session/clear',
                    '/api/audioflix/instagram-collection', '/api/audioflix/instagram-video',
                    '/api/audioflix/save-soundlab-recording',
                ):
                    h = _FakeHandler(headers={'Content-Length': '2'}, body=b'{}')
                    self.assertTrue(bridge.handle_post_request(h, route))
                    self.assertEqual(h.status, HTTPStatus.OK)
                # resolve-playback-source bypasses managed browser auth.
                self.assertEqual(bridge.spotify_session({'action': 'resolve-playback-source'})['ok'], 9)

            with mock.patch.object(bridge, 'warm', side_effect=RuntimeError('warm-err')):
                h_err = _FakeHandler(headers={'Content-Length': '2'}, body=b'{}')
                bridge.handle_post_request(h_err, '/api/audioflix/warm')
                self.assertEqual(h_err.status, HTTPStatus.BAD_REQUEST)
            self.assertFalse(bridge.handle_post_request(_FakeHandler(), '/api/audioflix/nope'))


if __name__ == '__main__':
    unittest.main()
