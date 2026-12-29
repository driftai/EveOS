"""Behavioral contracts for GeminiResponseHandler (screen suppression, audio ownership, turn completion)."""
from __future__ import annotations

import importlib
import json
import sys
import time
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
INTERACTIONS_DIR = ROOT / "server" / "gemini-backend" / "interactions"


def _load_response_handler():
    # Ensure lightweight package stubs so relative imports resolve without external websockets server init.
    root_pkg = "gemini_resp_test_pkg"
    for name in list(sys.modules):
        if name == root_pkg or name.startswith(root_pkg + "."):
            sys.modules.pop(name, None)

    def make_pkg(name):
        mod = types.ModuleType(name)
        mod.__path__ = []
        sys.modules[name] = mod
        return mod

    make_pkg(root_pkg)
    make_pkg(f"{root_pkg}.main_server_files")
    make_pkg(f"{root_pkg}.main_server_files.chat_history")
    make_pkg(f"{root_pkg}.main_server_files.transcription")
    make_pkg(f"{root_pkg}.main_server_files.websocket_server")
    make_pkg(f"{root_pkg}.main_server_files.websocket_server.session_handler")
    make_pkg(f"{root_pkg}.main_server_files.response_processing")

    saved_history = []
    ch = types.ModuleType(f"{root_pkg}.main_server_files.chat_history.chat_history_handler")
    ch.save_chat_history = lambda text, is_user=False: saved_history.append((text, is_user))
    sys.modules[ch.__name__] = ch

    tn = types.ModuleType(f"{root_pkg}.main_server_files.transcription.transcription_normalizer")
    tn.normalize_transcript = lambda text: " ".join(text.split())
    sys.modules[tn.__name__] = tn

    nexus_state = {"owns_audio": False, "audio": [], "text": [], "tx": [], "done": []}
    nb = types.ModuleType(f"{root_pkg}.main_server_files.websocket_server.session_handler.nexus_workspace_bridge")
    nb.nexus_owns_audio = lambda cid: nexus_state["owns_audio"]
    nb.publish_audio = AsyncMock(side_effect=lambda cid, b: nexus_state["audio"].append((cid, b)))
    nb.publish_text = AsyncMock(side_effect=lambda cid, t: nexus_state["text"].append((cid, t)))
    nb.publish_transcription = AsyncMock(side_effect=lambda cid, t: nexus_state["tx"].append((cid, t)))
    nb.publish_turn_complete = AsyncMock(side_effect=lambda cid: nexus_state["done"].append(cid))
    sys.modules[nb.__name__] = nb

    if "websockets" not in sys.modules:
        sys.modules["websockets"] = types.ModuleType("websockets")

    src = (INTERACTIONS_DIR / "main_server_files" / "response_processing" / "response_handler.py").read_text(encoding="utf-8")
    mod_name = f"{root_pkg}.main_server_files.response_processing.response_handler"
    mod = types.ModuleType(mod_name)
    mod.__package__ = f"{root_pkg}.main_server_files.response_processing"
    mod.__file__ = str(INTERACTIONS_DIR / "main_server_files" / "response_processing" / "response_handler.py")
    sys.modules[mod_name] = mod
    exec(compile(src, mod.__file__, "exec"), mod.__dict__)
    return mod, saved_history, nexus_state


class FakeMonitor:
    def __init__(self, open_flag=True):
        self.open_flag = open_flag
        self.sent = []
        self.activity = 0
        self.screen_share_silent_response_pending = False
        self.screen_share_silent_response_started_at = 0

    def is_websocket_open(self):
        return self.open_flag

    async def safe_send(self, payload):
        self.sent.append(json.loads(payload))

    def record_activity(self):
        self.activity += 1


class FakeAudioProcessor:
    def __init__(self):
        self.audio_data = b""
        self.is_sequential = True
        self.processed = []
        self.resets = 0
        self.turn_transcript = "spoken reply"

    async def process_audio_data(self, data, is_seq):
        self.processed.append((data, is_seq))
        self.audio_data += data

    async def process_turn_complete(self, inline_mode, skip_transcription=False):
        return None if skip_transcription else self.turn_transcript

    def reset(self):
        self.audio_data = b""
        self.resets += 1


