"""Wave 36 behavioral contracts for Spotify reload, Piano native synth, Gemini transcription, and AudioFlix bridge."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import struct
import sys
import threading
import types
import unittest
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server_modules import audioflix_bridge, audioflix_piano_native_synth as synth, eveos_spotify_reload as sp_reload


class _FakeHandler:
    def __init__(self, headers=None, body=b"", client_ip="127.0.0.1", bound_port=8765):
        self.headers = dict(headers or {})
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.client_address = (client_ip, 54321)
        self.server = types.SimpleNamespace(server_address=("127.0.0.1", bound_port))
        self.status = None
        self.response_headers = {}

    def send_response(self, code):
        self.status = int(code)

    def send_header(self, k, v):
        self.response_headers[k] = v

    def end_headers(self):
        pass

    def payload(self):
        return json.loads(self.wfile.getvalue().decode("utf-8"))


class SpotifyReloadContractsTest(unittest.TestCase):
    def _serve(self, routes):
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def _reply(self, method):
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw.decode("utf-8")) if raw else None
                calls.append((method, self.path, body))
                spec = routes.get((method, self.path))
                if callable(spec):
                    status, data = spec(body)
                elif spec is not None:
                    status, data = spec
                else:
                    status, data = 404, {"ok": False, "reason": "missing"}
                encoded = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def do_GET(self):
                self._reply("GET")

            def do_POST(self):
                self._reply("POST")

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(timeout=2)))
        return port, calls

    def test_canonical_page_and_request_error_paths(self):
        self.assertEqual(sp_reload._canonical_page(9000, "http://localhost:8765/old"), "http://127.0.0.1:9000/tools/audioflix/spotify-engine.html")
        self.assertEqual(sp_reload._canonical_page(9000, "https://evil.example/x"), "http://127.0.0.1:9000/tools/audioflix/spotify-engine.html")
        port, _ = self._serve({
            ("GET", "/bad-json"): (200, b"{not-json"),
            ("GET", "/err"): (500, {"message": "boom"}),
            ("GET", "/list"): (200, [1, 2]),
        })
        self.assertEqual(sp_reload._request(port, "/bad-json"), {})
        err = sp_reload._request(port, "/err")
        self.assertEqual((err["ok"], err["httpStatus"], err["reason"]), (False, 500, "boom"))
        self.assertFalse(sp_reload._request(port, "/list")["ok"])

    def test_restore_and_restart_helper_lifecycles(self):
        noop = sp_reload.restore_helper(8765, {"helperWasRunning": False})
        self.assertEqual((noop["ok"], noop["helperRestored"]), (True, False))

        status_seq = iter([
            {"ok": True, "helperReachable": True, "browserRunning": True, "pageUrl": "http://127.0.0.1:9/tools/audioflix/spotify-engine.html", "authState": "signed-in", "desiredVolume": 0.6, "playingCount": 0},
            {"ok": True, "helperReachable": True, "pageUrl": "http://127.0.0.1:9/tools/audioflix/spotify-engine.html?v=1", "authState": "signed-in", "desiredVolume": 0.6, "playingCount": 0, "trackIds": []},
        ])
        port, calls = self._serve({
            ("GET", "/api/audioflix/spotify-browser/status"): lambda _: (200, next(status_seq)),
            ("POST", "/api/audioflix/spotify-browser/prepare-restart"): (200, {
                "ok": True, "helperWasRunning": True, "pageUrl": "http://localhost:8765/x",
                "presentation": "hidden", "desiredVolume": 0.6, "authState": "signed-in",
            }),
            ("POST", "/api/audioflix/spotify-browser/start"): (200, {"ok": True}),
            ("POST", "/api/audioflix/spotify-browser/presentation"): (200, {"ok": True}),
            ("POST", "/api/audioflix/spotify-browser/qualify-volume"): (200, {"ok": True}),
        })
        restarted = sp_reload.restart_helper(port)
        self.assertTrue(restarted["ok"])
        self.assertTrue(restarted["serviceRestarted"])
        self.assertEqual(restarted["autoplay"], False)
        self.assertTrue(any(p == "/api/audioflix/spotify-browser/qualify-volume" for _, p, _ in calls))

        # Stopped helper refuses restart; failure stages report cleanly.
        port2, _ = self._serve({
            ("GET", "/api/audioflix/spotify-browser/status"): (200, {"ok": True, "helperReachable": False, "browserRunning": False}),
            ("POST", "/api/audioflix/spotify-browser/start"): (500, {"ok": False, "reason": "no-browser"}),
        })
        stopped = sp_reload.restart_helper(port2)
        self.assertFalse(stopped["ok"])
        self.assertFalse(stopped["serviceRestarted"])
        failed_start = sp_reload.restore_helper(port2, {"helperWasRunning": True})
        self.assertEqual((failed_start["ok"], failed_start["stage"]), (False, "helper-start"))

        # Presentation and volume failure branches.
        port3, _ = self._serve({
            ("POST", "/api/audioflix/spotify-browser/start"): (200, {"ok": True}),
            ("POST", "/api/audioflix/spotify-browser/presentation"): (500, {"ok": False, "reason": "pres-err"}),
        })
        self.assertEqual(sp_reload.restore_helper(port3, {"helperWasRunning": True, "presentation": "window"})["stage"], "presentation")

        port4, _ = self._serve({
            ("POST", "/api/audioflix/spotify-browser/start"): (200, {"ok": True}),
            ("POST", "/api/audioflix/spotify-browser/presentation"): (200, {"ok": True}),
            ("POST", "/api/audioflix/spotify-browser/qualify-volume"): (500, {"ok": False, "reason": "vol-err"}),
        })
        self.assertEqual(sp_reload.restore_helper(port4, {"helperWasRunning": True, "presentation": "hidden", "desiredVolume": 0.5})["stage"], "volume")


class PianoNativeSynthContractsTest(unittest.TestCase):
    def test_zone_parsing_notes_decoding_and_timeline_rendering(self):
        with self.assertRaises(RuntimeError):
            synth._zones_from_source("const x = {};")
        with self.assertRaises(RuntimeError):
            synth._zones_from_source("zones:[{keyRangeLow:0}]")

        pcm16 = struct.pack("<8h", 0, 8000, 16000, 8000, 0, -8000, -16000, -8000)
        b64 = base64.b64encode(pcm16).decode("ascii")
        src = f"var bank={{zones:[{{keyRangeLow:40,keyRangeHigh:80,originalPitch:6000,sampleRate:24000,loopStart:1,loopEnd:6,sample:'{b64}'}}]}};"
        zones = synth._zones_from_source(src)
        self.assertEqual(len(zones), 1)
        self.assertEqual(zones[0].encoding, "sample")

        # Notes extraction priority: note_spans -> midi_notes -> key tokens.
        self.assertEqual(synth._notes({"note_spans": [{"midi": 60, "offset_ms": 5, "duration_ms": 30}]}), [(60, 5.0, 30.0)])
        self.assertEqual(synth._notes({"midi_notes": [62, 65], "duration_ms": 40}), [(62, 0.0, 40.0), (65, 0.0, 40.0)])
        self.assertTrue(len(synth._notes({"key": "1t", "duration_ms": 20})) == 2)

        decoded = synth._decode_zone("w36_test", zones[0], 48000)
        self.assertEqual(len(decoded), 16)
        self.assertIs(synth._decode_zone("w36_test", zones[0], 48000), decoded)

        voice = synth._voice(zones[0], decoded, 60, 20.0, 48000, 0.5)
        self.assertGreater(len(voice), 100)
        self.assertGreater(float(np.max(np.abs(voice))), 0.0)

        # Render legacy_synth + sampled zone + progress + cancel + bounds checks.
        with self.assertRaises(RuntimeError):
            synth.render_timeline({"events": []}, "legacy_synth")
        with self.assertRaises(RuntimeError):
            synth.render_timeline({"duration_ms": 99_999_999, "events": [{"at_ms": 0, "duration_ms": 10, "key": "1"}]}, "legacy_synth")

        progress_hits = []
        out_legacy = synth.render_timeline(
            {"duration_ms": 50, "events": [{"at_ms": 0, "duration_ms": 25, "midi_notes": [60]}]},
            "legacy_synth", volume_percent=80, sample_rate=8000,
            progress=lambda done, total: progress_hits.append((done, total)),
        )
        self.assertEqual(progress_hits, [(1, 1)])
        self.assertGreater(float(np.max(np.abs(out_legacy))), 0.0)

        with patch.object(synth, "_load_zones", return_value=(zones, 0.7)):
            out_sampled = synth.render_timeline(
                {"duration_ms": 40, "events": [{"at_ms": 0, "duration_ms": 20, "midi_notes": [60, 120]}]},
                "w36_test", sample_rate=8000,
            )
            self.assertGreater(float(np.max(np.abs(out_sampled))), 0.0)

        with self.assertRaises(RuntimeError):
            synth.render_timeline(
                {"duration_ms": 40, "events": [{"at_ms": 0, "duration_ms": 10, "midi_notes": [60]}]},
                "legacy_synth", sample_rate=8000, cancel=lambda: True,
            )

        # File-encoding branch raises cleanly when ffmpeg missing.
        file_zone = synth.Zone(0, 127, 6000, 0, 0, 44100, 0, 0, base64.b64encode(b"bad").decode("ascii"), "file")
        with patch.object(synth, "_FFMPEG", Path("Z:/definitely-missing-ffmpeg.exe")), patch("shutil.which", return_value=None):
            with self.assertRaises(RuntimeError):
                synth._decode_zone("w36_missing_ff", file_zone, 48000)


class GeminiTranscriptionContractsTest(unittest.TestCase):
    def _import_handler(self):
        base = str(ROOT / "server" / "gemini-backend" / "interactions")
        added_path = False
        if base not in sys.path:
            sys.path.insert(0, base)
            added_path = True
        saved = {}
        stubs = {}
        try:
            import google.genai  # noqa: F401
        except Exception:
            google_mod = sys.modules.get("google") or types.ModuleType("google")
            genai_mod = types.ModuleType("google.genai")
            types_mod = types.ModuleType("google.genai.types")
            types_mod.Part = types.SimpleNamespace(from_bytes=lambda **kw: kw)
            types_mod.GenerateContentConfig = lambda **kw: kw
            genai_mod.types = types_mod
            google_mod.genai = genai_mod
            stubs.update({"google": google_mod, "google.genai": genai_mod, "google.genai.types": types_mod})
        try:
            import pydub  # noqa: F401
        except Exception:
            pydub_mod = types.ModuleType("pydub")

            class _FakeSegment:
                @staticmethod
                def from_wav(buf):
                    return _FakeSegment()

                def export(self, out, format="mp3"):
                    out.write(b"ID3FAKE")

            pydub_mod.AudioSegment = _FakeSegment
            stubs["pydub"] = pydub_mod

        for name, mod in stubs.items():
            saved[name] = sys.modules.get(name)
            sys.modules[name] = mod

        def cleanup():
            for name, prev in saved.items():
                if prev is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = prev
            if added_path and base in sys.path:
                sys.path.remove(base)

        self.addCleanup(cleanup)
        import importlib
        return importlib.import_module("main_server_files.transcription.transcription_handler")

    def test_transcribe_audio_and_pcm_conversion_branches(self):
        th = self._import_handler()

        class _FakeSegment:
            @staticmethod
            def from_wav(buf):
                return _FakeSegment()

            def export(self, out, format="mp3"):
                out.write(b"ID3MP3")

        with patch.object(th, "AudioSegment", _FakeSegment):
            self.assertEqual(asyncio.run(th.convert_pcm_to_mp3(b"\x00\x00" * 16)), b"ID3MP3")
            self.assertEqual(asyncio.run(th.convert_pcm_to_mp3(io.BytesIO(b"\x00\x00" * 8))), b"ID3MP3")
            self.assertIsNone(asyncio.run(th.convert_pcm_to_mp3(12345)))

        self.assertIsNone(asyncio.run(th.transcribe_audio(b"\x00\x00", None)))

        def make_client(resp_or_exc):
            async def gen(**kwargs):
                if isinstance(resp_or_exc, Exception):
                    raise resp_or_exc
                return resp_or_exc
            return types.SimpleNamespace(aio=types.SimpleNamespace(models=types.SimpleNamespace(generate_content=gen)))

        async def ok_mp3(_):
            return b"ID3MP3"

        with patch.object(th, "convert_pcm_to_mp3", side_effect=ok_mp3):
            self.assertIsNone(asyncio.run(th.transcribe_audio(b"x", make_client(None))))
            self.assertIsNone(asyncio.run(th.transcribe_audio(b"x", make_client(types.SimpleNamespace(parts=[types.SimpleNamespace(text="")])))))
            self.assertEqual(asyncio.run(th.transcribe_audio(b"x", make_client(types.SimpleNamespace(finish_reason=3)))), "[Content filtered by safety settings]")
            self.assertEqual(asyncio.run(th.transcribe_audio(b"x", make_client(types.SimpleNamespace(finish_reason=8)))), "[Audio not clear enough for transcription]")
            self.assertEqual(asyncio.run(th.transcribe_audio(b"x", make_client(types.SimpleNamespace(finish_reason=99)))), "[Transcription unavailable]")
            self.assertEqual(asyncio.run(th.transcribe_audio(b"x", make_client(types.SimpleNamespace(text="[GEMINI: hello I.O.D.E. P.P.P.]")))), "hello Puck")
            self.assertEqual(asyncio.run(th.transcribe_audio(b"x", make_client(types.SimpleNamespace(text="<Not recognizable>")))), "[Audio content not recognizable]")
            self.assertIsNone(asyncio.run(th.transcribe_audio(b"x", make_client(RuntimeError("api fail")))))


class AudioflixBridgeSecurityAndRoutingContractsTest(unittest.TestCase):
    def test_origin_and_provider_capture_authorization_boundaries(self):
        self.assertTrue(audioflix_bridge._can_control(_FakeHandler({"Origin": "http://127.0.0.1:8765"})))
        self.assertTrue(audioflix_bridge._can_control(_FakeHandler({"Origin": "chrome-extension://abcdef"})))
        self.assertFalse(audioflix_bridge._can_control(_FakeHandler({"Origin": "https://evil.example"})))
        self.assertFalse(audioflix_bridge._can_control(_FakeHandler({}, client_ip="198.51.100.5")))

        self.assertTrue(audioflix_bridge._can_cli_control(_FakeHandler({})))
        self.assertFalse(audioflix_bridge._can_cli_control(_FakeHandler({"Origin": "http://127.0.0.1:8765"})))

        ok_hdrs = {
            "Content-Type": "application/json; charset=utf-8",
            "X-EveOS-Provider-Capture": "v1",
            "Origin": "http://127.0.0.1:8765",
            "Host": "127.0.0.1:8765",
            "Sec-Fetch-Site": "same-origin",
        }
        self.assertTrue(audioflix_bridge._can_start_provider_capture(_FakeHandler(ok_hdrs)))
        self.assertFalse(audioflix_bridge._can_start_provider_capture(_FakeHandler({**ok_hdrs, "Content-Type": "text/plain"})))
        self.assertFalse(audioflix_bridge._can_start_provider_capture(_FakeHandler({**ok_hdrs, "X-EveOS-Provider-Capture": "v0"})))
        self.assertFalse(audioflix_bridge._can_start_provider_capture(_FakeHandler({**ok_hdrs, "Host": "localhost:8765"})))
        self.assertFalse(audioflix_bridge._can_start_provider_capture(_FakeHandler({**ok_hdrs, "Sec-Fetch-Site": "cross-site"})))

        with patch.object(audioflix_bridge._file_auth, "verify", side_effect=lambda v: v == "secret"):
            file_hdrs = {
                "Content-Type": "application/json",
                "X-EveOS-Provider-Capture": "v1",
                "Origin": "null",
                "X-EveOS-Provider-File-Auth": "secret",
            }
            self.assertTrue(audioflix_bridge._can_start_provider_capture(_FakeHandler(file_hdrs)))
            self.assertFalse(audioflix_bridge._can_start_provider_capture(_FakeHandler({**file_hdrs, "X-EveOS-Provider-File-Auth": "bad"})))

    def test_get_and_post_dispatch_guards_and_payload_limits(self):
        with patch("server_modules.audioflix_spotify_http.handle_get_request", return_value=False), \
             patch("server_modules.audioflix_spotify_edge_http.handle_get_request", return_value=False), \
             patch.object(audioflix_bridge, "list_devices", return_value={"ok": True, "devices": [{"id": "d1"}]}), \
             patch.object(audioflix_bridge, "get_voice_debug", return_value=[]):
            h = _FakeHandler({"Origin": "chrome-extension://xyz"})
            self.assertTrue(audioflix_bridge.handle_get_request(h, "/api/audioflix/status", {}))
            self.assertEqual(h.payload()["devices"], [])
            self.assertEqual(h.response_headers.get("Access-Control-Allow-Origin"), "chrome-extension://xyz")

            for forbidden_path in ("/api/audioflix/voice-debug", "/api/audioflix/hotkeys/status",
                                   "/api/audioflix/spotify-browser/status", "/api/audioflix/resolve-url",
                                   "/api/audioflix/playlist", "/api/audioflix/spotify-playlist", "/api/audioflix/port/1"):
                fh = _FakeHandler({}, client_ip="203.0.113.1")
                self.assertTrue(audioflix_bridge.handle_get_request(fh, forbidden_path, {}))
                self.assertEqual(fh.status, HTTPStatus.FORBIDDEN)

            self.assertFalse(audioflix_bridge.handle_get_request(_FakeHandler(), "/api/unrelated", {}))

        with patch("server_modules.audioflix_spotify_http.handle_post_request", return_value=False), \
             patch("server_modules.audioflix_spotify_edge_http.handle_post_request", return_value=False):
            # Provider capture start requires capture auth and valid body size.
            h_forb = _FakeHandler({"Origin": "http://127.0.0.1:8765"})
            self.assertTrue(audioflix_bridge.handle_post_request(h_forb, "/api/audioflix/provider-capture/start"))
            self.assertEqual(h_forb.status, HTTPStatus.FORBIDDEN)

            h_big = _FakeHandler({
                "Content-Type": "application/json", "X-EveOS-Provider-Capture": "v1",
                "Origin": "http://127.0.0.1:8765", "Host": "127.0.0.1:8765", "Content-Length": str(256 * 1024),
            })
            self.assertTrue(audioflix_bridge.handle_post_request(h_big, "/api/audioflix/provider-capture/start"))
            self.assertEqual(h_big.status, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)

            # Qualify-volume blocks browser origins, permits CLI localhost.
            h_browser = _FakeHandler({"Origin": "http://127.0.0.1:8765"})
            self.assertTrue(audioflix_bridge.handle_post_request(h_browser, "/api/audioflix/spotify-browser/qualify-volume"))
            self.assertEqual(h_browser.status, HTTPStatus.FORBIDDEN)

            with patch.object(audioflix_bridge, "spotify_browser_qualify_volume", return_value={"ok": True, "v": 0.5}):
                h_cli = _FakeHandler({"Content-Length": "2"}, body=b"{}")
                self.assertTrue(audioflix_bridge.handle_post_request(h_cli, "/api/audioflix/spotify-browser/qualify-volume"))
                self.assertEqual(h_cli.payload()["v"], 0.5)

            self.assertFalse(audioflix_bridge.handle_post_request(_FakeHandler(), "/api/audioflix/no-such-route"))


if __name__ == "__main__":
    unittest.main()
