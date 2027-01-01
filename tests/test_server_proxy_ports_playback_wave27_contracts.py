import base64
import gzip
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server_modules import proxy as proxy_mod
from server_modules import audioflix_bridge_ports as ports_mod
from server_modules import audioflix_bridge_playback as pb_mod


class FakeHttpHandler:
    def __init__(self, headers=None, body=b""):
        self.headers = Message()
        for k, v in (headers or []):
            self.headers[k] = v
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.status = None
        self.sent_headers = {}
        self.errors = []

    def send_response(self, status):
        self.status = int(status)

    def send_header(self, k, v):
        self.sent_headers[k] = v

    def end_headers(self):
        pass

    def send_error(self, code, message=""):
        self.status = int(code)
        self.errors.append((int(code), message))


class FakeUpstream:
    def __init__(self, body, headers=None, status=200):
        self._buf = io.BytesIO(body)
        self.headers = Message()
        for k, v in (headers or []):
            self.headers[k] = v
        self.status = status

    def getheader(self, k, default=None):
        return self.headers.get(k, default)

    def getcode(self):
        return self.status

    def read(self, n=-1):
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestProxyPortsPlaybackWave27(unittest.TestCase):
    def test_proxy_get_post_wikimedia_retry_streaming_and_errors(self):
        self.assertTrue(proxy_mod._is_wikimedia_request("https://en.wikipedia.org/wiki/A"))
        self.assertFalse(proxy_mod._is_wikimedia_request("https://example.com/a"))
        self.assertEqual(proxy_mod._origin_referer("https://example.com/p"), "https://example.com/")
        self.assertEqual(proxy_mod._retry_after_seconds("2.5"), 2.5)
        self.assertEqual(proxy_mod._retry_after_seconds("999"), 0.0)
        self.assertEqual(proxy_mod._retry_after_seconds("invalid"), 0.0)

        # Missing url parameter -> 400
        h0 = FakeHttpHandler()
        proxy_mod.handle_proxy_request(h0, {})
        self.assertEqual(h0.status, 400)

        # Invalid private target rejected -> 400
        h1 = FakeHttpHandler()
        proxy_mod.handle_proxy_request(h1, {"url": ["http://127.0.0.1/secret"]})
        self.assertEqual(h1.status, 400)

        # Wikimedia 429 retry + gzip decompression
        gz_body = gzip.compress(b'{"wiki":"ok"}')
        calls = {"n": 0}

        class FakeOpener:
            def open(self, req, timeout=30):
                calls["n"] += 1
                if calls["n"] == 1 and "wikipedia.org" in req.full_url:
                    hdrs = Message()
                    hdrs["Retry-After"] = "0.01"
                    raise urllib.error.HTTPError(req.full_url, 429, "Too Many", hdrs, io.BytesIO(b"wait"))
                if "googlevideo.com" in req.full_url:
                    return FakeUpstream(b"MP4DATA", [("Content-Type", "video/mp4"), ("Content-Range", "bytes 0-6/7")], status=206)
                return FakeUpstream(gz_body, [("Content-Type", "application/json"), ("Content-Encoding", "gzip")])

        with mock.patch.object(proxy_mod, "validate_proxy_target", return_value=(True, "ok")), \
             mock.patch.object(proxy_mod, "build_public_opener", return_value=FakeOpener()), \
             mock.patch.object(proxy_mod, "_throttle_wikimedia_request"), \
             mock.patch.object(proxy_mod.time, "sleep"):
            hw = FakeHttpHandler()
            proxy_mod.handle_proxy_request(hw, {"url": ["https://en.wikipedia.org/api"]})
            self.assertEqual(hw.status, 200)
            self.assertEqual(hw.wfile.getvalue(), b'{"wiki":"ok"}')

            # Streaming media with Range & googlevideo UA branch
            hm = FakeHttpHandler(headers=[("Range", "bytes=0-6")])
            proxy_mod.handle_proxy_request(hm, {"url": ["https://r1.googlevideo.com/videoplayback?c=ANDROID_VR"], "media": ["1"]})
            self.assertEqual(hm.status, 206)
            self.assertEqual(hm.wfile.getvalue(), b"MP4DATA")

            # POST proxy success
            hp = FakeHttpHandler(headers=[("Content-Length", "5"), ("Content-Type", "application/json")], body=b'{"a":1}'[:5])
            proxy_mod.handle_proxy_post_request(hp, {"url": ["https://en.wikipedia.org/post"]})
            self.assertEqual(hp.status, 200)
            self.assertEqual(hp.wfile.getvalue(), b'{"wiki":"ok"}')

        # URLError -> 502 and unexpected error -> 500
        for err, expected in [(urllib.error.URLError("down"), 502), (RuntimeError("boom"), 500)]:
            bad_opener = mock.Mock()
            bad_opener.open.side_effect = err
            with mock.patch.object(proxy_mod, "validate_proxy_target", return_value=(True, "ok")), \
                 mock.patch.object(proxy_mod, "build_public_opener", return_value=bad_opener):
                he = FakeHttpHandler()
                proxy_mod.handle_proxy_request(he, {"url": ["https://search.brave.com/q"]})
                self.assertEqual(he.status, expected)
                hpe = FakeHttpHandler()
                proxy_mod.handle_proxy_post_request(hpe, {"url": ["https://example.org/post"]})
                self.assertEqual(hpe.status, expected)

    def test_audioflix_bridge_ports_list_file_range_and_remote_media(self):
        self.assertEqual(ports_mod._parse_range("bytes=0-3", 10), (0, 3))
        self.assertEqual(ports_mod._parse_range("bytes=-4", 10), (6, 9))
        self.assertEqual(ports_mod._parse_range("bytes=20-30", 10), "invalid")
        self.assertIsNone(ports_mod._parse_range("bytes=0-1,2-3", 10))
        self.assertTrue(ports_mod._remote_media_type_allowed("audio/mpeg; charset=utf-8"))
        self.assertFalse(ports_mod._remote_media_type_allowed("text/html"))

        with tempfile.TemporaryDirectory() as tmp:
            sub = Path(tmp) / "sub"
            sub.mkdir()
            mp3 = sub / "song.mp3"
            mp3.write_bytes(b"0123456789")
            txt = Path(tmp) / "note.txt"
            txt.write_text("hi", encoding="utf-8")

            responses = []
            send_json = lambda h, obj, status=200: responses.append((int(status), obj))
            saved_dirs = set(ports_mod._ALLOWED_DIRS)
            try:
                ports_mod._ALLOWED_DIRS.clear()
                with mock.patch.object(ports_mod, "_save_registry"):
                    # Missing / nonexistent dir
                    ports_mod.handle_port_get_request(FakeHttpHandler(), "/api/audioflix/port/list", {}, send_json)
                    self.assertEqual(responses[-1][0], 400)
                    ports_mod.handle_port_get_request(FakeHttpHandler(), "/api/audioflix/port/list", {"path": [str(Path(tmp) / "nope")]}, send_json)
                    self.assertEqual(responses[-1][0], 404)

                    # Valid listing authorizes dir + subdir and returns only audio files
                    ports_mod.handle_port_get_request(FakeHttpHandler(), "/api/audioflix/port/list", {"path": [tmp]}, send_json)
                    self.assertTrue(responses[-1][1]["ok"])
                    self.assertEqual(len(responses[-1][1]["files"]), 1)

                # Non-audio rejected -> 403
                h_txt = FakeHttpHandler()
                ports_mod.handle_port_get_request(h_txt, "/api/audioflix/port/file", {"path": [str(txt)]}, send_json)
                self.assertEqual(h_txt.status, 403)

                # Ranged valid file (206) + unsatisfiable range (416) + basename fallback
                h_206 = FakeHttpHandler(headers=[("Range", "bytes=2-5")])
                ports_mod.handle_port_get_request(h_206, "/api/audioflix/port/file", {"path": [str(mp3)]}, send_json)
                self.assertEqual(h_206.status, 206)
                self.assertEqual(h_206.wfile.getvalue(), b"2345")

                h_416 = FakeHttpHandler(headers=[("Range", "bytes=50-60")])
                ports_mod.handle_port_get_request(h_416, "/api/audioflix/port/file", {"path": [str(mp3)]}, send_json)
                self.assertEqual(h_416.status, 416)

                h_fb = FakeHttpHandler()
                ports_mod.handle_port_get_request(h_fb, "/api/audioflix/port/file", {"path": [str(Path(tmp) / "song.mp3")]}, send_json)
                self.assertEqual(h_fb.status, 200)
                self.assertEqual(h_fb.wfile.getvalue(), b"0123456789")
            finally:
                ports_mod._ALLOWED_DIRS.clear()
                ports_mod._ALLOWED_DIRS.update(saved_dirs)

        # Remote media port: audio stream OK, non-media 415, 416 passthrough
        opener = mock.Mock()
        opener.open.return_value = FakeUpstream(b"AUDIO", [("Content-Type", "audio/mpeg"), ("Content-Length", "5")])
        with mock.patch.object(ports_mod, "validate_public_http_target", return_value=(True, "ok")), \
             mock.patch.object(ports_mod, "build_public_opener", return_value=opener):
            hr = FakeHttpHandler(headers=[("Range", "bytes=0-4")])
            ports_mod.handle_port_get_request(hr, "/api/audioflix/port/url", {"url": ["https://cdn.example/a.mp3"]}, lambda *a: None)
            self.assertEqual(hr.status, 200)
            self.assertEqual(hr.wfile.getvalue(), b"AUDIO")

            opener.open.return_value = FakeUpstream(b"<html>", [("Content-Type", "text/html")])
            h_html = FakeHttpHandler()
            ports_mod.handle_port_get_request(h_html, "/api/audioflix/port/url", {"url": ["https://cdn.example/page"]}, lambda *a: None)
            self.assertEqual(h_html.status, 415)

    def test_audioflix_bridge_playback_pcm_voice_controls_and_health(self):
        class FakeStream:
            def __init__(self):
                self.active = True
            def start(self): pass
            def stop(self): self.active = False
            def close(self): self.active = False

        fake_sd = mock.Mock()
        fake_sd.default.device = (0, 2)
        fake_sd.query_devices.return_value = {"default_samplerate": 48000}
        fake_sd.OutputStream.side_effect = lambda **kw: FakeStream()

        class FakePlayer:
            def __init__(self, idx, rate, ch, opener, resampler):
                self.stream, self.sample_rate = opener(idx, ch, lambda *a: None, rate)
                self.source_rate = rate
                self.closed = False
                self.voices = []
                self.voices_paused = False
                self.last_frames = 64
                self.cb_count = 3
            def enqueue(self, mono, sid, lane, rate): self.enqueued = (len(mono), sid, lane, rate)
            def lane_stats(self, lane): return {"dropped": 0, "underruns": 0, "backlogFrames": 4, "enqueuedFrames": 8}
            def add_voice(self, samples, vid, vol, rate): self.voices.append({"samples": samples, "pos": 0, "vid": vid, "vol": vol})
            def set_voice_volume(self, vid, vol):
                for v in self.voices:
                    if v["vid"] == vid: v["vol"] = vol; return 1
                return 0
            def clear_voices(self, vid):
                n = len(self.voices)
                self.voices = [] if vid is None else [v for v in self.voices if v["vid"] != vid]
                return n - len(self.voices)
            def set_voices_paused(self, paused): self.voices_paused = paused; return 1
            def clear_stream(self, sid, lane): return 1
            def stream_health(self, lane, exp): return {"ok": True, "active": True, "lane": lane}
            def close(self): self.closed = True

        pcm = base64.b64encode((b"\x10\x00" * 16)).decode("ascii")
        with mock.patch.object(pb_mod, "sd", fake_sd), \
             mock.patch.object(pb_mod, "_PcmPlayer", FakePlayer):
            pb_mod._PLAYERS.clear()
            pb_mod._PLAYER_LOCKS.clear()
            try:
                w = pb_mod.warm({"deviceId": "sd:2", "sampleRate": 24000})
                self.assertTrue(w["ok"] and w["warmed"])

                # Expired PCM rejected before decode
                stale = pb_mod.play_pcm({"audio": pcm, "deviceId": "sd:2", "sentAtMs": 1000, "maxAgeMs": 100})
                self.assertTrue(stale["stale"])

                # Stereo PCM downmixed and queued
                res = pb_mod.play_pcm({"audio": pcm, "deviceId": "sd:2", "channels": 2, "sampleRate": 24000})
                self.assertTrue(res["ok"] and res["queued"] == 8)

                # Voice layering, volume, pause, debug snapshot, health, stop stream, clear
                v = pb_mod.play_voice({"audio": pcm, "deviceId": "sd:2", "voiceId": "v1", "replace": True})
                self.assertTrue(v["ok"] and v["voices"] == 1)
                self.assertEqual(pb_mod.set_voice_volume({"deviceId": "sd:2", "voiceId": "v1", "volume": 0.5})["updated"], 1)
                self.assertTrue(pb_mod.pause_voices({"deviceId": "sd:2", "paused": True})["paused"])
                self.assertIn("sd:2:1:shared", pb_mod.get_voice_debug())
                self.assertTrue(pb_mod.stream_health("sd:2", "primary")["ok"])
                self.assertEqual(pb_mod.stop_stream({"deviceId": "sd:2", "itemId": "x"})["streamDropped"], 1)
                self.assertEqual(pb_mod.clear_voices({"deviceId": "sd:2", "voiceId": "v1"})["cleared"], 1)
                pb_mod.refresh_portaudio_devices()
                self.assertEqual(pb_mod.stream_health("sd:2", "primary")["reason"], "renderer-missing")
            finally:
                pb_mod._PLAYERS.clear()
                pb_mod._PLAYER_LOCKS.clear()


if __name__ == "__main__":
    unittest.main()
