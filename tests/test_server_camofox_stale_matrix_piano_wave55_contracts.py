"""Wave 55B behavioral contracts for camofox_server, spotify_edge_stale, matrix_window_control, and Piano run.py."""
from __future__ import annotations

from contextlib import ExitStack
import ctypes
import errno
import io
import os
from pathlib import Path
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock
import urllib.error

from server_modules import (
    audioflix_spotify_edge_stale as stale,
    audioflix_spotify_windows_output as win_out,
    camofox_server as cs,
    matrix_taskbar_control,
    matrix_window_control as mwc,
)

PIANO_DIR = str(Path(__file__).resolve().parents[1] / "tools" / "Piano-Auto-Player")


class CamofoxServerWave55Contracts(unittest.TestCase):
    def test_compat_cache_disconnect_log_thread_ensure_and_requests(self):
        cs._append_server_log("   ")
        self.assertIn("camoufox", cs._windows_camofox_cache_root().lower())

        with mock.patch.object(cs.os, "name", "posix"):
            self.assertIsNone(cs._ensure_windows_camofox_compat_cache())

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            broot = base / "browser"
            broot.mkdir()
            (broot / "camoufox.exe").write_text("exe", encoding="utf-8")
            (broot / "version.json").write_text("{}", encoding="utf-8")
            croot = base / "home" / "Cache"
            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(cs, "_camofox_browser_root", return_value=str(broot)))
                stack.enter_context(mock.patch.object(cs, "_windows_camofox_cache_root", return_value=str(croot)))
                stack.enter_context(mock.patch.object(cs, "_camofox_browser_binary", return_value=str(broot / "camoufox.exe")))

                # mklink fails -> RuntimeError
                with mock.patch.object(cs.subprocess, "run", return_value=types.SimpleNamespace(returncode=1, stderr="denied", stdout="")):
                    with self.assertRaisesRegex(RuntimeError, "denied"):
                        cs._ensure_windows_camofox_compat_cache()

                # mklink returns 0 but files missing -> RuntimeError
                with mock.patch.object(cs.subprocess, "run", return_value=types.SimpleNamespace(returncode=0, stderr="", stdout="")):
                    with self.assertRaisesRegex(RuntimeError, "did not expose"):
                        cs._ensure_windows_camofox_compat_cache()

                # Existing incomplete cache raises
                croot.mkdir(parents=True)
                with self.assertRaisesRegex(RuntimeError, "incomplete"):
                    cs._ensure_windows_camofox_compat_cache()

                # Valid cache returns immediately
                (croot / "version.json").write_text("{}", encoding="utf-8")
                (croot / "camoufox.exe").write_text("exe", encoding="utf-8")
                self.assertEqual(cs._ensure_windows_camofox_compat_cache(), str(croot))

        # _is_client_disconnect & _safe_send_response
        e_win = OSError("reset")
        e_win.winerror = 10054
        self.assertTrue(cs._is_client_disconnect(e_win))
        self.assertTrue(cs._is_client_disconnect(OSError(errno.EPIPE, "pipe")))
        self.assertFalse(cs._is_client_disconnect(OSError(errno.ENOENT, "missing")))

        h_err = mock.MagicMock()
        h_err.send_response.side_effect = ValueError("not disconnect")
        with self.assertRaises(ValueError):
            cs._safe_send_response(h_err, 200, "text/plain", b"x")

        # _start_log_thread swallows empty lines & read errors
        pipe = io.StringIO("\nhello log\n")
        t = cs._start_log_thread(pipe, "[t]")
        t.join(timeout=2)
        self.assertIn("hello log", cs._server_log_tail_text())
        bad_pipe = mock.MagicMock()
        bad_pipe.readline.side_effect = RuntimeError("closed")
        cs._start_log_thread(bad_pipe, "[e]").join(timeout=2)

        # _probe_health error + _terminate_server_process kill fallback
        with mock.patch.object(cs, "_json_request", side_effect=RuntimeError("down")):
            self.assertFalse(cs._probe_health())
        proc = mock.MagicMock()
        proc.poll.return_value = None
        proc.terminate.side_effect = OSError("cant term")
        cs._SERVER_PROCESS = proc
        cs._terminate_server_process()
        proc.kill.assert_called_once()

        # ensure_camofox_server: missing runtime, missing browser, port-in-use walk, failure
        with mock.patch.object(cs, "is_camofox_runtime_available", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "runtime is not installed"):
                cs.ensure_camofox_server()
        with (
            mock.patch.object(cs, "is_camofox_runtime_available", return_value=True),
            mock.patch.object(cs, "_camofox_browser_ready", return_value=False),
        ):
            with self.assertRaisesRegex(RuntimeError, "browser is missing"):
                cs.ensure_camofox_server()

        fake_proc = mock.MagicMock(stdout=None, stderr=None)
        fake_proc.poll.return_value = 1
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(cs, "is_camofox_runtime_available", return_value=True))
            stack.enter_context(mock.patch.object(cs, "_camofox_browser_ready", return_value=True))
            stack.enter_context(mock.patch.object(cs, "_ensure_windows_camofox_compat_cache", return_value="C:/cache"))
            stack.enter_context(mock.patch.object(cs, "_probe_health", return_value=False))
            stack.enter_context(mock.patch.object(cs, "_candidate_camofox_server_ports", return_value=[9377, 9378]))
            stack.enter_context(mock.patch.object(cs, "_server_env", return_value={}))
            stack.enter_context(mock.patch.object(cs.subprocess, "Popen", return_value=fake_proc))
            stack.enter_context(mock.patch.object(cs, "_server_log_tail_text", return_value="Error: port in use"))
            with self.assertRaisesRegex(RuntimeError, "port in use"):
                cs.ensure_camofox_server()

        # _json_request empty body, text body, URLError + _cleanup_session
        r_empty = mock.MagicMock()
        r_empty.__enter__.return_value = r_empty
        r_empty.read.return_value = b""
        with mock.patch.object(cs.urllib.request, "urlopen", return_value=r_empty):
            self.assertEqual(cs._json_request("GET", "/x"), {})
        r_txt = mock.MagicMock()
        r_txt.__enter__.return_value = r_txt
        r_txt.read.return_value = b"plain-ok"
        r_txt.headers.get_content_charset.return_value = "utf-8"
        r_txt.headers.get.return_value = "text/plain"
        with mock.patch.object(cs.urllib.request, "urlopen", return_value=r_txt):
            self.assertEqual(cs._json_request("GET", "/x"), {"text": "plain-ok"})
        with mock.patch.object(cs.urllib.request, "urlopen", side_effect=urllib.error.URLError("refused")):
            with self.assertRaisesRegex(RuntimeError, "refused"):
                cs._json_request("GET", "/x")
        cs._cleanup_session("")
        with mock.patch.object(cs, "_json_request", side_effect=RuntimeError("ignore")):
            cs._cleanup_session("u1")


