import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server_modules import audioflix_spotify_edge as edge_mod


class TestSpotifyEdgeManagerWave27(unittest.TestCase):
    def test_executable_profile_and_unique_cable_helpers(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "Microsoft" / "Edge Beta" / "Application" / "msedge.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"")
            with mock.patch.object(os, "environ", os.environ | {"LOCALAPPDATA": tmp, "PROGRAMFILES": "", "PROGRAMFILES(X86)": ""}):
                self.assertEqual(edge_mod._edge_executable(), str(exe))
                self.assertEqual(edge_mod._profile(), Path(tmp) / "EveOS" / edge_mod.PROFILE_NAME)

            with mock.patch.object(os, "environ", os.environ | {"LOCALAPPDATA": "", "PROGRAMFILES": "", "PROGRAMFILES(X86)": ""}):
                with self.assertRaises(RuntimeError):
                    edge_mod._edge_executable()
                with self.assertRaises(RuntimeError):
                    edge_mod._profile()

        backend = SimpleNamespace(war=SimpleNamespace(list_output_devices=lambda: [
            SimpleNamespace(id="sd:1", name="Speakers"),
            SimpleNamespace(id="sd:2", name="CABLE Input (VB-Audio Virtual Cable)"),
        ]))
        self.assertEqual(edge_mod._unique_cable(backend).id, "sd:2")
        bad_backend = SimpleNamespace(war=SimpleNamespace(list_output_devices=lambda: []))
        with self.assertRaises(RuntimeError):
            edge_mod._unique_cable(bad_backend)

    def test_owned_processes_matches_both_user_data_dir_forms(self):
        prof = Path("C:/Users/Test/AppData/Local/EveOS/SpotifyEmbedEdgeBetaProfile")
        procs = [
            SimpleNamespace(info={"name": "msedge.exe", "pid": 10, "create_time": 100.0, "cmdline": ["msedge.exe", f"--user-data-dir={prof}"]}),
            SimpleNamespace(info={"name": "msedge.exe", "pid": 20, "create_time": 200.0, "cmdline": ["msedge.exe", "--user-data-dir", str(prof)]}),
            SimpleNamespace(info={"name": "chrome.exe", "pid": 30, "create_time": 300.0, "cmdline": [f"--user-data-dir={prof}"]}),
        ]
        fake_psutil = SimpleNamespace(
            NoSuchProcess=RuntimeError,
            AccessDenied=PermissionError,
            process_iter=lambda attrs: procs,
        )
        with mock.patch.dict(sys.modules, {"psutil": fake_psutil}):
            found = edge_mod._owned_processes(prof)
        self.assertEqual(found, {10: 100.0, 20: 200.0})

    def test_manager_play_controls_commands_restore_and_stop(self):
        launched = []
        closed_calls = []
        live_procs = {}
        active_sessions = []

        class FakeBackend:
            def __init__(self):
                self.values = {101: "sd:2", 202: "sd:2"}
            def get(self, pid):
                return self.values.get(pid)
            def set(self, pid, val):
                self.values[pid] = val

        mgr = edge_mod.EdgeSpotifyManager(
            process_finder=lambda p: dict(live_procs),
            session_finder=lambda b, l: list(active_sessions),
            close_window=lambda l, w: (closed_calls.append(w), 1)[1],
            launch=lambda argv, **kw: launched.append(argv),
        )

        # Validation errors on play
        with self.assertRaises(ValueError):
            mgr.play({"spotifyUri": "https://open.spotify.com/track/1"}, 8765)
        with self.assertRaises(ValueError):
            mgr.play({"spotifyUri": "spotify:track:1234567890123456789012", "deviceId": "bad"}, 8765)

        # Inactive commands fail closed
        self.assertFalse(mgr.command({"action": "show"}, 8765)["ok"])
        self.assertFalse(mgr.command({"action": "pause"}, 8765)["ok"])
        self.assertFalse(mgr.command({"action": "unknown-cmd"}, 8765)["ok"])
        self.assertTrue(mgr.command({"action": "stop"}, 8765)["ok"])

        uri = "spotify:track:1234567890123456789012"
        with tempfile.TemporaryDirectory() as tmp:
            prof = Path(tmp) / "profile"
            report = Path(tmp) / "report.jsonl"
            with mock.patch.object(edge_mod, "_profile", return_value=prof), \
                 mock.patch.object(edge_mod, "_edge_executable", return_value="msedge.exe"), \
                 mock.patch.object(edge_mod, "session_report_path", return_value=report), \
                 mock.patch("server_modules.audioflix_spotify_browser.status", return_value={"browserRunning": False}), \
                 mock.patch("server_modules.audioflix_spotify_edge_route.run_route"), \
                 mock.patch("server_modules.audioflix_spotify_edge_lifecycle.watch_playback_start"), \
                 mock.patch("server_modules.audioflix_spotify_edge_lifecycle.resume_if_stalled"), \
                 mock.patch("server_modules.audioflix_spotify_edge_window.matching_windows", return_value=[]), \
                 mock.patch("server_modules.audioflix_spotify_edge_window.hide_exact_window", return_value=True), \
                 mock.patch("server_modules.audioflix_spotify_edge_window.show_exact_window", return_value=True), \
                 mock.patch("server_modules.audioflix_spotify_edge_diagnostics.archive_live_report"):
                st = mgr.command({"action": "play", "payload": {"spotifyUri": uri, "deviceId": "sd:2", "gain": 0.7}}, 8765)
                self.assertTrue(st["running"])
                self.assertEqual(len(launched), 1)
                self.assertTrue(report.is_file())

                # Controls auth check
                self.assertFalse(mgr.controls("wrong")["ok"])
                # Pause, resume, seek validation + dedupe
                self.assertTrue(mgr.command({"action": "pause"}, 8765)["ok"])
                self.assertTrue(mgr.command({"action": "resume"}, 8765)["ok"])
                self.assertFalse(mgr.command({"action": "seek", "payload": {"spotifyUri": "spotify:track:aaaaaaaaaaaaaaaaaaaaaa", "seconds": 5}}, 8765)["ok"])
                self.assertFalse(mgr.command({"action": "seek", "payload": {"revision": "bad", "seconds": 5}}, 8765)["ok"])
                self.assertFalse(mgr.command({"action": "seek", "payload": {"revision": 99, "seconds": 5}}, 8765)["ok"])
                self.assertTrue(mgr.command({"action": "seek", "payload": {"spotifyUri": uri, "revision": 0, "seconds": 12}}, 8765)["ok"])
                self.assertTrue(mgr.command({"action": "seek", "payload": {"spotifyUri": uri, "revision": 0, "seconds": 25}}, 8765)["ok"])
                drained = mgr.controls(mgr._nonce)
                self.assertTrue(drained["ok"])
                seeks = [c for c in drained["commands"] if c["action"] == "seek"]
                self.assertEqual(len(seeks), 1)
                self.assertEqual(seeks[0]["seconds"], 25.0)

                # Hide refused while audible and unrouted, allowed when cable-routed; show works
                mgr._state["paused"] = False
                mgr._status = "opening"
                self.assertFalse(mgr.command({"action": "hide"}, 8765)["ok"])
                mgr._status = "cable-routed"
                self.assertEqual(mgr.command({"action": "hide"}, 8765)["status"], "hidden")
                self.assertTrue(mgr.command({"action": "show"}, 8765)["visible"])

                # Stop blocked if audio session still active -> close-required
                mgr._backend = FakeBackend()
                mgr._target = "sd:2"
                mgr._routes = {101: (50.0, "sd:0"), 999: (50.0, "sd:0")}
                live_procs[101] = 50.0
                active_sessions.append((101, "sd:2", object()))
                blocked = mgr.command({"action": "stop"}, 8765)
                self.assertFalse(blocked["ok"])
                self.assertEqual(mgr._status, "close-required")

                # Once sessions clear, stop succeeds and restores route for pid 101 (999 uncertain)
                active_sessions.clear()
                stopped = mgr.command({"action": "stop"}, 8765)
                self.assertTrue(stopped["ok"])
                self.assertEqual(mgr._backend.values[101], "sd:0")
                self.assertEqual(stopped["restoreUncertainPids"], [999])


if __name__ == "__main__":
    unittest.main()
