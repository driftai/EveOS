"""Wave 53B behavioral contracts for Spotify edge queue and Gemini Live config/response parser."""
from __future__ import annotations

import asyncio
from contextlib import ExitStack
from datetime import timedelta
import json
import os
import sys
import threading
import time
import types
import unittest
from unittest import mock

import websockets
from websockets.frames import Close

from server_modules import audioflix_spotify_edge_queue as sq

GEMINI_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "server", "gemini-backend")
)
GEMINI_INTERACTIONS = os.path.join(GEMINI_ROOT, "interactions")
for p in (GEMINI_ROOT, GEMINI_INTERACTIONS):
    if p not in sys.path:
        sys.path.insert(0, p)

from interactions.main_server_files.api_configuration import gemini_config as gc
from interactions.main_server_files.response_processing.stream_handling import (
    response_parser as rp,
)


class SpotifyEdgeQueueContracts(unittest.TestCase):
    def _owner(self):
        events = []
        uri1 = "spotify:track:1111111111111111111111"
        uri2 = "spotify:track:2222222222222222222222"
        owner = types.SimpleNamespace(
            _lock=threading.RLock(),
            _running=True,
            _status="playing",
            _media_revision=3,
            _manual_pause_revision=0,
            _ended_revision=0,
            _failure_revision=0,
            _failure_terminal=False,
            _failure_kind="",
            _failure_reason="",
            _generation=1,
            _uri=uri1,
            _requested_device_id="sd:0",
            _record=lambda ev, **kw: events.append((ev, kw)),
            _stop_locked=lambda: {"ok": True, "stopped": True},
        )
        return owner, events, uri1, uri2

    def test_page_registration_commands_validation_terminal_and_advance(self):
        owner, _events, u1, u2 = self._owner()
        tok = "a" * 32
        self.assertFalse(sq.command(owner, "page-register", {"token": tok, "revision": "bad"})["ok"])
        self.assertFalse(sq.command(owner, "page-register", {"token": "short", "revision": 3, "spotifyUri": u1})["ok"])
        self.assertTrue(sq.command(owner, "page-register", {"token": tok, "revision": 3, "spotifyUri": u1})["pageOwnerConfirmed"])
        self.assertFalse(sq.command(owner, "page-stop-owned", {"token": "b" * 32})["ok"])
        self.assertTrue(sq.command(owner, "page-stop-owned", {"token": tok})["stopped"])
        self.assertFalse(sq.command(owner, "unknown-op", {})["ok"])
        self.assertEqual(sq.command(owner, "queue-disarm", {})["queueLease"]["state"], "disarmed")

        bad_payloads = [
            {"entries": ["not-dict", {}], "index": 0, "runId": 1, "expectedRevision": 3},
            {"entries": [{"spotifyUri": u1, "itemId": "", "gain": 0.5}, {"spotifyUri": u2, "itemId": "b", "gain": 0.5}], "index": 0, "runId": 1, "expectedRevision": 3},
            {"entries": [{"spotifyUri": u1, "itemId": "a", "gain": "NaN!"}, {"spotifyUri": u2, "itemId": "b", "gain": 0.5}], "index": 0, "runId": 1, "expectedRevision": 3},
            {"entries": [{"spotifyUri": u1, "itemId": "a", "gain": 2.0}, {"spotifyUri": u2, "itemId": "b", "gain": 0.5}], "index": 0, "runId": 1, "expectedRevision": 3},
            {"entries": [{"spotifyUri": u2, "itemId": "a", "gain": 0.5}, {"spotifyUri": u1, "itemId": "b", "gain": 0.5}], "index": 0, "runId": 1, "expectedRevision": 3},
        ]
        for payload in bad_payloads:
            self.assertFalse(sq.arm(owner, payload)["ok"])

        good = {
            "entries": [{"spotifyUri": u1, "itemId": "i1", "gain": 0.5}, {"spotifyUri": u2, "itemId": "i2", "gain": 0.8}],
            "index": 0, "runId": 1, "expectedRevision": 3, "loop": True,
        }
        armed = sq.command(owner, "queue-arm", good)
        self.assertFalse(sq.command(owner, "queue-disarm", {"leaseId": "wrong"})["ok"])
        self.assertFalse(sq.command(owner, "queue-stop-owned", {"leaseId": "wrong"})["ok"])

        owner._edge_queue_lease["began"] = time.monotonic() - sq.MAX_AGE_SECONDS - 10
        owner._ended_revision = 3
        self.assertFalse(sq.on_ended(owner, 3))
        self.assertIsNone(owner._edge_queue_lease)

        armed = sq.arm(owner, good)
        owner._failure_revision = 3
        owner._failure_terminal = True
        owner._failure_kind = "other-unknown"
        self.assertFalse(sq.on_terminal(owner, 3))
        owner._failure_kind = "provider-track-unavailable"
        owner._edge_queue_lease["consecutiveFailures"] = 1
        owner._edge_queue_lease["failures"] = [{"itemId": f"x{i}"} for i in range(sq.MAX_ENTRIES + 2)]
        self.assertTrue(sq.on_terminal(owner, 3))
        self.assertEqual(owner._edge_queue_lease["state"], "finished")

        from server_modules import audioflix_spotify_edge_session as ses
        armed = sq.arm(owner, good)
        lid = armed["queueLease"]["leaseId"]
        owner._edge_queue_lease["index"] = 1
        owner._ended_revision = 3
        with mock.patch.object(sq.time, "sleep"):
            with mock.patch.object(ses, "switch_track", side_effect=RuntimeError("net")):
                sq._advance(owner, lid, 1, 3, False)
            self.assertEqual(owner._edge_queue_lease["state"], "uncertain")

            armed = sq.arm(owner, good)
            lid = armed["queueLease"]["leaseId"]
            owner._edge_queue_lease["index"] = 1
            with mock.patch.object(ses, "switch_track", return_value={"ok": False}):
                sq._advance(owner, lid, 1, 3, False)
            self.assertEqual(owner._edge_queue_lease["state"], "uncertain")

            armed = sq.arm(owner, good)
            self.assertTrue(sq.command(owner, "queue-disarm", {"leaseId": armed["queueLease"]["leaseId"]})["ok"])
            armed = sq.arm(owner, good)
            self.assertTrue(sq.command(owner, "queue-stop-owned", {"leaseId": armed["queueLease"]["leaseId"]})["stopped"])