class SpotifyEdgeStaleWave55Contracts(unittest.TestCase):
    def test_live_profile_audio_and_retire_stale_host_guards(self):
        # _live_profile_audio with mocked pycaw & NativeWindowsBackend
        fake_backend = mock.MagicMock()
        fake_backend.com_initialized.return_value = ExitStack()
        fake_backend.war.list_output_devices.return_value = []
        with mock.patch.object(win_out, "NativeWindowsBackend", return_value=fake_backend):
            with self.assertRaisesRegex(RuntimeError, "no output endpoints"):
                stale._live_profile_audio({100})

        ep = types.SimpleNamespace(id="dev-1")
        fake_backend.war.list_output_devices.return_value = [ep]
        fake_ctl_inactive = mock.MagicMock(GetState=lambda: 0)
        fake_ctl_active = mock.MagicMock(GetState=lambda: 1)
        fake_sessions = mock.MagicMock(GetCount=lambda: 2, GetSession=lambda i: [fake_ctl_inactive, fake_ctl_active][i])
        fake_dev = types.SimpleNamespace(AudioSessionManager=types.SimpleNamespace(GetSessionEnumerator=lambda: fake_sessions))

        import pycaw.pycaw as pc
        import pycaw.utils as pu
        with (
            mock.patch.object(win_out, "NativeWindowsBackend", return_value=fake_backend),
            mock.patch.object(pc.AudioUtilities, "GetDeviceEnumerator", return_value=mock.MagicMock()),
            mock.patch.object(pc.AudioUtilities, "CreateDevice", return_value=None),
        ):
            with self.assertRaisesRegex(RuntimeError, "Cannot verify all"):
                stale._live_profile_audio({100})
        with (
            mock.patch.object(win_out, "NativeWindowsBackend", return_value=fake_backend),
            mock.patch.object(pc.AudioUtilities, "GetDeviceEnumerator", return_value=mock.MagicMock()),
            mock.patch.object(pc.AudioUtilities, "CreateDevice", return_value=fake_dev),
            mock.patch.object(pu, "AudioSession", return_value=types.SimpleNamespace(ProcessId=100)),
        ):
            self.assertTrue(stale._live_profile_audio({100}))
            self.assertFalse(stale._live_profile_audio({999}))

        # _snapshot & _verified_process edge errors
        with self.assertRaises(RuntimeError):
            stale._snapshot(lambda _p: {i: 1.0 for i in range(1, 70)}, Path("x"))
        with self.assertRaises(RuntimeError):
            stale._snapshot(lambda _p: {0: 1.0}, Path("x"))
        with self.assertRaises(RuntimeError):
            stale._verified_process(lambda _p: None, 5, 10.0, Path("p"), "msedge.exe", {5: 99.0})
        bad_proc = types.SimpleNamespace(create_time=lambda: 10.0, name=lambda: "chrome.exe")
        with self.assertRaises(RuntimeError):
            stale._verified_process(lambda _p: bad_proc, 5, 10.0, Path("p"), "msedge.exe", {5: 10.0})

        # retire_stale_host full graceful retirement + window_probe validation
        prof = Path("C:/Users/test/AppData/Local/EveOS") / stale.PROFILE_NAME
        with self.assertRaises(RuntimeError):
            stale.retire_stale_host(prof, lambda _p: {10: 5.0}, expected_executable="msedge.exe",
                                    window_probe=lambda _o: {"bad": 1}, close_windows=lambda _o: 1, audio_probe=lambda _o: False)
        with self.assertRaises(RuntimeError):
            stale.retire_stale_host(prof, lambda _p: {10: 5.0}, expected_executable="msedge.exe",
                                    window_probe=lambda _o: {"owned": -1, "other": 0}, close_windows=lambda _o: 1, audio_probe=lambda _o: False)

        # Graceful termination of remaining subprocess after window closes
        snaps = iter([{10: 5.0}, {10: 5.0}, {10: 5.0}, {10: 5.0}, {10: 5.0}, {10: 5.0}, {10: 5.0}, {}])
        wins = iter([{"owned": 1, "other": 0}, {"owned": 1, "other": 0}, {"owned": 0, "other": 0}, {"owned": 0, "other": 0}, {"owned": 0, "other": 0}])
        good_proc = types.SimpleNamespace(
            pid=10, create_time=lambda: 5.0, name=lambda: "msedge.exe",
            exe=lambda: "C:/Edge/msedge.exe", cmdline=lambda: ["msedge.exe", f"--user-data-dir={prof}"],
            terminate=mock.MagicMock(),
        )
        res = stale.retire_stale_host(
            prof, lambda _p: next(snaps), expected_executable="C:/Edge/msedge.exe",
            process_factory=lambda _pid: good_proc, wait_procs=lambda _t, timeout=3: None,
            window_probe=lambda _o: next(wins), close_windows=lambda _o: 1,
            audio_probe=lambda _o: False, sleep=lambda _s: None,
        )
        self.assertEqual(res, {"closedWindows": 1, "retiredPids": [10]})
        good_proc.terminate.assert_called_once()


