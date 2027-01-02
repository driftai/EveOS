"""Wave 44 behavioral contracts for AudioFlix Piano queue, HTTP bridge, and PCM player."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

from server_modules import (
    audioflix_bridge as bridge,
    audioflix_bridge_player as bridge_player,
    audioflix_piano_queue as piano_queue,
)


class _BridgeHandler:
    def __init__(self, headers=None, body=b"", client=("127.0.0.1", 55555), port=8765):
        self.headers = Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v
        if body and "Content-Length" not in self.headers:
            self.headers["Content-Length"] = str(len(body))
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.client_address = client
        self.server = SimpleNamespace(server_address=("127.0.0.1", port))
        self.status = None
        self.out_headers = {}

    def send_response(self, status):
        self.status = int(status)

    def send_header(self, key, value):
        self.out_headers[key] = value

    def end_headers(self):
        pass

    def json_body(self):
        return json.loads(self.wfile.getvalue().decode("utf-8"))


class PianoQueueBridgePlayerTests(unittest.TestCase):
    def test_piano_queue_contracts_mute_regression_and_worker(self):
        with self.assertRaises(RuntimeError):
            piano_queue._entries([])
        with self.assertRaises(RuntimeError):
            piano_queue._entries([{"queueId": "a", "songId": "s1"}, {"queueId": "a", "songId": "s2"}])
        self.assertEqual(len(piano_queue._entries([{"queueId": "q1", "songId": "s1"}])), 1)

        with tempfile.TemporaryDirectory() as tmp:
            songs_path = Path(tmp) / "songs.json"
            songs_path.write_text(json.dumps({"songs": [
                {"id": "s1", "sheet": "t y u", "recommended_interval_ms": 120,
                 "identifiers": {"custom": {"override_speed": 1.2}}},
                {"id": "s2", "sheet": "a s d"},
            ]}), encoding="utf-8")
            with mock.patch.object(piano_queue, "SONGS_PATH", songs_path):
                songs = piano_queue._songs()
                tl = piano_queue._timeline(songs["s1"], {"piano_layout": "88", "gate_percent": 50})
                self.assertIn("events", tl)
                with self.assertRaises(RuntimeError):
                    piano_queue._timeline({"id": "empty", "sheet": "   "}, {})

                q_shuffle = {
                    "entries": [{"queueId": "q1", "songId": "s1"}, {"queueId": "q2", "songId": "s2"}],
                    "cursor": 1, "currentQueueId": "q2", "loop": True, "mode": "shuffle", "cycle": 0, "active": True,
                }
                nxt = piano_queue._choose(q_shuffle)
                self.assertEqual(q_shuffle["cycle"], 1)
                self.assertEqual(nxt["queueId"], "q1")
                q_end = {
                    "entries": [{"queueId": "q1", "songId": "s1"}], "cursor": 0, "currentQueueId": "q1",
                    "loop": False, "mode": "ordered", "cycle": 0, "active": True,
                }
                self.assertIsNone(piano_queue._choose(q_end))
                self.assertFalse(q_end["active"])

                fake_entry = {"sessionId": "sess1", "token": "tok1", "ownerId": "own1", "generation": 1,
                              "deviceId": "sd:1", "soundId": "grand", "sampleRate": 48000}
                fake_pub = {"sessionId": "sess1", "ownerId": "own1", "generation": 1, "state": "playing"}
                auth_payload = {"sessionId": "sess1", "sessionToken": "tok1", "ownerId": "own1", "generation": 1}

                with (mock.patch.object(piano_queue.native, "_require", return_value=(None, fake_entry)),
                      mock.patch.object(piano_queue.native, "_public", return_value=fake_pub),
                      mock.patch.object(piano_queue.native, "_ACTIVE_ID", "sess1"),
                      mock.patch.object(piano_queue.native, "status", return_value={"state": "playing"}),
                      mock.patch.object(piano_queue, "_worker")):
                    armed = piano_queue.handle("/api/audioflix/piano-native/queue-arm", {
                        **auth_payload,
                        "items": [{"queueId": "q1", "songId": "s1"}, {"queueId": "q2", "songId": "s2"}],
                        "currentQueueId": "q1", "mode": "ordered", "loop": False, "volumePercent": 0,
                    })
                    self.assertTrue(armed["active"])
                    # Regression: explicit volumePercent=0 must stay muted (0.0), not escalate to 100.
                    self.assertEqual(piano_queue._QUEUE["volumePercent"], 0.0)
                    st = piano_queue.handle("/api/audioflix/piano-native/queue-status", auth_payload)
                    self.assertEqual(st["playingSongId"], "s1")
                    upd = piano_queue.handle("/api/audioflix/piano-native/queue-update", {
                        **auth_payload, "mode": "shuffle", "loop": True, "transitionMs": 400,
                        "items": [{"queueId": "q2", "songId": "s2"}, {"queueId": "q1", "songId": "s1"}],
                    })
                    self.assertEqual(upd["cursor"], 1)
                    with self.assertRaises(RuntimeError):
                        piano_queue.update({**auth_payload, "items": [{"queueId": "q2", "songId": "s2"}]})
                    with self.assertRaises(RuntimeError):
                        piano_queue.handle("/api/audioflix/piano-native/unknown", auth_payload)

                cancel = mock.MagicMock()
                cancel.wait.side_effect = [False, False, False]
                cancel.is_set.return_value = False
                wq = {
                    "queueId": "nq", "initialAuth": auth_payload, "currentAuth": dict(auth_payload),
                    "entries": [{"queueId": "q1", "songId": "s1"}, {"queueId": "q2", "songId": "s2"}],
                    "currentQueueId": "q1", "cursor": 0, "playingQueueId": "q1", "playingSongId": "s1",
                    "ownerId": "own1", "deviceId": "sd:1", "soundId": "grand", "sampleRate": 48000,
                    "volumePercent": 0.0, "options": {}, "mode": "ordered", "loop": False,
                    "transitionMs": 250, "cycle": 0, "active": True, "cancel": cancel, "error": "",
                }
                piano_queue._QUEUE = wq
                with (mock.patch.object(piano_queue.native, "status", side_effect=[{"state": "complete"}, {"state": "stopped", "message": "done"}]),
                      mock.patch.object(piano_queue.native, "start", return_value={"sessionId": "sess2", "sessionToken": "tok2", "ownerId": "own1", "generation": 2}) as start_mock):
                    piano_queue._worker(wq)
                    self.assertEqual(start_mock.call_args.args[0]["volumePercent"], 0.0)
                    self.assertEqual(wq["playingSongId"], "s2")
                    self.assertFalse(wq["active"])
                piano_queue.invalidate()

    def test_audioflix_bridge_auth_get_post_and_pcm_player(self):
        ext_h = _BridgeHandler({"Origin": "chrome-extension://abc"})
        bridge._send_json(ext_h, {"ok": True})
        self.assertEqual(ext_h.out_headers["Access-Control-Allow-Origin"], "chrome-extension://abc")
        self.assertTrue(bridge._can_control(_BridgeHandler({"Origin": "http://127.0.0.1:8765"}, client=("::ffff:127.0.0.1", 1))))
        self.assertFalse(bridge._can_control(_BridgeHandler({}, client=("10.0.0.5", 1))))
        self.assertFalse(bridge._can_cli_control(_BridgeHandler({"Origin": "http://127.0.0.1:8765"})))
        self.assertTrue(bridge._can_cli_control(_BridgeHandler({})))

        good_cap = _BridgeHandler({
            "Content-Type": "application/json; charset=utf-8",
            "X-EveOS-Provider-Capture": "v1",
            "Origin": "http://127.0.0.1:8765",
            "Host": "127.0.0.1:8765",
            "Sec-Fetch-Site": "same-origin",
        })
        self.assertTrue(bridge._can_start_provider_capture(good_cap))
        bad_port = _BridgeHandler({
            "Content-Type": "application/json", "X-EveOS-Provider-Capture": "v1",
            "Origin": "http://127.0.0.1:9999", "Host": "127.0.0.1:8765",
        })
        self.assertFalse(bridge._can_start_provider_capture(bad_port))
        file_cap = _BridgeHandler({
            "Content-Type": "application/json", "X-EveOS-Provider-Capture": "v1",
            "Origin": "file://", "Sec-Fetch-Site": "none", "X-EveOS-Provider-File-Auth": "secret",
        })
        with mock.patch.object(bridge._file_auth, "verify", return_value=True):
            self.assertTrue(bridge._can_start_provider_capture(file_cap))

        with (mock.patch.object(bridge, "list_devices", return_value={"ok": True, "devices": [{"id": "sd:1"}]}),
              mock.patch.object(bridge, "get_voice_debug", return_value=[{"vid": "v1"}])):
            h1 = _BridgeHandler()
            self.assertTrue(bridge.handle_get_request(h1, "/api/audioflix/status", {}))
            self.assertEqual(h1.json_body()["devices"], [])
            h2 = _BridgeHandler()
            self.assertTrue(bridge.handle_get_request(h2, "/api/audioflix/devices", {"refresh": ["1"]}))
            self.assertEqual(len(h2.json_body()["devices"]), 1)
            h3 = _BridgeHandler(client=("10.0.0.5", 1))
            self.assertTrue(bridge.handle_get_request(h3, "/api/audioflix/voice-debug", {}))
            self.assertEqual(h3.status, 403)
            h4 = _BridgeHandler()
            self.assertTrue(bridge.handle_get_request(h4, "/api/audioflix/voice-debug", {}))
            self.assertEqual(h4.json_body()["players"][0]["vid"], "v1")
            self.assertFalse(bridge.handle_get_request(_BridgeHandler(), "/api/audioflix/nope", {}))

        h_forb = _BridgeHandler({"Content-Type": "application/json"}, body=b"{}")
        self.assertTrue(bridge.handle_post_request(h_forb, "/api/audioflix/provider-capture/start"))
        self.assertEqual(h_forb.status, 403)
        h_big = _BridgeHandler({
            "Content-Type": "application/json", "X-EveOS-Provider-Capture": "v1",
            "Origin": "http://127.0.0.1:8765", "Host": "127.0.0.1:8765",
            "Content-Length": str(200 * 1024),
        })
        self.assertTrue(bridge.handle_post_request(h_big, "/api/audioflix/provider-capture/start"))
        self.assertEqual(h_big.status, 413)
        with mock.patch.object(bridge, "warm", return_value={"ok": True, "warmed": True}):
            h_ok = _BridgeHandler(body=b'{"deviceId":"sd:1"}')
            self.assertTrue(bridge.handle_post_request(h_ok, "/api/audioflix/warm"))
            self.assertTrue(h_ok.json_body()["warmed"])
        with mock.patch.object(bridge, "warm", side_effect=RuntimeError("boom")):
            h_err = _BridgeHandler(body=b"{}")
            self.assertTrue(bridge.handle_post_request(h_err, "/api/audioflix/warm"))
            self.assertEqual(h_err.status, 400)

        fake_stream = SimpleNamespace(active=True, stop=lambda: None, close=lambda: None)
        player = bridge_player.PcmPlayer(
            device_index=0, source_rate=48000, channels=1,
            open_stream=lambda dev, ch, cb, sr: (fake_stream, 48000),
            resample=lambda s, _sr, _tr: np.asarray(s, dtype="float32"),
        )
        player.enqueue(np.full(8, 0.25, dtype="float32"), stream_id="s1")
        player.enqueue(np.full(8, 0.4, dtype="float32"), stream_id="s2")
        player.enqueue(np.linspace(0.0, 0.5, 16, dtype="float32"), stream_id="p1", lane="piano-pcm", source_rate=24000)
        player.enqueue(np.linspace(0.5, 0.8, 16, dtype="float32"), stream_id="p1", lane="piano-pcm", source_rate=24000)
        for i in range(34):
            player.add_voice(np.full(8, 0.05, dtype="float32"), vid=f"v{i}", vol=0.5)
        self.assertEqual(len(player.voices), 32)
        self.assertEqual(player.set_voice_paused("v33", True), 1)
        self.assertEqual(player.seek_voice("v33", 0.0001), 1)
        self.assertIsNotNone(player.voice_status("v33"))
        self.assertIsNone(player.voice_status("missing"))
        self.assertEqual(player.set_voice_volume("v33", 0.2), 1)
        out = np.zeros((16, 1), dtype="float32")
        player._callback(out, 16, None, None)
        self.assertTrue(np.all(np.abs(out) <= 1.0))
        self.assertGreater(float(np.max(np.abs(out))), 0.0)
        out64 = np.zeros((64, 1), dtype="float32")
        player._callback(out64, 64, None, None)
        player._callback(out64, 64, None, None)
        for _ in range(20):
            player.enqueue(np.ones(4, dtype="float32"), stream_id="p1", lane="piano-pcm", source_rate=48000)
        stats = player.lane_stats("piano-pcm")
        self.assertGreater(stats["dropped"], 0)
        self.assertGreater(stats["underruns"], 0)
        self.assertEqual(player.clear_stream(expected_id="wrong", lane="piano-pcm"), 0)
        self.assertGreater(player.clear_stream(expected_id="p1", lane="piano-pcm"), 0)
        self.assertTrue(player.stream_health("primary", expected_id="s2")["ok"])
        self.assertFalse(player.stream_health("primary", expected_id="other")["identityOk"])
        self.assertEqual(player.set_voices_paused(True), len(player.voices))
        self.assertGreaterEqual(player.clear_voices("v33"), 1)
        self.assertGreaterEqual(player.clear_voices(), 0)
        with mock.patch.object(player, "_mix", side_effect=RuntimeError("cb fail")):
            player._callback(out, 8, None, None)
            self.assertEqual(float(np.max(np.abs(out))), 0.0)
        player.close()
        self.assertFalse(player.stream_health()["active"])


if __name__ == "__main__":
    unittest.main()