class GeminiConfigAndParserContracts(unittest.TestCase):
    def test_gemini_config_timeouts_monitor_ipv4_client_and_session_config(self):
        self.assertEqual(gc.TimeoutConfig.get_response_timeout(0), gc.TimeoutConfig.RESPONSE_TIMEOUT)
        self.assertEqual(gc.TimeoutConfig.get_response_timeout(1), gc.TimeoutConfig.RESPONSE_TIMEOUT_EXTENDED)
        self.assertEqual(gc.TimeoutConfig.get_response_timeout(5), gc.TimeoutConfig.RESPONSE_TIMEOUT_EXTENDED)

        mon = gc.APIUsageMonitor()
        mon.increment_request()
        mon.increment_request()
        mon.increment_error()
        mon.increment_deadline_error()
        stats = mon.get_stats()
        self.assertEqual((stats["requests"], stats["errors"], stats["deadline_errors"]), (2, 1, 1))
        self.assertEqual(stats["error_rate"], 0.5)

        def conn_with_proxy(url, proxy="sys", **kw):
            return (url, proxy, kw)

        kw = {}
        with mock.patch.object(os, "environ", os.environ | {"EVEOS_GEMINI_DIRECT_EGRESS": "1"}):
            gc._disable_automatic_websocket_proxy(conn_with_proxy, kw)
        self.assertIsNone(kw["proxy"])
        kw2 = {}
        with mock.patch.object(os, "environ", os.environ | {"EVEOS_GEMINI_DIRECT_EGRESS": "0"}):
            gc._disable_automatic_websocket_proxy(conn_with_proxy, kw2)
        self.assertNotIn("proxy", kw2)
        gc._disable_automatic_websocket_proxy(123, {})

        orig_flag = gc._LIVE_IPV4_PATCHED
        try:
            gc._LIVE_IPV4_PATCHED = False
            live_calls, music_calls = [], []
            fake_live = types.SimpleNamespace(ws_connect=lambda *a, **k: live_calls.append(k))
            fake_music = types.SimpleNamespace(connect=lambda *a, **k: music_calls.append(k))
            with (
                mock.patch.dict(sys.modules, {"google.genai.live": fake_live, "google.genai.live_music": fake_music}),
                mock.patch.object(gc.genai, "live", fake_live, create=True),
                mock.patch.object(gc.genai, "live_music", fake_music, create=True),
            ):
                self.assertTrue(gc.install_live_websocket_ipv4_patch())
                fake_live.ws_connect("wss://x")
                fake_music.connect("wss://y")
            self.assertEqual(live_calls[0]["family"], gc.socket.AF_INET)
            self.assertEqual(music_calls[0]["family"], gc.socket.AF_INET)
        finally:
            gc._LIVE_IPV4_PATCHED = orig_flag

        with self.assertRaises(ValueError):
            gc.configure_gemini_api("   ")
        gc.configure_gemini_api("fake-key-ok")

        with (
            mock.patch.object(gc, "install_live_websocket_ipv4_patch"),
            mock.patch.object(gc.genai, "Client", side_effect=RuntimeError("bad key")),
        ):
            with self.assertRaises(RuntimeError):
                gc.create_gemini_client("bad")

        cfg = gc.create_gemini_config(
            voice_name="Puck",
            context="System ctx",
            generation_config={"temperature": 0.4, "topK": 8, "topP": 0.8, "maxOutputTokens": 512, "top_k": 4, "top_p": 0.7, "max_output_tokens": 256},
            enable_input_transcription=True,
            enable_output_transcription=True,
            session_resumption_handle="h-1",
        )
        self.assertEqual((cfg["temperature"], cfg["top_k"], cfg["top_p"], cfg["max_output_tokens"]), (0.4, 4, 0.7, 256))
        self.assertIn("system_instruction", cfg)
        self.assertEqual(cfg["session_resumption"].handle, "h-1")

    def test_response_parser_merge_and_full_stream_lifecycle(self):
        self.assertEqual(rp._merge_transcript("hello", ""), "hello")
        self.assertEqual(rp._merge_transcript("hello", "hello world"), "hello world")
        self.assertEqual(rp._merge_transcript("hello world", "world"), "hello world")
        self.assertEqual(rp._merge_transcript("hello", "there"), "hello there")

        async def run_all():
            sent = []
            mon = types.SimpleNamespace(
                is_websocket_open=lambda: True,
                safe_send=mock.AsyncMock(side_effect=lambda msg: sent.append(json.loads(msg))),
                model_name="gemini-live",
                session_resumption_handle="",
                planned_session_rotation=False,
            )
            handler = types.SimpleNamespace(
                audio_processor=types.SimpleNamespace(reset=mock.MagicMock(side_effect=RuntimeError("reset-fail"))),
                last_audio_time=1.0,
                session_role="interactive",
                process_transcription_response=mock.AsyncMock(),
                handle_turn_complete=mock.AsyncMock(),
                process_response_part=mock.AsyncMock(),
                check_audio_completion=mock.AsyncMock(return_value=False),
            )

            async def stream_items(items):
                for it in items:
                    yield it

            responses = [
                types.SimpleNamespace(
                    session_resumption_update=types.SimpleNamespace(new_handle="h2", resumable=True, last_consumed_client_message_index=4),
                    go_away=types.SimpleNamespace(time_left=timedelta(seconds=30)),
                    usage_metadata=types.SimpleNamespace(prompt_token_count=10, response_token_count=5),
                    server_content=None,
                ),
                types.SimpleNamespace(
                    session_resumption_update=types.SimpleNamespace(new_handle="", resumable=False),
                    server_content=types.SimpleNamespace(interrupted=True),
                ),
                types.SimpleNamespace(server_content=types.SimpleNamespace(model_turn=types.SimpleNamespace(parts=[]))),
                types.SimpleNamespace(server_content=types.SimpleNamespace(output_transcription=types.SimpleNamespace(text="Done"), model_turn=None)),
                types.SimpleNamespace(server_content=types.SimpleNamespace(model_turn=types.SimpleNamespace(parts=["p1"], final=True))),
            ]
            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(rp, "forward_provider_tool_messages", new=mock.AsyncMock()))
                stack.enter_context(mock.patch.object(rp, "publish_nexus_interrupted", new=mock.AsyncMock(side_effect=RuntimeError("nexus-down"))))
                rot = await rp._receive_responses(types.SimpleNamespace(receive=lambda: stream_items(responses)), handler, mon, "c1")
                self.assertEqual(rot, "rotate")
                handler.process_transcription_response.assert_awaited_with("Done")
                self.assertTrue(any(m.get("type") == "gemini_interrupted" for m in sent))

                mon.planned_session_rotation = False
                res_fin = [types.SimpleNamespace(server_content=types.SimpleNamespace(model_turn=types.SimpleNamespace(parts=[], finished=True)))]
                self.assertIsNone(await rp._receive_responses(types.SimpleNamespace(receive=lambda: stream_items(res_fin)), handler, mon, "c2"))

                mon.is_websocket_open = lambda: False
                self.assertIsNone(await rp._receive_responses(types.SimpleNamespace(receive=lambda: stream_items([types.SimpleNamespace()])), handler, mon, "c3"))

                mon.is_websocket_open = lambda: True

                async def raise_stream(exc):
                    if False:
                        yield None
                    raise exc

                await rp._receive_responses(types.SimpleNamespace(receive=lambda: raise_stream(websockets.exceptions.ConnectionClosedOK(Close(1000, "ok"), None))), handler, mon, "c4")
                with self.assertRaisesRegex(Exception, "Deadline expired error"):
                    await rp._receive_responses(types.SimpleNamespace(receive=lambda: raise_stream(websockets.exceptions.ConnectionClosedError(Close(1011, "boom"), None))), handler, mon, "c5")
                with self.assertRaises(websockets.exceptions.ConnectionClosedError):
                    await rp._receive_responses(types.SimpleNamespace(receive=lambda: raise_stream(websockets.exceptions.ConnectionClosedError(Close(1006, "drop"), None))), handler, mon, "c6")
                with self.assertRaises(asyncio.CancelledError):
                    await rp._receive_responses(types.SimpleNamespace(receive=lambda: raise_stream(asyncio.CancelledError())), handler, mon, "c7")
                with self.assertRaisesRegex(RuntimeError, "fatal"):
                    await rp._receive_responses(types.SimpleNamespace(receive=lambda: raise_stream(RuntimeError("fatal"))), handler, mon, "c8")
                self.assertTrue(any(m.get("is_error") for m in sent))

        asyncio.run(run_all())


if __name__ == "__main__":
    unittest.main()
