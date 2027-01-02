"""Wave 53B behavioral contracts for Audioflix hotkeys and native bridge playback."""
from __future__ import annotations

import base64
import ctypes
import threading
import types
import unittest
from unittest import mock

import numpy as np

from server_modules import (
    audioflix_bridge_playback as pb,
    audioflix_hotkeys as hk,
)


def _pcm_b64(samples=(1000, -1000, 500, -500)):
    return base64.b64encode(np.array(samples, dtype="<i2").tobytes()).decode("ascii")


class AudioflixHotkeysContracts(unittest.TestCase):
    def setUp(self):
        self._saved = {
            "bindings": dict(hk._bindings),
            "started": hk._started,
            "tid": hk._loop_tid[0],
            "bypass": (hk._bypass_id[0], hk._bypass_combo[0], hk._bypassed[0], hk._bypass_ok[0]),
            "transport": (hk._transport_id[0], hk._transport_combo[0], hk._transport_ok[0], hk._transport_seq[0]),
            "last_fired": dict(hk._last_fired),
            "last_error": dict(hk._last_error),
        }
        hk._bindings.clear()
        hk._last_fired.clear()
        hk._last_error.clear()
        hk._bypassed[0] = False
        hk._bypass_id[0] = 0
        hk._bypass_combo[0] = None
        hk._bypass_ok[0] = None
        hk._transport_id[0] = 0
        hk._transport_combo[0] = None
        hk._transport_ok[0] = None
        hk._loop_tid[0] = 0
        while not hk._cmd_q.empty():
            hk._cmd_q.get_nowait()

    def tearDown(self):
        hk._bindings.clear()
        hk._bindings.update(self._saved["bindings"])
        hk._started = self._saved["started"]
        hk._loop_tid[0] = self._saved["tid"]
        hk._bypass_id[0], hk._bypass_combo[0], hk._bypassed[0], hk._bypass_ok[0] = self._saved["bypass"]
        hk._transport_id[0], hk._transport_combo[0], hk._transport_ok[0], hk._transport_seq[0] = self._saved["transport"]
        hk._last_fired.clear()
        hk._last_fired.update(self._saved["last_fired"])
        hk._last_error.clear()
        hk._last_error.update(self._saved["last_error"])
        while not hk._cmd_q.empty():
            hk._cmd_q.get_nowait()

    def test_available_wake_elevated_bypass_and_ensure_thread(self):
        self.assertIsInstance(hk.available(), bool)
        self.assertIsInstance(hk._is_elevated(), bool)
        hk._loop_tid[0] = 4321
        fake_user32 = mock.MagicMock()
        fake_user32.PostThreadMessageW.side_effect = RuntimeError("closed")
        fake_shell32 = mock.MagicMock()
        fake_shell32.IsUserAnAdmin.side_effect = RuntimeError("no-shell")
        fake_windll = types.SimpleNamespace(user32=fake_user32, shell32=fake_shell32)
        with mock.patch.object(ctypes, "windll", fake_windll, create=True):
            hk._wake()
            fake_user32.PostThreadMessageW.assert_called_once_with(4321, 0, 0, 0)
            self.assertFalse(hk._is_elevated())

        hk._bindings[7] = {"mods": 0, "vk": 0x41}
        with mock.patch.object(hk, "_wake"):
            self.assertFalse(hk._set_bypass_state(False))
            self.assertTrue(hk._set_bypass_state(True))
            self.assertEqual(hk._cmd_q.get_nowait(), ("unregister", 7))
            self.assertTrue(hk._set_bypass_state(False))
            self.assertEqual(hk._cmd_q.get_nowait(), ("register", 7, 0, 0x41))

        hk._started = False
        with mock.patch.object(threading, "Thread") as th_cls:
            hk._ensure_thread()
            hk._ensure_thread()
            th_cls.assert_called_once()

    def test_trigger_fallback_error_and_message_loop_dispatch(self):
        hk._trigger(999)
        player = mock.MagicMock()
        hk._bindings[10] = {"samples": np.zeros(4, dtype="float32"), "rate": 48000, "device": "sd:9", "vol": 0.5, "combo": "f5"}
        calls = []

        def fake_player_for(dev, rate, ch):
            calls.append(dev)
            if dev == "sd:9":
                raise RuntimeError("device gone")
            return player

        with mock.patch.object(pb, "_player_for", side_effect=fake_player_for):
            hk._trigger(10)
        self.assertEqual(calls, ["sd:9", "default"])
        player.clear_voices.assert_called_once_with("hotkey-10")
        self.assertEqual(hk._last_fired["deviceId"], "default")

        hk._bindings[11] = {"samples": np.zeros(4, dtype="float32"), "rate": 48000, "device": "default", "vol": 0.5, "combo": "f6"}
        with mock.patch.object(pb, "_player_for", side_effect=RuntimeError("no audio")):
            hk._trigger(11)
        self.assertIn("no audio", hk._last_error["message"])

        hk._bypass_id[0] = 50
        hk._transport_id[0] = 60
        hk._cmd_q.put(("register", 50, 0, 0x70))
        events = [(0, 0, 0), (1, hk.WM_HOTKEY, 50), (1, hk.WM_HOTKEY, 60), (1, hk.WM_HOTKEY, 70), (1, 0x0100, 0)]
        idx = [0]

        def fake_get_message(msg_ptr, *_args):
            if idx[0] >= len(events):
                raise StopIteration("loop-done")
            ret, mtype, wp = events[idx[0]]
            idx[0] += 1
            msg_ptr._obj.message = mtype
            msg_ptr._obj.wParam = wp
            return ret

        user32 = mock.MagicMock()
        user32.RegisterHotKey.return_value = 1
        user32.GetMessageW.side_effect = fake_get_message
        kernel32 = mock.MagicMock()
        kernel32.GetCurrentThreadId.return_value = 777
        fake_windll = types.SimpleNamespace(user32=user32, kernel32=kernel32)
        with (
            mock.patch.object(ctypes, "windll", fake_windll, create=True),
            mock.patch.object(hk, "_toggle_bypass") as m_byp,
            mock.patch.object(hk, "_trigger_transport") as m_tr,
            mock.patch.object(hk, "_trigger") as m_trig,
        ):
            with self.assertRaises(StopIteration):
                hk._loop()
        m_byp.assert_called_once()
        m_tr.assert_called_once()
        m_trig.assert_called_once_with(70)
        user32.TranslateMessage.assert_called_once()
        user32.DispatchMessageW.assert_called_once()

    def test_set_bindings_preserves_zero_volume_and_handles_edge_paths(self):
        with mock.patch.object(hk, "available", return_value=False):
            self.assertFalse(hk._set_bindings({})["ok"])

        def drain_apply():
            user32 = mock.MagicMock()
            user32.RegisterHotKey.return_value = 1
            while not hk._cmd_q.empty():
                hk._apply(user32, hk._cmd_q.get_nowait())

        with (
            mock.patch.object(hk, "available", return_value=True),
            mock.patch.object(hk, "_ensure_thread"),
            mock.patch.object(hk._ready, "wait", return_value=True),
            mock.patch.object(hk, "_wake", side_effect=drain_apply),
            mock.patch.object(hk, "_is_elevated", return_value=False),
        ):
            res = hk._set_bindings({
                "deviceId": "",
                "sampleRate": 48000,
                "bypassCombo": "ctrl+alt+b",
                "transportCombo": "ctrl+alt+b",
                "bindings": [
                    {"combo": "f5", "audio": _pcm_b64(), "volume": 0.0},
                    {"combo": "f5", "audio": _pcm_b64(), "volume": 1.0},
                    {"combo": "bad+combo+x+y", "audio": _pcm_b64()},
                    {"combo": "f6", "audio": "!!!not-base64!!!"},
                ],
            })
        self.assertTrue(res["ok"])
        self.assertEqual(res["registered"], ["f5"])
        self.assertEqual(res["duplicates"], ["f5"])
        self.assertEqual(len(res["skipped"]), 2)
        self.assertTrue(res["transportConflict"])
        only_binding = next(iter(hk._bindings.values()))
        self.assertEqual(only_binding["device"], "default")
        self.assertEqual(only_binding["vol"], 0.0)


