"""Wave 44 behavioral contracts for Instagram auth, Nexus control, and Windows output routing."""
from __future__ import annotations

import http.server
import json
import os
import socketserver
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from server_modules import (
    audioflix_instagram_browser_auth as ig_auth,
    audioflix_spotify_windows_output as win_out,
    nexus_browser_control as nexus_ctrl,
)


class _FakeWinBackend:
    def __init__(self, routes, pids=None, fail_set=None, bad_readback=None, fail_get=None, vol_sessions=1):
        self.routes = dict(routes)
        self.pids = list(pids if pids is not None else routes.keys())
        self.fail_set = set(fail_set or ())
        self.bad_readback = set(bad_readback or ())
        self.fail_get = set(fail_get or ())
        self.vol_sessions = vol_sessions
        self.resolved = {}
        self.vol_calls = []

    def resolve(self, sd_id):
        return self.resolved[sd_id]

    def process_ids(self, root_pid):
        return list(self.pids)

    def get(self, pid):
        if pid in self.fail_get:
            raise RuntimeError("dead pid")
        return self.routes.get(pid)

    def set(self, pid, endpoint):
        if pid in self.fail_set:
            raise RuntimeError("set failed")
        self.routes[pid] = "wrong-endpoint" if pid in self.bad_readback else endpoint

    def volume(self, root_pid, gain, target=None):
        self.vol_calls.append((root_pid, gain, target))
        return self.vol_sessions


class InstagramBrowserAuthTests(unittest.TestCase):
    def test_state_server_tabs_and_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "LOCALAPPDATA": tmp,
                "EVEOS_CAMOFOX_RUNTIME_ROOT": tmp,
                "EVEOS_CAMOFOX_SERVER_ENTRY": str(Path(tmp) / "server.js"),
                "EVEOS_CAMOFOX_NODE_BIN": "node",
            }
            with mock.patch.object(os, "environ", os.environ | env):
                self.assertEqual(ig_auth._state_read(), {})
                ig_auth._state_write({"userId": ig_auth.auth_user_id()})
                self.assertEqual(ig_auth._state_read()["userId"], ig_auth.auth_user_id())
                ig_auth._state_path().write_text("{bad", encoding="utf-8")
                self.assertEqual(ig_auth._state_read(), {})
                self.assertEqual(ig_auth.auth_port(), ig_auth.AUTH_PORT)

                with mock.patch.object(ig_auth, "_request", side_effect=[{"browserConnected": True}, RuntimeError("down")]):
                    self.assertTrue(ig_auth._health())
                    self.assertFalse(ig_auth._health())

                ig_auth._SERVER_PROCESS = SimpleNamespace(poll=lambda: None)
                with mock.patch.object(ig_auth, "_health", return_value=False):
                    self.assertFalse(ig_auth._start_server())
                ig_auth._SERVER_PROCESS = None

                fake_proc = SimpleNamespace(poll=lambda: None)
                with (mock.patch.object(ig_auth, "_health", side_effect=[False, False, True]),
                      mock.patch.object(ig_auth.subprocess, "Popen", return_value=fake_proc),
                      mock.patch.object(ig_auth.time, "sleep")):
                    self.assertTrue(ig_auth._start_server())

                exited = SimpleNamespace(poll=lambda: 1)
                ig_auth._SERVER_PROCESS = None
                with (mock.patch.object(ig_auth, "_health", return_value=False),
                      mock.patch.object(ig_auth.subprocess, "Popen", return_value=exited)):
                    self.assertFalse(ig_auth._start_server())
                ig_auth._SERVER_PROCESS = None

                with mock.patch.object(ig_auth, "_request", side_effect=[
                    {"tabs": [{"tabId": "t1"}]},
                    {"tabs": []},
                    {"tabId": "t2"},
                    {"result": {"likelyAuthenticated": True}},
                    RuntimeError("eval err"),
                ]):
                    self.assertEqual(ig_auth._ensure_tab()["tabId"], "t1")
                    self.assertEqual(ig_auth._ensure_tab()["tabId"], "t2")
                    self.assertTrue(ig_auth._login_state("t2")["likelyAuthenticated"])
                    self.assertEqual(ig_auth._login_state("t2"), {})

                with mock.patch.object(ig_auth, "_start_server", return_value=False):
                    self.assertFalse(ig_auth.start()["ok"])
                with (mock.patch.object(ig_auth, "_start_server", return_value=True),
                      mock.patch.object(ig_auth, "_ensure_tab", return_value=None)):
                    self.assertFalse(ig_auth.start()["ok"])
                with (mock.patch.object(ig_auth, "_start_server", return_value=True),
                      mock.patch.object(ig_auth, "_ensure_tab", return_value={"tabId": "t9"}),
                      mock.patch.object(ig_auth, "_login_state", side_effect=[{"likelyAuthenticated": False}, {"likelyAuthenticated": True}])):
                    self.assertEqual(ig_auth.start()["state"], "browser_open")
                    self.assertEqual(ig_auth.start()["state"], "connected")

                with (mock.patch.object(ig_auth, "_find_tab", return_value=None),
                      mock.patch.object(ig_auth, "_start_server", return_value=True),
                      mock.patch.object(ig_auth, "_ensure_tab", return_value={"tabId": "t9"}),
                      mock.patch.object(ig_auth, "_login_state", return_value={"likelyAuthenticated": True}),
                      mock.patch.object(ig_auth, "_health", return_value=False)):
                    self.assertTrue(ig_auth.browser_session_ready())

                with mock.patch.object(ig_auth, "_request", side_effect=RuntimeError("offline")):
                    self.assertEqual(ig_auth.disconnect()["state"], "disconnected")
                    self.assertFalse(ig_auth._state_path().exists())

                with mock.patch.object(ig_auth, "_find_tab", return_value=None):
                    self.assertEqual(ig_auth.status()["state"], "not_started")


