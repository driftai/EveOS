"""Wave 45 CRITICAL behavioral contracts for Spotify Edge lifecycle, text_hygiene, and server launcher."""
from __future__ import annotations

import argparse
import codecs
import importlib.util
import io
import os
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from server_modules import audioflix_spotify_edge_lifecycle as lifecycle
from tools.qualification import text_hygiene


def _load_launcher():
    path = Path(__file__).resolve().parents[1] / "server" / "eveos-server-launch.py"
    spec = importlib.util.spec_from_file_location("eveos_server_launch_mod", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeEdgeSession:
    def __init__(self, *, running=True, generation=1, revision=0, status="cable-routed",
                 paused=True, progress=0.0, current_time=0.0, hidden=True, manual_show=False):
        self._lock = threading.RLock()
        self._running = running
        self._generation = generation
        self._media_revision = revision
        self._status = status
        self._state = {"paused": paused, "currentTime": current_time}
        self._confirmed_progress = progress
        self._last_position_at = time.monotonic()
        self._manual_pause_revision = -1
        self._profile_path = "C:\\temp\\edge-prof"
        self._process_finder = lambda _p: [1234]
        self._window_id = "win-1"
        self._track_id = "trk-1"
        self._hidden = hidden
        self._manual_show = manual_show
        self._hide_pending = True
        self._autoplay_status = ""
        self._autoplay_attempted = False
        self._autoplay_attempted_revision = -1
        self._failure_revision = -1
        self._failure_kind = ""
        self._failure_reason = ""
        self._failure_terminal = False
        self._message = ""
        self.events = []

    def _hide_threshold(self):
        return 2.0

    def _record(self, event, **fields):
        self.events.append((event, fields))


class EdgeLifecycleCriticalTests(unittest.TestCase):
    def test_attempt_card_play_guards_retry_confirm_and_fallback(self):
        # Already verified playback short-circuits without calling UIA.
        s_ok = _FakeEdgeSession(paused=False, progress=3.0, current_time=3.5)
        with mock.patch("server_modules.audioflix_spotify_edge_window.try_card_play") as uia:
            lifecycle.attempt_card_play(s_ok, 1, 0)
            uia.assert_not_called()
            self.assertEqual(s_ok.events[-1][0], "auto-play-not-needed")

        # User manual pause suppresses autoplay.
        s_pause = _FakeEdgeSession()
        s_pause._manual_pause_revision = 0
        with mock.patch("server_modules.audioflix_spotify_edge_window.try_card_play") as uia:
            lifecycle.attempt_card_play(s_pause, 1, 0)
            uia.assert_not_called()
            self.assertEqual(s_pause.events[-1][0], "auto-play-suppressed-user-pause")

        # Stale generation/revision no-ops safely.
        lifecycle.attempt_card_play(_FakeEdgeSession(), 99, 0)
        lifecycle.attempt_card_play(_FakeEdgeSession(revision=2), 1, 1)

        # Retry succeeds when playback confirms after second UIA attempt.
        s_retry = _FakeEdgeSession()
        calls = []

        def fake_uia(pids, track, *, should_attempt, should_rehide, playback_confirmed):
            calls.append((pids, track, should_attempt(), should_rehide(), playback_confirmed()))
            if len(calls) == 1:
                return {"ok": False, "reason": "EVE_UIA_PLAY_CONTROL_UNAVAILABLE"}
            s_retry._state = {"paused": False, "currentTime": 2.5}
            s_retry._confirmed_progress = 2.5
            s_retry._last_position_at = time.monotonic()
            return {"ok": True, "playbackConfirmed": True}

        with (mock.patch("server_modules.audioflix_spotify_edge_window.try_card_play", side_effect=fake_uia),
              mock.patch.object(lifecycle.time, "sleep")):
            lifecycle.attempt_card_play(s_retry, 1, 0, delay=0.1)
            self.assertEqual(len(calls), 2)
            self.assertEqual(s_retry._autoplay_status, "confirmed")
            self.assertEqual(s_retry._failure_revision, -1)
            self.assertIn("confirmed", s_retry._message)

        # Invoked but unconfirmed leaves non-terminal provider-playback-unconfirmed.
        s_unconf = _FakeEdgeSession()
        with (mock.patch("server_modules.audioflix_spotify_edge_window.try_card_play", return_value={"ok": True, "reason": ""}),
              mock.patch.object(lifecycle.time, "sleep")):
            lifecycle.attempt_card_play(s_unconf, 1, 0)
            self.assertEqual(s_unconf._autoplay_status, "invoked-unconfirmed")
            self.assertEqual(s_unconf._failure_kind, "provider-playback-unconfirmed")
            self.assertFalse(s_unconf._failure_terminal)

        # Hidden manual-fallback reports hidden guidance.
        s_fail = _FakeEdgeSession(hidden=True, status="starting")
        with (mock.patch("server_modules.audioflix_spotify_edge_window.try_card_play", return_value={"ok": False, "reason": "NO_HWND"}),
              mock.patch.object(lifecycle.time, "sleep")):
            lifecycle.attempt_card_play(s_fail, 1, 0)
            self.assertEqual(s_fail._autoplay_status, "manual-fallback")
            self.assertEqual(s_fail._failure_kind, "host-control-unavailable")
            self.assertIn("hidden", s_fail._message)

    def test_watchdog_hide_and_resume_stalled(self):
        # Watchdog claims revision 1, polls until deadline, marks terminal, calls on_terminal.
        s_wd = _FakeEdgeSession(revision=1)
        clock = iter([100.0, 100.5, 110.0])
        with (mock.patch.object(lifecycle.time, "sleep"),
              mock.patch.object(lifecycle.time, "monotonic", side_effect=lambda: next(clock, 120.0)),
              mock.patch.object(lifecycle, "attempt_card_play") as play_mock,
              mock.patch("server_modules.audioflix_spotify_edge_queue.on_terminal") as term_mock):
            lifecycle.watch_playback_start(s_wd, 1, 1, delay=0.1, deadline=5.0)
            play_mock.assert_called_once_with(s_wd, 1, 1)
            term_mock.assert_called_once_with(s_wd, 1)
            self.assertTrue(s_wd._failure_terminal)
            self.assertEqual(s_wd._failure_kind, "provider-start-timeout")

        # Revision 0 early return when already verified.
        s_done = _FakeEdgeSession(revision=0, paused=False, progress=3.0, current_time=3.0)
        with (mock.patch.object(lifecycle.time, "sleep"),
              mock.patch.object(lifecycle, "attempt_card_play") as play_mock):
            lifecycle.watch_playback_start(s_done, 1, 0, delay=0.1, deadline=1.0)
            play_mock.assert_not_called()

        # hide_when_playing: guard abort, exact 1 match hides, 0 matches reports message.
        s_guard = _FakeEdgeSession(paused=True)
        with mock.patch.object(lifecycle.time, "sleep"):
            lifecycle.hide_when_playing(s_guard, 1)
            self.assertFalse(s_guard._hide_pending)

        s_hide = _FakeEdgeSession(paused=False, progress=3.0, current_time=3.0, hidden=False)
        with (mock.patch.object(lifecycle.time, "sleep"),
              mock.patch("server_modules.audioflix_spotify_edge_window.matching_windows", return_value=["h1"]),
              mock.patch("server_modules.audioflix_spotify_edge_window.hide_exact_window", return_value=True)):
            lifecycle.hide_when_playing(s_hide, 1)
            self.assertTrue(s_hide._hidden)

        s_no_win = _FakeEdgeSession(paused=False, progress=3.0, current_time=3.0, hidden=False)
        with (mock.patch.object(lifecycle.time, "sleep"),
              mock.patch("server_modules.audioflix_spotify_edge_window.matching_windows", return_value=[])):
            lifecycle.hide_when_playing(s_no_win, 1)
            self.assertIn("unavailable", s_no_win._message)

        # resume_if_stalled: paused records event; playing no-ops.
        s_res = _FakeEdgeSession(paused=True, revision=2)
        with mock.patch.object(lifecycle.time, "sleep"):
            lifecycle.resume_if_stalled(s_res, 1, 2)
            self.assertEqual(s_res.events[-1][0], "resume-unconfirmed")
        s_res._state["paused"] = False
        before = len(s_res.events)
        with mock.patch.object(lifecycle.time, "sleep"):
            lifecycle.resume_if_stalled(s_res, 1, 2)
            self.assertEqual(len(s_res.events), before)


class TextHygieneAndLauncherCriticalTests(unittest.TestCase):
    def test_text_hygiene_check_is_strictly_readonly_and_preserves_bom_crlf(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            clean_crlf = base / "clean.txt"
            clean_crlf.write_bytes(codecs.BOM_UTF8 + b"a\r\nb\r\n")
            dirty_lf = base / "dirty.txt"
            dirty_lf.write_bytes(b"hello\n\n\n")
            empty_f = base / "empty.txt"
            empty_f.write_bytes(b"")

            # Regression: --check MUST NOT write to disk (preserves write_bytes untouched).
            with (mock.patch.object(sys, "argv", ["text_hygiene.py", "--check", str(clean_crlf), str(empty_f)]),
                  mock.patch.object(Path, "write_bytes", side_effect=AssertionError("check must be read-only")),
                  redirect_stdout(io.StringIO()) as out):
                self.assertEqual(text_hygiene.main(), 0)
                self.assertIn("TEXT_HYGIENE_GREEN", out.getvalue())

            with (mock.patch.object(sys, "argv", ["text_hygiene.py", "--check", str(dirty_lf)]),
                  mock.patch.object(Path, "write_bytes", side_effect=AssertionError("check must be read-only")),
                  redirect_stdout(io.StringIO()) as out):
                self.assertEqual(text_hygiene.main(), 1)
                self.assertIn("TEXT_HYGIENE_RED", out.getvalue())

            # Normalize fixes dirty_lf and leaves clean_crlf untouched.
            with (mock.patch.object(sys, "argv", ["text_hygiene.py", str(clean_crlf), str(dirty_lf), str(base / "missing")]),
                  redirect_stdout(io.StringIO()) as out):
                self.assertEqual(text_hygiene.main(), 0)
                self.assertIn("TEXT_HYGIENE_NORMALIZED", out.getvalue())
            self.assertEqual(dirty_lf.read_bytes(), b"hello\n")

            with (mock.patch.object(sys, "argv", ["text_hygiene.py", str(dirty_lf)]),
                  redirect_stdout(io.StringIO()) as out):
                self.assertEqual(text_hygiene.main(), 0)
                self.assertIn("TEXT_HYGIENE_ALREADY_CLEAN", out.getvalue())

    def test_eveos_server_launcher_host_normalization_args_and_shutdown(self):
        mod = _load_launcher()
        self.assertEqual(mod.normalize_host("localhost"), "127.0.0.1")
        self.assertEqual(mod.normalize_host("loopback"), "127.0.0.1")
        self.assertEqual(mod.normalize_host("0.0.0.0"), "0.0.0.0")
        with self.assertRaises(argparse.ArgumentTypeError):
            mod.normalize_host("192.168.1.5")

        configured = []
        ran = []
        fake_server = SimpleNamespace(
            configure_modular_store=lambda r, p: configured.append((r, p)),
            run_server=lambda port, open_browser, host: (ran.append((port, open_browser, host)) or 0),
        )
        with (mock.patch.object(sys, "argv", ["eveos-server-launch.py", "8765", "--host", "0.0.0.0", "--modular-root", "C:\\My", "Folder", "--no-browser", "--persist-modular-root"]),
              mock.patch.object(mod, "load_server_module", return_value=fake_server),
              mock.patch("server_modules.audioflix_spotify_presentation.stop_engine", return_value={"ok": True, "alreadyStopped": False}),
              redirect_stdout(io.StringIO()) as out):
            self.assertEqual(mod.main(), 0)
            self.assertEqual(configured, [("C:\\My Folder", True)])
            self.assertEqual(ran, [(8765, False, "0.0.0.0")])
            self.assertIn("Managed Spotify engine stopped.", out.getvalue())

        with (mock.patch("server_modules.audioflix_spotify_presentation.stop_engine", side_effect=RuntimeError("nope")),
              redirect_stdout(io.StringIO()) as out):
            mod.shutdown_managed_subsystems()
            self.assertIn("cleanup skipped", out.getvalue())


if __name__ == "__main__":
    unittest.main()