class MatrixWindowAndPianoRunWave55Contracts(unittest.TestCase):
    def test_matrix_window_control_user32_enforcement_shutdown_and_errors(self):
        self.assertEqual(mwc.is_supported(), os.name == "nt")
        if os.name == "nt":
            u32 = mwc._user32()
            self.assertEqual(u32.IsWindow.restype, ctypes.wintypes.BOOL)

        # _read_extended_style error & _find_matrix_window EnumWindows failure
        fake_u32 = mock.MagicMock()
        fake_u32.GetWindowLongW.return_value = 0
        with mock.patch.object(mwc.ctypes, "get_last_error", return_value=5):
            with self.assertRaises(OSError):
                mwc._read_extended_style(fake_u32, 123)

        fake_u32.EnumWindows.return_value = 0
        with (
            mock.patch.object(mwc, "_user32", return_value=fake_u32),
            mock.patch.object(mwc.ctypes, "get_last_error", return_value=5),
        ):
            with self.assertRaises(OSError):
                mwc._find_matrix_window("token12345")

        # _apply_window_lock unlock + SetWindowPos rollback + mismatch
        u32_lock = mock.MagicMock()
        u32_lock.SetWindowLongW.return_value = 1
        u32_lock.SetWindowPos.return_value = 0
        with (
            mock.patch.object(mwc, "_user32", return_value=u32_lock),
            mock.patch.object(mwc, "_read_extended_style", return_value=mwc.WS_EX_NOACTIVATE),
            mock.patch.object(mwc.ctypes, "get_last_error", return_value=5),
        ):
            with self.assertRaises(OSError):
                mwc._apply_window_lock(99, False)
            self.assertGreaterEqual(u32_lock.SetWindowLongW.call_count, 2)

        # _start_enforcement + _enforcement_loop exit on closed window + shutdown restore
        ev_u32 = mock.MagicMock()
        ev_u32.IsWindow.side_effect = [True, False]
        with (
            mock.patch.object(mwc, "_BACKGROUND_INTERVAL_SECONDS", 0.005),
            mock.patch.object(mwc, "_user32", return_value=ev_u32),
            mock.patch.object(mwc, "_lock_needs_reassertion", side_effect=OSError("closed")),
        ):
            mwc._start_enforcement("tok_enforce_1", 555)
            state = mwc._ACTIVE_LOCKS.get("tok_enforce_1")
            if state and state.get("thread"):
                state["thread"].join(timeout=1.0)
            mwc._stop_enforcement("tok_enforce_1")

        mwc._ACTIVE_LOCKS["tok_shut_1"] = {"hwnd": 777, "stop": threading.Event(), "thread": None}
        with (
            mock.patch.object(mwc, "_user32", return_value=mock.MagicMock(IsWindow=lambda _h: True)),
            mock.patch.object(mwc, "_apply_window_lock", side_effect=OSError("gone")),
            mock.patch.object(matrix_taskbar_control, "shutdown") as m_shut,
        ):
            mwc.shutdown()
            m_shut.assert_called_once()

        # apply_request unsupported action + non-Windows + taskbar OSError
        self.assertFalse(mwc.apply_request({"token": "valid_tok_123", "action": "unknown"})["ok"])
        with mock.patch.object(mwc, "is_supported", return_value=False):
            self.assertFalse(mwc.apply_request({"token": "valid_tok_123"})["supported"])
        with (
            mock.patch.object(mwc, "is_supported", return_value=True),
            mock.patch.object(mwc, "_set_taskbar_autohide", side_effect=OSError("tb fail")),
        ):
            self.assertFalse(mwc.apply_request({"token": "valid_tok_123", "action": "immersive-taskbar", "enabled": False})["ok"])

    def test_piano_auto_player_run_registers_instagram_and_falls_back(self):
        if PIANO_DIR not in sys.path:
            sys.path.insert(0, PIANO_DIR)
        import importlib.util
        spec = importlib.util.spec_from_file_location("piano_auto_player_run_w55", Path(PIANO_DIR) / "run.py")
        mod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(mod)

        self.assertEqual(mod.source_discovery.SUPPORTED_MEDIA_HOSTS["instagram.com"], "Instagram")
        fake_self = mock.MagicMock()
        with mock.patch.object(mod, "resolve_and_download", return_value=(Path("a.wav"), {"title": "Reel", "source": "camofox", "duration": 12.5})):
            dl = mod._download_public_media_with_instagram_fallback(fake_self, "j1", "py", "https://www.instagram.com/reel/abc/", Path("."))
        self.assertEqual((dl.title, dl.audio_format, dl.duration), ("Reel", "wav", 12.5))

        with (
            mock.patch.object(mod, "resolve_and_download", side_effect=RuntimeError("offline")),
            mock.patch.object(mod, "_original_download_public_media", return_value="fallback-ok") as m_orig,
        ):
            self.assertEqual(
                mod._download_public_media_with_instagram_fallback(fake_self, "j2", "py", "https://www.instagram.com/reel/abc/", Path(".")),
                "fallback-ok",
            )
            m_orig.assert_called_once()
        with mock.patch.object(mod, "_original_download_public_media", return_value="yt-ok") as m_orig2:
            self.assertEqual(
                mod._download_public_media_with_instagram_fallback(fake_self, "j3", "py", "https://youtu.be/xyz", Path(".")),
                "yt-ok",
            )
            m_orig2.assert_called_once()


if __name__ == "__main__":
    unittest.main()
