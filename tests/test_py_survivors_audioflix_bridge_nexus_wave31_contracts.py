"""Wave 31 contracts: Python survivors + server_modules/audioflix_bridge.py + nexus_workspace_bridge.py."""

from __future__ import annotations

import asyncio
import io
import json
import os
import subprocess
import sys
import types
import unittest
from http import HTTPStatus
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
GEMINI_INTERACTIONS = ROOT / "server" / "gemini-backend" / "interactions"
if str(GEMINI_INTERACTIONS) not in sys.path:
    sys.path.insert(0, str(GEMINI_INTERACTIONS))


class FakeHandler:
    def __init__(self, headers=None, body=b"", client_ip="127.0.0.1", port=8765):
        self.headers = dict(headers or {})
        if body and "Content-Length" not in self.headers:
            self.headers["Content-Length"] = str(len(body))
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.client_address = (client_ip, 51234)
        self.server = types.SimpleNamespace(server_address=("127.0.0.1", port))
        self.status = None
        self.sent_headers = []

    def send_response(self, status):
        self.status = int(status)

    def send_header(self, k, v):
        self.sent_headers.append((k, v))

    def end_headers(self):
        pass

    def json_body(self):
        return json.loads(self.wfile.getvalue().decode("utf-8"))


class PythonSurvivorsWave31Tests(unittest.TestCase):
    def test_gemini_structure_facade_exports_all(self):
        import server_modules.eve_state_store_gemini_structure as facade

        self.assertTrue(hasattr(facade, "__all__"))
        self.assertIn("build_structured_scope", facade.__all__)
        self.assertIn("_compact_stored_notes", facade.__all__)
        for name in facade.__all__:
            self.assertTrue(hasattr(facade, name), f"Missing exported symbol {name}")

    def test_pinned_scorecard_impact_cli_entrypoint(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT / "tools" / "dex"))
        proc = subprocess.run(
            [sys.executable, "-B", str(ROOT / "tools" / "dex" / "pinned_scorecard_impact.py"), "--help"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("--scorecard-pair", proc.stdout)
        self.assertIn("--base", proc.stdout)

    def test_worldbook_90_main_guard_executes_main(self):
        layer_path = ROOT / "tools" / "World-Book" / "worldbook_runtime" / "layers" / "90_main.py"
        src = layer_path.read_text(encoding="utf-8")
        events = []

        class FakeDir:
            def mkdir(self, parents=False, exist_ok=False):
                events.append("mkdir")

        class FakeServer:
            def __init__(self, addr, handler):
                events.append(("bind", addr))

            def serve_forever(self):
                events.append("serve")
                raise KeyboardInterrupt()

            def server_close(self):
                events.append("close")

        class FakeParser:
            def __init__(self, **_kw):
                pass

            def add_argument(self, *_a, **_kw):
                pass

            def parse_args(self):
                return types.SimpleNamespace(port=8799, host="127.0.0.1", no_browser=True)

        ns = {
            "__name__": "__main__",
            "__file__": str(layer_path),
            "argparse": types.SimpleNamespace(ArgumentParser=FakeParser),
            "CONFIG": {"port": 8766},
            "DATA_DIR": FakeDir(),
            "IMPORTS_DIR": FakeDir(),
            "RECOVERY_UPLOADS_DIR": FakeDir(),
            "RECOVERY_ROLLBACKS_DIR": FakeDir(),
            "RECOVERY_TEMP_DIR": FakeDir(),
            "NARRATION_DOCUMENTS_DIR": FakeDir(),
            "reconcile_reader_restore": lambda: events.append("reconcile"),
            "cleanup_recovery_staging": lambda: events.append("cleanup"),
            "mimetypes": types.SimpleNamespace(add_type=lambda *a: events.append(("mime", a))),
            "save_config": lambda: events.append("save_config"),
            "ThreadingHTTPServer": FakeServer,
            "WorldBookHandler": object,
            "threading": types.SimpleNamespace(Timer=lambda *_a: types.SimpleNamespace(start=lambda: None)),
            "webbrowser": types.SimpleNamespace(open=lambda *_a: None),
            "restore_world_portal_desired_state_async": lambda: events.append("restore_portal"),
            "stop_world_portal": lambda persist=False: events.append(("stop_portal", persist)),
        }
        exec(compile(src, str(layer_path), "exec"), ns)
        self.assertIn(("bind", ("127.0.0.1", 8799)), events)
        self.assertIn("serve", events)
        self.assertIn("close", events)
        self.assertIn(("stop_portal", False), events)


class AudioflixBridgeWave31Tests(unittest.TestCase):
    def test_auth_helpers_control_capture_and_cli(self):
        from server_modules import audioflix_bridge as bridge

        # Remote IP rejected, ipv4-mapped loopback & chrome-extension allowed
        self.assertFalse(bridge._can_control(FakeHandler(client_ip="10.0.0.5")))
        self.assertTrue(bridge._can_control(FakeHandler(client_ip="::ffff:127.0.0.1", headers={"Origin": "chrome-extension://abc"})))
        self.assertFalse(bridge._can_control(FakeHandler(headers={"Origin": "https://evil.example"})))
        self.assertTrue(bridge._can_cli_control(FakeHandler()))
        self.assertFalse(bridge._can_cli_control(FakeHandler(headers={"Origin": "http://127.0.0.1:8765"})))

        # Provider capture same-origin localhost vs file:// credential vs cross-site rejection
        ok_local = FakeHandler(headers={
            "Content-Type": "application/json; charset=utf-8",
            "X-EveOS-Provider-Capture": "v1",
            "Origin": "http://127.0.0.1:8765",
            "Host": "127.0.0.1:8765",
            "Sec-Fetch-Site": "same-origin",
        })
        self.assertTrue(bridge._can_start_provider_capture(ok_local))
        wrong_port = FakeHandler(headers={
            "Content-Type": "application/json",
            "X-EveOS-Provider-Capture": "v1",
            "Origin": "http://127.0.0.1:9999",
            "Host": "127.0.0.1:8765",
        })
        self.assertFalse(bridge._can_start_provider_capture(wrong_port))
        with mock.patch.object(bridge._file_auth, "verify", side_effect=lambda tok: tok == "valid-key"):
            file_ok = FakeHandler(headers={
                "Content-Type": "application/json",
                "X-EveOS-Provider-Capture": "v1",
                "Origin": "file://",
                "X-EveOS-Provider-File-Auth": "valid-key",
            })
            self.assertTrue(bridge._can_start_provider_capture(file_ok))
            file_bad = FakeHandler(headers={
                "Content-Type": "application/json",
                "X-EveOS-Provider-Capture": "v1",
                "Origin": "null",
                "X-EveOS-Provider-File-Auth": "wrong",
            })
            self.assertFalse(bridge._can_start_provider_capture(file_bad))

    def test_get_and_post_routing_guards_and_dispatch(self):
        from server_modules import audioflix_bridge as bridge
        from server_modules import audioflix_spotify_http, audioflix_spotify_edge_http
        from server_modules import audioflix_hotkeys, audioflix_spotify, audioflix_spotify_browser

        with mock.patch.object(audioflix_spotify_http, "handle_get_request", return_value=False), \
             mock.patch.object(audioflix_spotify_edge_http, "handle_get_request", return_value=False), \
             mock.patch.object(bridge, "list_devices", return_value={"ok": True, "devices": [{"id": "d1"}]}), \
             mock.patch.object(bridge, "get_voice_debug", return_value=[{"id": "v1"}]), \
             mock.patch.object(audioflix_hotkeys, "status", return_value={"ok": True, "bindings": {}}), \
             mock.patch.object(audioflix_spotify, "normalize_playlist_input", return_value={"ok": True, "url": "https://open.spotify.com/playlist/1", "embedUrl": "e"}), \
             mock.patch.object(audioflix_spotify_browser, "status", return_value={"helperReachable": True}), \
             mock.patch.object(audioflix_spotify_browser, "list_playlist", return_value={"ok": True, "tracks": []}):
            h = FakeHandler(headers={"Origin": "chrome-extension://ext1"})
            self.assertTrue(bridge.handle_get_request(h, "/api/audioflix/status", {}))
            self.assertEqual(h.json_body()["devices"], [])
            self.assertTrue(any(k == "Access-Control-Allow-Origin" for k, _ in h.sent_headers))

            h_dev = FakeHandler()
            self.assertTrue(bridge.handle_get_request(h_dev, "/api/audioflix/devices", {"force": ["1"]}))
            self.assertEqual(len(h_dev.json_body()["devices"]), 1)

            h_forb = FakeHandler(client_ip="192.168.1.9")
            self.assertTrue(bridge.handle_get_request(h_forb, "/api/audioflix/voice-debug", {}))
            self.assertEqual(h_forb.status, HTTPStatus.FORBIDDEN)

            h_vd = FakeHandler()
            self.assertTrue(bridge.handle_get_request(h_vd, "/api/audioflix/voice-debug", {}))
            self.assertEqual(h_vd.json_body()["players"], [{"id": "v1"}])

            h_hk = FakeHandler()
            self.assertTrue(bridge.handle_get_request(h_hk, "/api/audioflix/hotkeys/status", {}))
            self.assertTrue(h_hk.json_body()["ok"])

            h_sp = FakeHandler()
            self.assertTrue(bridge.handle_get_request(h_sp, "/api/audioflix/spotify-playlist", {"url": ["https://open.spotify.com/playlist/1"]}))
            self.assertTrue(h_sp.json_body()["managedBrowserImport"])

            self.assertFalse(bridge.handle_get_request(FakeHandler(), "/api/audioflix/unknown", {}))

        with mock.patch.object(audioflix_spotify_http, "handle_post_request", return_value=False), \
             mock.patch.object(audioflix_spotify_edge_http, "handle_post_request", return_value=False):
            # Provider capture start without auth -> 403
            h_cap_403 = FakeHandler(body=b'{"x":1}')
            self.assertTrue(bridge.handle_post_request(h_cap_403, "/api/audioflix/provider-capture/start"))
            self.assertEqual(h_cap_403.status, HTTPStatus.FORBIDDEN)

            # Provider capture oversize -> 413
            h_cap_big = FakeHandler(headers={"Content-Length": str(512 * 1024)}, body=b"{}")
            self.assertTrue(bridge.handle_post_request(h_cap_big, "/api/audioflix/provider-capture/stop"))
            self.assertEqual(h_cap_big.status, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)

            # CLI-only qualify-volume rejects browser Origin
            h_qv_403 = FakeHandler(headers={"Origin": "http://127.0.0.1:8765"}, body=b"{}")
            self.assertTrue(bridge.handle_post_request(h_qv_403, "/api/audioflix/spotify-browser/qualify-volume"))
            self.assertEqual(h_qv_403.status, HTTPStatus.FORBIDDEN)

            # Normal action dispatch + exception -> 400
            with mock.patch.object(bridge, "warm", return_value={"ok": True, "warmed": True}):
                h_warm = FakeHandler(body=b'{"device":"default"}')
                self.assertTrue(bridge.handle_post_request(h_warm, "/api/audioflix/warm"))
                self.assertTrue(h_warm.json_body()["warmed"])

            with mock.patch.object(bridge, "play_tone", side_effect=RuntimeError("boom")):
                h_err = FakeHandler(body=b"{}")
                self.assertTrue(bridge.handle_post_request(h_err, "/api/audioflix/play-tone"))
                self.assertEqual(h_err.status, HTTPStatus.BAD_REQUEST)
                self.assertEqual(h_err.json_body()["message"], "boom")

            self.assertFalse(bridge.handle_post_request(FakeHandler(), "/api/audioflix/does-not-exist"))


class NexusWorkspaceBridgeWave31Tests(unittest.TestCase):
    def test_workspace_binding_and_streaming_turn(self):
        fake_rt = types.ModuleType("main_server_files.media_processing.realtime_input_processor")
        fake_sm = types.ModuleType("main_server_files.session_management.session_manager")
        fake_sessions = {}
        dispatched = []

        async def fake_process_realtime_input(payload, session, monitor, audio_proc):
            dispatched.append(payload)

        fake_rt.process_realtime_input = fake_process_realtime_input
        fake_sm.active_sessions = fake_sessions

        saved_mods = {k: sys.modules.get(k) for k in (
            "main_server_files",
            "main_server_files.media_processing",
            "main_server_files.media_processing.realtime_input_processor",
            "main_server_files.session_management",
            "main_server_files.session_management.session_manager",
            "main_server_files.websocket_server.session_handler.nexus_workspace_bridge",
        )}
        try:
            import importlib.util
            sys.modules["main_server_files.media_processing.realtime_input_processor"] = fake_rt
            sys.modules["main_server_files.session_management.session_manager"] = fake_sm
            nwb_path = GEMINI_INTERACTIONS / "main_server_files" / "websocket_server" / "session_handler" / "nexus_workspace_bridge.py"
            spec = importlib.util.spec_from_file_location("nexus_workspace_bridge_wave31", nwb_path)
            nwb = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(nwb)

            # Empty sessions -> unavailable
            snap0 = nwb.workspace_snapshot()
            self.assertFalse(snap0["bound"])
            self.assertEqual(snap0["state"], "unavailable")

            # Add two interactive open sessions -> ambiguous
            echoed = []
            class FakeMonitor:
                def __init__(self, open_flag=True):
                    self._open = open_flag
                def is_websocket_open(self):
                    return self._open
                async def safe_send(self, msg):
                    echoed.append(json.loads(msg))

            fake_sessions["c1"] = {"session_role": "interactive", "session": object(), "connection_monitor": FakeMonitor(True), "model": "gemini-live", "voice_name": "Aoede", "connected_at": "t1"}
            fake_sessions["c2"] = {"session_role": "interactive", "session": object(), "connection_monitor": FakeMonitor(True), "model": "gemini-live"}
            fake_sessions["bg"] = {"session_role": "background", "session": object(), "connection_monitor": FakeMonitor(True)}
            fake_sessions["closed"] = {"session_role": "interactive", "session": object(), "connection_monitor": FakeMonitor(False)}

            self.assertFalse(nwb.workspace_snapshot()["bound"])
            self.assertTrue(nwb.workspace_snapshot("c1")["bound"])
            self.assertFalse(nwb.workspace_snapshot("missing")["bound"])

            # Remove c2 so c1 is unique and run full streaming turn
            fake_sessions.pop("c2")
            async def run_turn():
                events = []
                async def producer():
                    await asyncio.sleep(0.01)
                    self.assertTrue(nwb.nexus_owns_audio("c1"))
                    await nwb.publish_text("c1", "hello")
                    await nwb.publish_transcription("c1", "spoken")
                    await nwb.publish_audio("c1", b"\x01\x02", 24000)
                    await nwb.publish_turn_complete("c1")

                task = asyncio.create_task(producer())
                async for ev in nwb.stream_workspace_turn("ping nexus", "req-1", timeout_seconds=5):
                    events.append(ev)
                await task
                return events

            events = asyncio.run(run_turn())
            self.assertEqual([e["type"] for e in events], ["bound", "text", "transcription", "audio", "turn_complete"])
            self.assertFalse(nwb.nexus_owns_audio("c1"))
            self.assertEqual(len(dispatched), 1)
            self.assertEqual(echoed[0]["type"], "nexus_workspace_user_message")

            # Empty prompt raises ValueError
            with self.assertRaises(ValueError):
                async def bad():
                    async for _ in nwb.stream_workspace_turn("   ", "req-2"):
                        pass
                asyncio.run(bad())
        finally:
            for k, v in saved_mods.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v


if __name__ == "__main__":
    unittest.main()