class AudioflixBridgePlaybackContracts(unittest.TestCase):
    def setUp(self):
        pb._PLAYERS.clear()
        pb._PLAYER_LOCKS.clear()

    def tearDown(self):
        pb._PLAYERS.clear()
        pb._PLAYER_LOCKS.clear()

    def test_resample_open_stream_and_refresh_devices(self):
        self.assertEqual(pb._resample_mono(np.array([], dtype="float32"), 24000, 48000).size, 0)
        up = pb._resample_mono(np.array([0.0, 1.0, 0.0, -1.0], dtype="float32"), 24000, 48000)
        self.assertEqual(up.size, 8)
        self.assertEqual(pb._resample_mono(np.array([0.5], dtype="float32"), 100000, 1).size, 0)

        with mock.patch.object(pb, "sd", None):
            pb.refresh_portaudio_devices()

        fake_sd = mock.MagicMock()
        fake_sd.query_devices.side_effect = RuntimeError("query failed")
        fake_sd.OutputStream.side_effect = RuntimeError("busy")
        with mock.patch.object(pb, "sd", fake_sd):
            with self.assertRaises(RuntimeError):
                pb._open_output_stream(3, 1, lambda *a: None, 48000)
            p_old = mock.MagicMock()
            pb._PLAYERS["sd:1:1:shared"] = p_old
            pb.refresh_portaudio_devices()
            p_old.close.assert_called_once()
            fake_sd._terminate.assert_called_once()
            fake_sd._initialize.assert_called_once()

    def test_player_for_enqueue_voice_mute_and_controls(self):
        with mock.patch.object(pb, "sd", None):
            with self.assertRaises(RuntimeError):
                pb._player_for("sd:0", 48000, 1)
            with self.assertRaises(RuntimeError):
                pb._enqueue_mono("sd:0", 48000, [0.0], "pcm")
            for fn in (pb.play_pcm, pb.play_tone, pb.play_media, pb.play_voice, pb.warm,
                       pb.set_voice_volume, pb.clear_voices, pb.pause_voices, pb.stop_stream):
                self.assertFalse(fn({})["ok"])

        fake_stream = types.SimpleNamespace(active=True, start=lambda: None, close=lambda: None)
        fake_sd = mock.MagicMock()
        fake_sd.default.device = (0, 2)
        fake_sd.query_devices.return_value = {"default_samplerate": 48000}
        fake_sd.OutputStream.return_value = fake_stream

        with mock.patch.object(pb, "sd", fake_sd):
            with self.assertRaises(RuntimeError):
                pb._player_for("sd:2", 48000, 1, lane="invalid-lane")
            dead = mock.MagicMock(closed=False, stream=types.SimpleNamespace(active=False))
            pb._PLAYERS["sd:2:1:shared"] = dead
            healed = pb._player_for("default", 48000, 1)
            dead.close.assert_called_once()
            self.assertIsNot(healed, dead)

            fake_sd.default.device = (0, -1)
            with self.assertRaises(RuntimeError):
                pb._player_for("default", 48000, 1)
            fake_sd.default.device = (0, 2)

            with mock.patch.object(pb, "_player_for", side_effect=[RuntimeError("bad"), healed]):
                res = pb._enqueue_mono("sd:9", 48000, [0.1, 0.2], "pcm")
                self.assertTrue(res["ok"])
                self.assertTrue(res["requestedDeviceUnavailable"])
                self.assertEqual(res["deviceId"], "default")
            with mock.patch.object(pb, "_player_for", side_effect=RuntimeError("strict fail")):
                with self.assertRaises(RuntimeError):
                    pb._enqueue_mono("sd:9", 48000, [0.1], "pcm", strict_device=True)

            self.assertFalse(pb.play_pcm({"audio": ""})["ok"])
            self.assertFalse(pb.play_voice({"audio": "", "deviceId": "sd:2"})["ok"])
            self.assertFalse(pb.play_voice({"audio": _pcm_b64(), "deviceId": ""})["ok"])
            v_res = pb.play_voice({"audio": _pcm_b64(), "deviceId": "sd:2", "channels": 2, "volume": 0.0, "voiceId": "v1", "replace": True})
            self.assertTrue(v_res["ok"])
            self.assertEqual(healed.voices[-1]["vol"], 0.0)

            self.assertFalse(pb.set_voice_volume({"deviceId": "sd:2"})["ok"])
            sv = pb.set_voice_volume({"deviceId": "sd:2", "voiceId": "v1", "volume": 0.0})
            self.assertEqual(sv["updated"], 1)
            self.assertEqual(healed.voices[-1]["vol"], 0.0)

            self.assertFalse(pb.warm({})["ok"])
            self.assertTrue(pb.warm({"deviceId": "sd:2", "sampleRate": 48000})["warmed"])
            with mock.patch.object(pb, "_player_for", side_effect=RuntimeError("boom")):
                self.assertFalse(pb.warm({"deviceId": "sd:2"})["ok"])
            with mock.patch.object(pb.audioflix_bridge_media, "play_tone", return_value={"ok": True}) as mt:
                self.assertTrue(pb.play_tone({"freq": 440})["ok"])
                mt.assert_called_once()
            with mock.patch.object(pb.audioflix_bridge_media, "play_media", return_value={"ok": True}) as mm:
                self.assertTrue(pb.play_media({"path": "a.wav"})["ok"])
                mm.assert_called_once()


if __name__ == "__main__":
    unittest.main()