class GeminiResponseHandlerWave23Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mod, self.saved_history, self.nexus = _load_response_handler()

    async def test_screen_suppression_guard_and_midstream_protection(self):
        mon = FakeMonitor()
        ap = FakeAudioProcessor()
        h = self.mod.GeminiResponseHandler(mon, ap, connection_id="c1")

        # Pending silent screen share suppresses fresh turn parts and turn_complete
        mon.screen_share_silent_response_pending = True
        mon.screen_share_silent_response_started_at = time.time()
        await h.process_response_part(types.SimpleNamespace(text="ack", inline_data=None))
        await h.process_response_part(types.SimpleNamespace(text=None, inline_data=types.SimpleNamespace(data=b"\x01\x02")))
        self.assertEqual(h.screen_suppressed_parts, 2)
        self.assertEqual(mon.sent, [])
        self.assertIsNone(await h.process_transcription_response("ack"))
        self.assertIsNone(await h.handle_turn_complete())
        self.assertFalse(mon.screen_share_silent_response_pending)

        # NEVER suppress when audio_data is already mid-stream
        mon.screen_share_silent_response_pending = True
        mon.screen_share_silent_response_started_at = time.time()
        ap.audio_data = b"\x00\x01"
        self.assertFalse(h._screen_response_suppressed())

        # Expired (>20s) silent flag self-clears
        ap.audio_data = b""
        mon.screen_share_silent_response_started_at = time.time() - 25
        self.assertFalse(h._screen_response_suppressed())
        self.assertFalse(mon.screen_share_silent_response_pending)

    async def test_text_transcription_and_audio_ownership_paths(self):
        mon = FakeMonitor()
        ap = FakeAudioProcessor()
        h = self.mod.GeminiResponseHandler(mon, ap, inline_transcription_mode=True, session_role="interactive", connection_id="c2")

        # Text part publishes to Nexus, sends WS JSON, saves history
        await h.process_response_part(types.SimpleNamespace(text="hello", inline_data=None))
        self.assertEqual(self.nexus["text"], [("c2", "hello")])
        self.assertEqual(mon.sent[-1], {"text": "hello"})
        self.assertEqual(self.saved_history[-1], ("hello", False))

        # Transcription normalizes, publishes, sends, saves; empty returns None
        self.assertIsNone(await h.process_transcription_response("   "))
        out = await h.process_transcription_response("  hi   there  ")
        self.assertEqual(out, "hi there")
        self.assertEqual(self.nexus["tx"], [("c2", "hi there")])
        self.assertEqual(mon.sent[-1]["type"], "transcription")

        # Nexus-owned audio buffers locally without calling native process_audio_data
        self.nexus["owns_audio"] = True
        await h.process_response_part(types.SimpleNamespace(text=None, inline_data=types.SimpleNamespace(data=b"abcd")))
        self.assertEqual(ap.audio_data, b"abcd")
        self.assertEqual(ap.processed, [])
        self.assertEqual(self.nexus["audio"][-1], ("c2", b"abcd"))

        # Native-owned audio routes to process_audio_data and resets on overflow
        self.nexus["owns_audio"] = False
        with patch.object(self.mod, "MAX_AUDIO_BUFFER_SIZE", 5):
            await h.process_audio_response(b"1234")
        self.assertGreaterEqual(ap.resets, 1)
        self.assertEqual(ap.processed[-1], (b"1234", True))

        # Turn complete saves transcription, publishes nexus turn_complete, resets buffer
        tx = await h.handle_turn_complete()
        self.assertEqual(tx, "spoken reply")
        self.assertIn("c2", self.nexus["done"])
        self.assertEqual(ap.audio_data, b"")

    async def test_world_book_narration_and_silence_autocompletion(self):
        mon = FakeMonitor()
        ap = FakeAudioProcessor()
        h = self.mod.GeminiResponseHandler(mon, ap, session_role="world_book_narration", connection_id="wb1")

        await h.process_response_part(types.SimpleNamespace(text="chapter 1", inline_data=None))
        self.assertEqual(self.saved_history, [])
        await h.process_transcription_response("chapter 1")
        self.assertEqual(self.saved_history, [])

        ap.audio_data = b"\x00\x01\x02\x03"
        h.last_audio_time = time.time() - 20.0
        self.assertTrue(await h.check_audio_completion())
        self.assertEqual(mon.sent[-1], {"type": "turn_complete", "sessionRole": "world_book_narration"})
        self.assertEqual(ap.audio_data, b"")

        # Closed websocket skips part processing safely
        mon.open_flag = False
        await h.process_response_part(types.SimpleNamespace(text="ignored", inline_data=None))
        self.assertEqual(len(mon.sent), 3)


if __name__ == "__main__":
    unittest.main()