class NexusBrowserControlTests(unittest.TestCase):
    def test_http_ownership_setup_start_stop_and_missing_node_guard(self):
        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/health":
                    body = json.dumps({"ok": True, "service": "eveos-nexus-browser"}).encode()
                    self.send_response(200)
                elif self.path == "/diagnostics":
                    body = json.dumps({"extensionConnected": True, "onlineTargets": 3}).encode()
                    self.send_response(200)
                else:
                    body = b"{}"
                    self.send_response(404)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        srv = socketserver.TCPServer(("127.0.0.1", 0), _Handler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            port = srv.server_address[1]
            with mock.patch.object(nexus_ctrl, "NEXUS_BROWSER_PORT", port):
                self.assertEqual(nexus_ctrl._health()["service"], "eveos-nexus-browser")
                self.assertIsNone(nexus_ctrl._http_json("/missing"))
                st = nexus_ctrl.get_status()
                self.assertEqual(st["state"], "running")
                self.assertTrue(st["extensionConnected"])
                self.assertEqual(st["onlineTargets"], 3)
        finally:
            srv.shutdown()
            srv.server_close()

        root_str = str(nexus_ctrl._tool_root().resolve())
        with (mock.patch.object(nexus_ctrl, "_read_pid", return_value=400),
              mock.patch.object(nexus_ctrl, "_process_command_line", side_effect=lambda p: (
                  "node scripts\\bridge-supervisor.js" if p == 400 else f"node {root_str}\\server.js"
              )),
              mock.patch.object(nexus_ctrl, "_listener_pids", return_value=[401]),
              mock.patch.object(nexus_ctrl, "_process_parent_pid", return_value=400)):
            self.assertEqual(nexus_ctrl._managed_pid(), 400)
            self.assertEqual(nexus_ctrl._owned_listener_pid(400), 401)

        with (mock.patch.object(nexus_ctrl, "_health", return_value=None),
              mock.patch.object(nexus_ctrl, "_managed_pid", return_value=None),
              mock.patch.object(nexus_ctrl, "_port_open", return_value=False),
              mock.patch.object(nexus_ctrl, "_node", return_value=None),
              mock.patch.object(nexus_ctrl, "_deps_ready", return_value=True),
              mock.patch.object(nexus_ctrl.subprocess, "Popen") as popen_mock):
            res = nexus_ctrl.start_server()
            self.assertFalse(res["ok"])
            self.assertFalse(res["nodeReady"])
            popen_mock.assert_not_called()

        with tempfile.TemporaryDirectory() as tmp:
            pid_file = Path(tmp) / "supervisor.pid"
            fake_proc = SimpleNamespace(pid=777, poll=lambda: None)
            with (mock.patch.object(nexus_ctrl, "_pid_path", return_value=pid_file),
                  mock.patch.object(nexus_ctrl, "_health", side_effect=[None, None, {"ok": True, "service": "eveos-nexus-browser"}, {"ok": True, "service": "eveos-nexus-browser"}, {"ok": True, "service": "eveos-nexus-browser"}]),
                  mock.patch.object(nexus_ctrl, "_managed_pid", return_value=None),
                  mock.patch.object(nexus_ctrl, "_port_open", return_value=False),
                  mock.patch.object(nexus_ctrl, "_node", return_value="node"),
                  mock.patch.object(nexus_ctrl, "_deps_ready", return_value=True),
                  mock.patch.object(nexus_ctrl, "_http_json", return_value={}),
                  mock.patch.object(nexus_ctrl.subprocess, "Popen", return_value=fake_proc),
                  mock.patch.object(nexus_ctrl.time, "sleep")):
                started = nexus_ctrl.start_server()
                self.assertEqual(started["message"], "Nexus Browser started.")
                self.assertTrue(pid_file.exists())

            with (mock.patch.object(nexus_ctrl, "_health", return_value={"ok": True, "service": "eveos-nexus-browser"}),
                  mock.patch.object(nexus_ctrl, "_managed_pid", return_value=None),
                  mock.patch.object(nexus_ctrl, "_http_json", return_value={})):
                ext = nexus_ctrl.stop_server()
                self.assertFalse(ext["ok"])
                self.assertEqual(ext["state"], "external")

            with (mock.patch.object(nexus_ctrl, "_pid_path", return_value=pid_file),
                  mock.patch.object(nexus_ctrl, "_health", side_effect=[{"ok": True}, None, None, None]),
                  mock.patch.object(nexus_ctrl, "_managed_pid", side_effect=[777, None]),
                  mock.patch.object(nexus_ctrl, "_port_open", return_value=False),
                  mock.patch.object(nexus_ctrl, "terminate_pid", return_value=True),
                  mock.patch.object(nexus_ctrl, "_process_command_line", return_value="")):
                stopped = nexus_ctrl.stop_server()
                self.assertEqual(stopped["message"], "Nexus Browser stopped.")
                self.assertFalse(pid_file.exists())

        with (mock.patch.object(nexus_ctrl, "_status", return_value={"ok": True, "running": False, "installed": True, "state": "stopped"}),
              mock.patch.object(nexus_ctrl, "_npm", return_value="npm"),
              mock.patch.object(nexus_ctrl.subprocess, "run", return_value=SimpleNamespace(returncode=1, stderr="npm err", stdout=""))):
            self.assertEqual(nexus_ctrl.setup_runtime()["state"], "error")
        with (mock.patch.object(nexus_ctrl, "_status", return_value={"ok": True, "running": False, "installed": True, "state": "stopped"}),
              mock.patch.object(nexus_ctrl, "_npm", return_value="npm"),
              mock.patch.object(nexus_ctrl.subprocess, "run", return_value=SimpleNamespace(returncode=0, stderr="", stdout="ok"))):
            self.assertTrue(nexus_ctrl.setup_runtime()["ok"])
        with (mock.patch.object(nexus_ctrl, "_status", return_value={"ok": True, "state": "stopped"}),
              mock.patch.object(os, "startfile", create=True) as sf):
            self.assertIn("opened", nexus_ctrl.open_extension_folder()["message"])
            sf.assert_called_once()
        self.assertIsNone(nexus_ctrl.restore_desired_state_async())


class WindowsOutputRoutingTests(unittest.TestCase):
    def test_resolve_output_and_owned_route_lifecycle_and_reapply_failure(self):
        pa = SimpleNamespace(query_devices=lambda idx: {
            1: {"name": "Speakers (High Definition Audio Device)", "max_output_channels": 2},
            2: {"name": "No Out", "max_output_channels": 0},
            3: {"name": "Short Name", "max_output_channels": 2},
            4: {"name": "Headphones (Realtek USB2.0 Audio", "max_output_channels": 2},
        }[idx])
        eps = [
            SimpleNamespace(id="ep-1", name="Speakers (High Definition Audio Device)"),
            SimpleNamespace(id="ep-2", name="Headphones (Realtek USB2.0 Audio Device)"),
        ]
        with self.assertRaises(ValueError):
            win_out.resolve_output("bad", pa, eps)
        with self.assertRaises(ValueError):
            win_out.resolve_output("sd:2", pa, eps)
        with self.assertRaises(ValueError):
            win_out.resolve_output("sd:3", pa, eps)
        self.assertEqual(win_out.resolve_output("sd:1", pa, eps).id, "ep-1")
        self.assertEqual(win_out.resolve_output("sd:4", pa, eps).id, "ep-2")
        with self.assertRaises(ValueError):
            win_out.resolve_output("sd:4", pa, eps + [SimpleNamespace(id="ep-3", name="Headphones (Realtek USB2.0 Audio Device 2)")])

        backend = _FakeWinBackend({100: "ep-orig", 101: "ep-orig"}, pids=[100, 101], fail_set={101})
        backend.resolved["sd:1"] = eps[0]
        backend.resolved["sd:2"] = eps[1]
        route = win_out.OwnedWindowsRoute(backend=backend)
        self.assertEqual(route.restore()["status"], "not-owned")
        with self.assertRaises(ValueError):
            route.apply(0, "sd:1")
        with self.assertRaises(RuntimeError):
            route.volume(0.5)

        applied = route.apply(100, "sd:1")
        self.assertEqual(applied["assignedPids"], [100])
        self.assertEqual(route.target, "ep-1")
        with self.assertRaises(RuntimeError):
            route.apply(200, "sd:1")

        # Regression: failed re-apply must NOT corrupt self.target to ep-2.
        backend.fail_set = {100, 101}
        with self.assertRaises(RuntimeError):
            route.apply(100, "sd:2")
        self.assertEqual(route.target, "ep-1")

        vol = route.volume(1.8)
        self.assertEqual(vol["gain"], 1.0)
        self.assertEqual(vol["status"], "applied")
        backend.fail_set.clear()
        restored = route.restore()
        self.assertEqual(restored["status"], "restored")
        self.assertEqual(backend.routes[100], "ep-orig")

        backend2 = _FakeWinBackend({10: "ep-1"}, pids=[10], vol_sessions=0)
        backend2.resolved["sd:1"] = eps[0]
        r2 = win_out.OwnedWindowsRoute(backend=backend2)
        r2.apply(10, "sd:1")
        self.assertEqual(r2.volume(0.25)["status"], "pending-session")
        self.assertEqual(r2.restore()["status"], "preexisting-route-kept")

        backend3 = _FakeWinBackend({10: "ep-orig"}, pids=[10])
        backend3.resolved["sd:1"] = eps[0]
        r3 = win_out.OwnedWindowsRoute(backend=backend3)
        r3.apply(10, "sd:1")
        backend3.routes[10] = "ep-manual"
        self.assertEqual(r3.restore()["status"], "manual-override-preserved")

        backend4 = _FakeWinBackend({10: "ep-orig"}, pids=[10], bad_readback={10})
        backend4.resolved["sd:1"] = eps[0]
        with self.assertRaises(RuntimeError):
            win_out.OwnedWindowsRoute(backend=backend4).apply(10, "sd:1")


if __name__ == "__main__":
    unittest.main()
