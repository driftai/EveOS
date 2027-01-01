"""Behavioral contracts for Piano bridges, Gemini command/nexus session handlers, audioflix_bridge, and agent_governor."""
from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_py(name: str, rel: str):
    path = ROOT / rel
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class _FakeHandler:
    def __init__(self, body=None, headers=None, client_ip="127.0.0.1", port=8765):
        raw = json.dumps(body).encode("utf-8") if body is not None else b""
        self.client_address = (client_ip, 50000)
        self.headers = {"Content-Length": str(len(raw)), **(headers or {})}
        self.rfile = io.BytesIO(raw)
        self.wfile = io.BytesIO()
        self.server = SimpleNamespace(server_address=("127.0.0.1", port))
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


class PianoGeminiBridgeGovernorContracts(unittest.TestCase):
    def test_transkun_bridge_and_ddgs_helper(self):
        tk = _load_py("w33_transkun", "tools/Piano-Auto-Player/app/transkun_bridge.py")
        written = []
        class _FakeArr(list):
            def __truediv__(self, s): return _FakeArr([x / s for x in self])
            def reshape(self, _a, _b): return self

        fake_np = types.SimpleNamespace(
            float32=float,
            array=lambda xs: _FakeArr(xs),
            asarray=lambda xs, dtype=None: _FakeArr(xs),
        )
        fake_audio = SimpleNamespace(get_array_of_samples=lambda: [0, 32767], channels=1, sample_width=2, frame_rate=44100)
        fake_pydub = types.SimpleNamespace(AudioSegment=SimpleNamespace(from_file=lambda p: fake_audio))

        class _FakeModel:
            fs = 48000
            def __init__(self, conf=None): self.conf = conf
            def to(self, dev): return self
            def load_state_dict(self, st, strict=False): self.st = st
            def eval(self): return self
            def transcribe(self, tensor, discardSecondHalf=False): return [{"pitch": 60}]

        fake_tk = types.ModuleType("transkun")
        fake_tk.__file__ = str(ROOT / "fake_transkun" / "__init__.py")
        fake_tk_data = types.ModuleType("transkun.Data")
        fake_tk_data.writeMidi = lambda notes: SimpleNamespace(write=lambda p: written.append((p, notes)))
        fake_mc = types.SimpleNamespace(parseFromFile=lambda p: {"Model": SimpleNamespace(module=SimpleNamespace(TransKun=_FakeModel), config={})})
        fake_torch = types.SimpleNamespace(
            load=lambda p, map_location="cpu", weights_only=False: {"best_state_dict": {}},
            set_grad_enabled=lambda b: None,
            from_numpy=lambda arr: SimpleNamespace(to=lambda d: arr),
        )
        fake_soxr = types.SimpleNamespace(resample=lambda a, s1, s2: a)
        stubs = {
            "numpy": fake_np, "pydub": fake_pydub, "transkun": fake_tk, "transkun.Data": fake_tk_data,
            "moduleconf": fake_mc, "torch": fake_torch, "soxr": fake_soxr,
        }
        with patch.dict(sys.modules, stubs), tempfile.TemporaryDirectory(prefix="w33-tk-") as tmp:
            out_mid = Path(tmp) / "out.mid"
            buf = io.StringIO()
            with patch.object(sys, "argv", ["transkun_bridge.py", "--probe", "--device", "cpu"]), redirect_stdout(buf):
                tk.main()
            self.assertIn("Transkun model ready", buf.getvalue())
            with patch.object(sys, "argv", ["transkun_bridge.py", str(Path(tmp) / "in.wav"), str(out_mid)]):
                tk.main()
            self.assertEqual(len(written), 1)

        ddg = _load_py("w33_ddgs", "tools/Piano-Auto-Player/app/ddgs_helper.py")
        html_doc = (
            '<div class="result__body"><a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fmidi.test%2Fsong">Song &amp; Score</a>'
            '<a class="result__snippet">Piano <b>MIDI</b> snippet</a></div>'
        ).encode("utf-8")

        class _Resp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return html_doc

        with patch.object(ddg.urllib.request, "urlopen", return_value=_Resp()):
            rows = ddg.search_ddg_direct("chopins nocturne", max_results=5)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["href"], "https://midi.test/song")
            self.assertEqual(rows[0]["title"], "Song & Score")
            buf = io.StringIO()
            with patch.object(sys, "argv", ["ddgs_helper.py"]), redirect_stdout(buf):
                self.assertEqual(ddg.main(), 0)
            self.assertEqual(buf.getvalue().strip(), "[]")
            buf2 = io.StringIO()
            with patch.dict(sys.modules, {"ddgs": None}), patch.object(sys, "argv", ["ddgs_helper.py", "bach", "midi"]), redirect_stdout(buf2):
                self.assertEqual(ddg.main(), 0)
            self.assertIn("midi.test", buf2.getvalue())

    def test_gemini_command_handler_and_nexus_chat_session(self):
        # Load command_handler via package-like sys.modules stubs
        pkg_root = "w33_gemini_pkg"
        chat_hist = types.ModuleType(f"{pkg_root}.chat_history.chat_history_handler")
        chat_hist.clear_chat_history = MagicMock()
        chat_hist.load_chat_history = MagicMock(return_value=[{"role": "user", "text": "hi"}])
        voice_cfg = types.ModuleType(f"{pkg_root}.voice_configuration.voice_config_handler")
        voice_cfg.change_voice_settings = AsyncMock()
        bridge_mod = types.ModuleType(f"{pkg_root}.websocket_server.session_handler.nexus_workspace_bridge")
        bridge_mod.workspace_snapshot = lambda: {"connected": True}

        async def _fake_stream(text, req_id, timeout_seconds=10, workspace_connection_id=None):
            if text == "fail":
                raise RuntimeError("bridge boom")
            for ev in (
                {"type": "bound", "workspace": {"id": "w1"}},
                {"type": "text", "text": "hello"},
                {"type": "transcription", "text": "spoken"},
                {"type": "audio", "audio": b"\x01\x02", "sampleRate": 24000, "channels": 1},
                {"type": "interrupted", "reason": "barge"},
                {"type": "turn_complete"},
            ):
                yield ev

        bridge_mod.stream_workspace_turn = _fake_stream
        ws_mod = types.ModuleType("websockets")
        ws_exc = types.ModuleType("websockets.exceptions")
        ws_exc.ConnectionClosed = type("ConnectionClosed", (Exception,), {})
        ws_mod.exceptions = ws_exc

        mod_stubs = {
            pkg_root: types.ModuleType(pkg_root),
            f"{pkg_root}.chat_history": types.ModuleType(f"{pkg_root}.chat_history"),
            f"{pkg_root}.chat_history.chat_history_handler": chat_hist,
            f"{pkg_root}.voice_configuration": types.ModuleType(f"{pkg_root}.voice_configuration"),
            f"{pkg_root}.voice_configuration.voice_config_handler": voice_cfg,
            f"{pkg_root}.command_processing": types.ModuleType(f"{pkg_root}.command_processing"),
            f"{pkg_root}.websocket_server": types.ModuleType(f"{pkg_root}.websocket_server"),
            f"{pkg_root}.websocket_server.session_handler": types.ModuleType(f"{pkg_root}.websocket_server.session_handler"),
            f"{pkg_root}.websocket_server.session_handler.nexus_workspace_bridge": bridge_mod,
            "websockets": ws_mod,
            "websockets.exceptions": ws_exc,
        }
        with patch.dict(sys.modules, mod_stubs):
            ch_path = ROOT / "server/gemini-backend/interactions/main_server_files/command_processing/command_handler.py"
            ch_spec = importlib.util.spec_from_file_location(f"{pkg_root}.command_processing.command_handler", ch_path)
            ch = importlib.util.module_from_spec(ch_spec)
            assert ch_spec and ch_spec.loader
            ch_spec.loader.exec_module(ch)

            ns_path = ROOT / "server/gemini-backend/interactions/main_server_files/websocket_server/session_handler/nexus_chat_session.py"
            ns_spec = importlib.util.spec_from_file_location(f"{pkg_root}.websocket_server.session_handler.nexus_chat_session", ns_path)
            ns = importlib.util.module_from_spec(ns_spec)
            assert ns_spec and ns_spec.loader
            ns_spec.loader.exec_module(ns)

            sent = []
            mon = SimpleNamespace(safe_send=AsyncMock(side_effect=lambda msg: sent.append(json.loads(msg))))
            ap = SimpleNamespace(is_sequential=False)

            async def _run():
                self.assertTrue(await ch.process_command({"command": "set_sequential", "sequentialAudioPlay": True}, mon, ap, "c1"))
                self.assertTrue(ap.is_sequential)
                self.assertTrue(await ch.process_command({"command": "clear_history"}, mon, ap, "c1"))
                self.assertTrue(await ch.process_command({"command": "change_voice", "voice_name": "Aoede"}, mon, ap, "c1"))
                self.assertTrue(await ch.process_command({"command": "get_history"}, mon, ap, "c1"))
                self.assertTrue(await ch.process_command({"command": "set_cleanup_interval", "interval": 30}, mon, ap, "c1"))
                self.assertFalse(await ch.process_command({"command": "unknown"}, mon, ap, "c1"))
                voice_cfg.change_voice_settings.side_effect = RuntimeError("bad voice")
                self.assertTrue(await ch.handle_voice_change({"voice_name": "Bad"}, mon))
                chat_hist.load_chat_history.side_effect = RuntimeError("io fail")
                self.assertTrue(await ch.handle_get_history(mon))

                class _FakeWs:
                    def __init__(self, msgs): self._msgs = list(msgs)
                    def __aiter__(self): return self
                    async def __anext__(self):
                        if not self._msgs: raise StopAsyncIteration
                        item = self._msgs.pop(0)
                        if isinstance(item, Exception): raise item
                        return item

                ws_msgs = [
                    "{bad-json",
                    json.dumps({"type": "ping"}),
                    json.dumps({"type": "other", "requestId": "r0"}),
                    json.dumps({"type": "nexus_workspace_request", "requestId": "", "text": ""}),
                    json.dumps({"type": "nexus_workspace_request", "requestId": "r1", "text": "hello", "timeoutMs": 5000, "workspace": {"connectionId": "wc1"}, "correlation": {"roomId": "rm1"}}),
                    json.dumps({"type": "nexus_workspace_request", "requestId": "r2", "text": "fail", "timeoutMs": "bad"}),
                    ws_exc.ConnectionClosed(),
                ]
                await ns.execute_nexus_chat_session(_FakeWs(ws_msgs), None, mon, ap, "c1")

            asyncio.run(_run())
            types_seen = {m.get("type") for m in sent}
            for want in ("session_ready", "application_pong", "nexus_workspace_bound", "nexus_workspace_text",
                         "nexus_workspace_transcription", "nexus_workspace_audio", "nexus_workspace_interrupted",
                         "nexus_workspace_turn_complete", "nexus_workspace_error"):
                self.assertIn(want, types_seen)

    def test_audioflix_bridge_http_routes_and_auth(self):
        from server_modules import audioflix_bridge as br

        # _can_control and _can_start_provider_capture
        self.assertTrue(br._can_control(_FakeHandler(headers={"Origin": "http://127.0.0.1:8765"})))
        self.assertTrue(br._can_control(_FakeHandler(headers={"Origin": "chrome-extension://abc"})))
        self.assertFalse(br._can_control(_FakeHandler(client_ip="10.0.0.5")))
        self.assertTrue(br._can_start_provider_capture(_FakeHandler(headers={
            "Content-Type": "application/json", "X-EveOS-Provider-Capture": "v1",
            "Origin": "http://127.0.0.1:8765", "Host": "127.0.0.1:8765", "Sec-Fetch-Site": "same-origin",
        })))
        self.assertFalse(br._can_start_provider_capture(_FakeHandler(headers={"Content-Type": "text/plain"})))
        self.assertTrue(br._can_cli_control(_FakeHandler()))
        self.assertFalse(br._can_cli_control(_FakeHandler(headers={"Origin": "http://127.0.0.1:8765"})))

        with patch("server_modules.audioflix_spotify_http.handle_get_request", return_value=False), \
             patch("server_modules.audioflix_spotify_http.handle_post_request", return_value=False), \
             patch("server_modules.audioflix_spotify_edge_http.handle_get_request", return_value=False), \
             patch("server_modules.audioflix_spotify_edge_http.handle_post_request", return_value=False), \
             patch.object(br, "list_devices", return_value={"ok": True, "devices": [{"id": 1}]}), \
             patch.object(br, "get_voice_debug", return_value=[]), \
             patch.object(br, "warm", return_value={"ok": True}), \
             patch.object(br, "stop_stream", return_value={"ok": True}), \
             patch("server_modules.audioflix_hotkeys.status", return_value={"ok": True}), \
             patch("server_modules.audioflix_spotify_presentation.status", return_value={"ok": True}), \
             patch("server_modules.audioflix_spotify.normalize_playlist_input", return_value={"ok": True, "url": "https://open.spotify.com/playlist/abc"}), \
             patch("server_modules.audioflix_spotify_browser.status", return_value={"helperReachable": True}), \
             patch("server_modules.audioflix_spotify_browser.list_playlist", return_value={"ok": True, "tracks": []}), \
             patch("server_modules.audioflix_spotify_browser.qualify_volume", return_value={"ok": True}):
            for p in ("/api/audioflix/status", "/api/audioflix/devices", "/api/audioflix/voice-debug",
                      "/api/audioflix/hotkeys/status", "/api/audioflix/spotify-browser/status", "/api/audioflix/spotify-playlist"):
                h = _FakeHandler(headers={"Origin": "chrome-extension://ext1"})
                self.assertTrue(br.handle_get_request(h, p, {"url": ["https://open.spotify.com/playlist/abc"]}))
                self.assertEqual(h.status, HTTPStatus.OK)
            self.assertFalse(br.handle_get_request(_FakeHandler(), "/api/other", {}))

            h_cap = _FakeHandler(body={"x": 1}, headers={"Origin": "http://127.0.0.1:8765"})
            self.assertTrue(br.handle_post_request(h_cap, "/api/audioflix/provider-capture/start"))
            self.assertEqual(h_cap.status, HTTPStatus.FORBIDDEN)

            h_qv = _FakeHandler(body={"volume": 0.5})
            self.assertTrue(br.handle_post_request(h_qv, "/api/audioflix/spotify-browser/qualify-volume"))
            self.assertEqual(h_qv.status, HTTPStatus.OK)

            h_warm = _FakeHandler(body={})
            self.assertTrue(br.handle_post_request(h_warm, "/api/audioflix/warm"))
            self.assertEqual(h_warm.status, HTTPStatus.OK)

            h_forb = _FakeHandler(body={}, client_ip="192.168.1.9")
            self.assertTrue(br.handle_post_request(h_forb, "/api/audioflix/warm"))
            self.assertEqual(h_forb.status, HTTPStatus.FORBIDDEN)

    def test_agent_governor_plan_status_gates_and_publish_checks(self):
        qual_dir = str(ROOT / "tools" / "qualification")
        if qual_dir not in sys.path:
            sys.path.insert(0, qual_dir)
        import agent_governor as ag

        with tempfile.TemporaryDirectory(prefix="w33-gov-") as tmp:
            repo = Path(tmp).resolve()
            run_dir = repo / "data" / "runtime" / "smoke-results" / "agent-governor" / "run1"
            run_dir.mkdir(parents=True)
            (repo / "tools" / "hooks").mkdir(parents=True)
            (repo / "tools" / "hooks" / "pre-push").write_text("#!/bin/sh\n", encoding="utf-8")
            (repo / "a.txt").write_text("hello", encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(ag.main(["plan", "--repo", str(repo), "--run-dir", str(run_dir)]), 0)
            self.assertIn("modelPolicy", buf.getvalue())

            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                self.assertEqual(ag.main(["status", "--repo", str(repo), "--run-dir", str(run_dir)]), 0)
            self.assertIn("NO_RECEIPT", buf2.getvalue())

            receipt = {"schema": "eveos.agent-governor.v1", "state": "PREFLIGHT"}
            ag.event(run_dir, receipt, "QUALIFYING")
            self.assertEqual(json.loads((run_dir / "receipt.json").read_text(encoding="utf-8"))["state"], "QUALIFYING")
            self.assertEqual(ag.observed_codex_identity(run_dir / "missing.log"), {"model": None, "effort": None})
            (run_dir / "codex-run.log").write_text("model: gpt-5.3\nreasoning effort: medium\n", encoding="utf-8")
            self.assertEqual(ag.observed_codex_identity(run_dir / "codex-run.log"), {"model": "gpt-5.3", "effort": "medium"})

            with patch.object(ag, "command", return_value=SimpleNamespace(returncode=0, stdout="", stderr="")):
                self.assertTrue(ag.run_gates(repo, run_dir, receipt))
                self.assertEqual(receipt["state"], "QUALIFIED")
            with patch.object(ag, "command", return_value=SimpleNamespace(returncode=1, stdout="", stderr="")):
                self.assertFalse(ag.run_gates(repo, run_dir, receipt))
                self.assertEqual(receipt["state"], "QUALIFICATION_FAILED")

            hashes = ag.hash_files(repo, ["a.txt"])
            ag.verify_preserved(repo, ["a.txt"], hashes)
            with self.assertRaises(RuntimeError):
                ag.verify_preserved(repo, ["a.txt"], {"a.txt": "bad"})
            with patch.object(ag, "git", side_effect=[" M a.txt"]):
                self.assertEqual(ag.allowable_files(repo, ["a.txt"]), ["a.txt"])


if __name__ == "__main__":
    unittest.main()
