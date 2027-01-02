"""Wave 48 behavioral contracts for TLO chat streaming adapter and Piano PlaybackController."""
from __future__ import annotations

import http.server
import io
import json
import socketserver
import sys
import threading
import time
import unittest
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from server_modules import agent_management_store, tlo_chat

ROOT = Path(__file__).resolve().parents[1]
PIANO_ROOT = ROOT / "tools" / "Piano-Auto-Player"
if str(PIANO_ROOT) not in sys.path:
    sys.path.insert(0, str(PIANO_ROOT))

from app import playback as piano_playback  # noqa: E402
from app.playback_timing import PlaybackOptions  # noqa: E402
from app.state import RuntimeState  # noqa: E402


class _TloHandler:
    def __init__(self, body: bytes = b"", headers=None, client=("127.0.0.1", 50000)):
        self.headers = Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v
        if body and "Content-Length" not in self.headers:
            self.headers["Content-Length"] = str(len(body))
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.client_address = client
        self.status = None
        self.out_headers = {}
        self.close_connection = False

    def send_response(self, status):
        self.status = int(status)

    def send_header(self, k, v):
        self.out_headers[k] = v

    def end_headers(self):
        pass

    def json_body(self):
        return json.loads(self.wfile.getvalue().decode("utf-8"))


class TloChatWave48Tests(unittest.TestCase):
    def test_validation_prompt_policy_status_and_sse_streaming_regression(self):
        # _clean_text, _read_body, _history validation guards.
        with self.assertRaises(tlo_chat.TloChatError):
            tlo_chat._clean_text(123, "x", 10)
        with self.assertRaises(tlo_chat.TloChatError):
            tlo_chat._clean_text("   ", "x", 10, required=True)
        with self.assertRaises(tlo_chat.TloChatError):
            tlo_chat._clean_text("a" * 11, "x", 10)
        with self.assertRaises(tlo_chat.TloChatError):
            tlo_chat._read_body(_TloHandler(b""))
        h_big = _TloHandler(b"", headers={"Content-Length": str(tlo_chat.MAX_BODY_BYTES + 1)})
        with self.assertRaises(tlo_chat.TloChatError):
            tlo_chat._read_body(h_big)
        self.assertTrue(h_big.close_connection)
        with self.assertRaises(tlo_chat.TloChatError):
            tlo_chat._read_body(_TloHandler(b"[1,2]"))
        self.assertEqual(tlo_chat._history(None), [])
        with self.assertRaises(tlo_chat.TloChatError):
            tlo_chat._history([{"role": "system", "content": "nope"}])
        self.assertEqual(len(tlo_chat._history([{"role": "user", "content": "hi"}])), 1)

        # build_system_prompt + _model_policy.
        proj = {
            "agent": {"displayName": "TLO", "role": "Assistant", "identity": "Local",
                      "workingRules": ["Be brief"], "allowedTools": ["tool.a"],
                      "providerBinding": {"provider": "local-moe", "modelId": "m1"}},
            "scope": {"id": "default", "instructions": "Follow scope", "context": ["ctx1"], "allowedTools": ["tool.a", "tool.b"]},
        }
        prompt = tlo_chat.build_system_prompt(proj)
        self.assertIn("Be brief", prompt)
        self.assertIn("tool.b", prompt)
        harness = {"model_registry": [{"id": "m1"}, {"id": "m2"}], "settings": {"active_model_id": "m1"},
                   "runtime": {"ready": True, "reachable": True}}
        self.assertEqual(tlo_chat._model_policy(proj, harness)[0], "m1")
        with self.assertRaises(tlo_chat.TloChatError) as ctx_un:
            tlo_chat._model_policy({"agent": {"providerBinding": {"modelId": "bad"}}}, harness)
        self.assertEqual(ctx_un.exception.state, "model_untrusted")
        with self.assertRaises(tlo_chat.TloChatError) as ctx_mm:
            tlo_chat._model_policy({"agent": {"providerBinding": {"modelId": "m2"}}}, harness)
        self.assertEqual(ctx_mm.exception.state, "model_mismatch")

        # status_payload states: stopped, switching, offline, ready, interrupted.
        with (mock.patch.object(tlo_chat, "_projection", return_value=proj),
              mock.patch.object(tlo_chat.local_moe_control, "get_status", return_value={"running": False, "state": "stopped"})):
            self.assertEqual(tlo_chat.status_payload()["state"], "stopped")
        with (mock.patch.object(tlo_chat, "_projection", return_value=proj),
              mock.patch.object(tlo_chat.local_moe_control, "get_status", return_value={"running": True, "state": "running"}),
              mock.patch.object(tlo_chat, "_harness_json", side_effect=[
                  None,
                  {"model_switch": {"status": "switching"}},
                  {"runtime": {"ready": False, "reachable": False}},
                  harness,
              ])):
            self.assertEqual(tlo_chat.status_payload()["state"], "stream_interrupted")
            self.assertEqual(tlo_chat.status_payload()["state"], "model_switching")
            self.assertEqual(tlo_chat.status_payload()["state"], "runtime_offline")
            ready = tlo_chat.status_payload()
            self.assertTrue(ready["canChat"])
            self.assertEqual(ready["state"], "ready")

        # Active stream registration conflict + cancel_active.
        st = tlo_chat._register("req-active-1")
        st.connection = mock.Mock()
        with self.assertRaises(tlo_chat.TloChatError):
            tlo_chat._register("req-active-1")
        self.assertTrue(tlo_chat.cancel_active("req-active-1"))
        st.connection.close.assert_called_once()
        tlo_chat._ACTIVE.pop("req-active-1", None)
        self.assertFalse(tlo_chat.cancel_active("req-missing-1"))

        # Real ephemeral SSE upstream testing: DONE + trailing >64B comment (regression!), truncated stream, 409 error.
        mode = {"kind": "done_trailing"}

        class _MockHarness(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0") or 0)
                _ = self.rfile.read(length)
                if mode["kind"] == "err409":
                    body = json.dumps({"detail": {"message": "Model switching"}}).encode()
                    self.send_response(409)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                if mode["kind"] == "done_trailing":
                    self.wfile.write(b'data: {"delta":"hi"}\n\ndata: [DONE]\n\n')
                    self.wfile.flush()
                    # Trailing comment >64 bytes after [DONE] must NOT reset seen_done!
                    self.wfile.write(b":" + b"x" * 90 + b"\n\n")
                    self.wfile.flush()
                else:
                    self.wfile.write(b'data: {"delta":"partial"}\n\n')
                    self.wfile.flush()

            def log_message(self, *_a):
                pass

        srv = socketserver.TCPServer(("127.0.0.1", 0), _MockHarness)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            port = srv.server_address[1]
            req_body = json.dumps({"message": "hello", "scopeId": "default", "requestId": "req-stream-001"}).encode()
            with (mock.patch.object(tlo_chat, "HARNESS_PORT", port),
                  mock.patch.object(tlo_chat, "_projection", return_value=dict(proj)),
                  mock.patch.object(tlo_chat.local_moe_control, "get_status", return_value={"running": True, "state": "running"}),
                  mock.patch.object(tlo_chat, "_harness_json", return_value=harness),
                  mock.patch.object(tlo_chat.gemini_control, "request_can_control", return_value=True),
                  mock.patch.object(tlo_chat.tlo_backend_transport_route, "browser_owner_allowed", return_value=True)):
                h_ok = _TloHandler(req_body)
                self.assertTrue(tlo_chat.handle_post_request(h_ok, f"{tlo_chat.BASE_PATH}/chat/stream"))
                stream_out = h_ok.wfile.getvalue().decode("utf-8")
                self.assertIn("data: [DONE]", stream_out)
                self.assertNotIn("stream_interrupted", stream_out)

                mode["kind"] = "truncated"
                h_tr = _TloHandler(json.dumps({"message": "hi", "requestId": "req-stream-002"}).encode())
                self.assertTrue(tlo_chat.handle_post_request(h_tr, f"{tlo_chat.BASE_PATH}/chat/stream"))
                self.assertIn("stream_interrupted", h_tr.wfile.getvalue().decode("utf-8"))

                mode["kind"] = "err409"
                h_409 = _TloHandler(json.dumps({"message": "hi", "requestId": "req-stream-003"}).encode())
                self.assertTrue(tlo_chat.handle_post_request(h_409, f"{tlo_chat.BASE_PATH}/chat/stream"))
                self.assertEqual(h_409.status, 409)
                self.assertEqual(h_409.json_body()["state"], "model_switching")

                h_cancel = _TloHandler(json.dumps({"requestId": "req-stream-004"}).encode())
                self.assertTrue(tlo_chat.handle_post_request(h_cancel, f"{tlo_chat.BASE_PATH}/chat/cancel"))
                self.assertTrue(h_cancel.json_body()["ok"])

                h_get = _TloHandler()
                self.assertTrue(tlo_chat.handle_get_request(h_get, f"{tlo_chat.BASE_PATH}/status", {}))
                self.assertEqual(h_get.status, 200)
                self.assertFalse(tlo_chat.handle_get_request(_TloHandler(), "/api/other", {}))
                self.assertFalse(tlo_chat.handle_post_request(_TloHandler(), "/api/other"))
        finally:
            srv.shutdown()
            srv.server_close()

        # Forbidden + AgentStoreError error mapping.
        h_forb = _TloHandler()
        with mock.patch.object(tlo_chat.gemini_control, "request_can_control", return_value=False):
            self.assertTrue(tlo_chat.handle_get_request(h_forb, f"{tlo_chat.BASE_PATH}/status", {}))
            self.assertEqual(h_forb.status, 403)
        h_bad = _TloHandler()
        with (mock.patch.object(tlo_chat, "_authorize_tlo_ui", return_value=True),
              mock.patch.object(tlo_chat, "status_payload", side_effect=agent_management_store.AgentStoreError("bad prof"))):
            tlo_chat.handle_get_request(h_bad, f"{tlo_chat.BASE_PATH}/status", {})
            self.assertEqual(h_bad.status, 400)


class PianoPlaybackControllerTests(unittest.TestCase):
    def test_sheet_and_performance_playback_focus_guard_seek_pause_and_stop(self):
        state = RuntimeState()
        ctrl = piano_playback.PlaybackController(state)
        with self.assertRaises(ValueError):
            ctrl.start("   ", "Empty", PlaybackOptions(dry_run=True, countdown_seconds=0))
        with self.assertRaises(ValueError):
            ctrl.start_performance([], "Empty", PlaybackOptions(dry_run=True, countdown_seconds=0))
        self.assertEqual(ctrl.stop(), 0)
        self.assertFalse(ctrl.toggle_pause())
        self.assertEqual(ctrl.seek(2), 0)

        taps = []

        class _FakeKeyboard:
            def __init__(self, *_a):
                self.closed = False

            def tap_char(self, val, *_a, **_kw):
                taps.append(("char", val))

            def tap_chord(self, val, *_a, **_kw):
                taps.append(("chord", val))

            def tap_strokes(self, strokes, *_a, **_kw):
                taps.append(("strokes", len(strokes)))

            def close(self):
                self.closed = True

        class _FakeGuard:
            def __init__(self, target_hwnd, on_lost, on_regained):
                self.state = SimpleNamespace(name="ARMED")
                self.on_lost = on_lost
                self.on_regained = on_regained
                self.disarmed = False

            def arm(self):
                pass

            def pause_now(self):
                self.on_lost()

            def disarm(self):
                self.disarmed = True

        opts_fg = PlaybackOptions(
            dry_run=False, input_mode="foreground", target_window="Piano", target_hwnd=101,
            auto_focus=True, pause_on_focus_loss=True, countdown_seconds=0, interval_ms=5, note_hold_ms=2,
        )
        with (mock.patch.object(piano_playback, "IS_WINDOWS", True),
              mock.patch.object(piano_playback, "resolve_window", return_value=(101, "Piano")),
              mock.patch.object(piano_playback, "focus_window", return_value=(True, "Piano")),
              mock.patch.object(piano_playback, "is_foreground", return_value=True),
              mock.patch.object(piano_playback, "f7_is_down", return_value=False),
              mock.patch.object(piano_playback, "WindowsKeyboard", _FakeKeyboard),
              mock.patch.object(piano_playback, "TargetFocusGuard", _FakeGuard)):
            ctrl.start("a [sd] | f", "Sheet1", opts_fg)
            ctrl._thread.join(timeout=3.0)
            self.assertEqual(state.snapshot()["status"], "complete")
            self.assertIn(("char", "a"), taps)
            self.assertIn(("chord", "sd"), taps)

        # Virtual target performance playback with midi_notes, chord, single char, and seek.
        taps.clear()
        opts_vt = PlaybackOptions(
            dry_run=False, input_mode="virtual_target", target_window="Piano", target_hwnd=202,
            countdown_seconds=0, interval_ms=5, note_hold_ms=2,
        )
        perf_events = [
            {"at_ms": 0, "key": "a", "midi_notes": [60]},
            {"at_ms": 5, "key": "sd"},
            {"at_ms": 10, "key": "f"},
        ]
        with (mock.patch.object(piano_playback, "IS_WINDOWS", True),
              mock.patch.object(piano_playback, "resolve_window", return_value=(202, "Piano")),
              mock.patch.object(piano_playback, "f7_is_down", return_value=False),
              mock.patch.object(piano_playback, "VirtualTargetWindowsKeyboard", _FakeKeyboard)):
            ctrl.start_performance(perf_events, "Perf1", opts_vt)
            ctrl._thread.join(timeout=3.0)
            self.assertEqual(state.snapshot()["status"], "complete")
            self.assertTrue(any(k == "strokes" for k, _ in taps))
            self.assertIn(("chord", "sd"), taps)
            self.assertIn(("char", "f"), taps)

        # Focus pause/regain, manual pause toggle, seek request, and F7 emergency stop.
        ctrl._target_hwnd = 101
        ctrl._target_title = "Piano"
        ctrl._on_target_lost()
        self.assertTrue(ctrl._focus_paused.is_set())
        ctrl._on_target_regained()
        self.assertFalse(ctrl._focus_paused.is_set())
        with mock.patch.object(piano_playback, "f7_is_down", return_value=True):
            self.assertTrue(ctrl._should_stop())
        ctrl._reset_flags()


if __name__ == "__main__":
    unittest.main()
