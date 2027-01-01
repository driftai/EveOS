import ctypes
import json
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PIANO_ROOT = REPO_ROOT / "tools" / "Piano-Auto-Player"
if str(PIANO_ROOT) not in sys.path:
    sys.path.insert(0, str(PIANO_ROOT))

from app import keyboard_win as kw
from app import virtual_target as vt
from app.providers import onlinesequencer as os_prov


class FakeUser32:
    def __init__(self):
        self.sent = []
        self.posted = []
        self.attached = []
        self.focus_calls = []
        self.kbd_states = []
        self.post_ok = True
        self.async_f7 = 0x8000

    def MapVirtualKeyW(self, vk, _mode):
        return (int(vk) & 0x7F) + 1

    def VkKeyScanW(self, ch):
        code = ord(ch)
        if ch.isupper() or ch in "!@$%^*(":
            return (1 << 8) | (ord("A") if ch.isupper() else ord("1"))
        if ch == "\x00":
            return -1
        if ch == "\x01":
            return (2 << 8) | ord("A")
        return code & 0xFF

    def SendInput(self, count, inputs, _size):
        for i in range(count):
            ki = inputs[i].ki
            self.sent.append((int(ki.wScan), bool(ki.dwFlags & kw.KEYEVENTF_KEYUP)))
        return count

    def IsWindow(self, hwnd):
        return bool(int(hwnd) if not hasattr(hwnd, "value") else int(hwnd.value or 0))

    def PostMessageW(self, hwnd, msg, wp, lp):
        if not self.post_ok:
            return 0
        h = int(hwnd.value if hasattr(hwnd, "value") else hwnd)
        w = int(wp.value if hasattr(wp, "value") else wp)
        l = int(lp.value if hasattr(lp, "value") else lp)
        self.posted.append((h, int(msg), w, l))
        return 1

    def GetForegroundWindow(self):
        return 777

    def GetWindowThreadProcessId(self, _hwnd, _ptr):
        return 888

    def AttachThreadInput(self, cur, tgt, flag):
        self.attached.append((int(cur), int(tgt), bool(flag)))
        return 1

    def SetFocus(self, hwnd):
        self.focus_calls.append(int(hwnd.value if hasattr(hwnd, "value") else hwnd))
        return hwnd

    def GetKeyboardState(self, _state):
        return 1

    def SetKeyboardState(self, state):
        self.kbd_states.append(int(state[kw.VK_SHIFT]))
        return 1

    def GetAsyncKeyState(self, _vk):
        return self.async_f7


class TestPianoKeyboardVirtualAndOnlineSequencerWave27(unittest.TestCase):
    def test_windows_and_background_keyboards_with_mock_user32(self):
        self.assertTrue(kw.char_needs_shift("A"))
        self.assertFalse(kw.char_needs_shift("a"))
        self.assertEqual(kw.key_message_lparam(0x1E, False), 1 | (0x1E << 16))
        self.assertTrue(kw.key_message_lparam(0x1E, True) & (1 << 31))

        u32 = FakeUser32()
        k32 = SimpleNamespace(GetCurrentThreadId=lambda: 111)
        with mock.patch.object(kw, "user32", u32), mock.patch.object(kw, "kernel32", k32):
            with self.assertRaises(ValueError):
                kw._describe_char("\x00")
            with self.assertRaises(ValueError):
                kw._describe_char("\x01")
            self.assertTrue(kw.f7_is_down())

            kbd = kw.WindowsKeyboard()
            kbd.tap_char("a", hold_ms=0)
            kbd.tap_char("A", hold_ms=0, modifier_lead_ms=0, modifier_tail_ms=0)
            kbd.tap_chord("ab", hold_ms=0)
            kbd.tap_chord("AB", hold_ms=0, modifier_lead_ms=0, modifier_tail_ms=0)
            kbd.tap_chord("Ab", hold_ms=0, modifier_lead_ms=0, modifier_tail_ms=0, chord_spread_ms=0)
            strokes = [
                SimpleNamespace(char="a", ctrl=True),
                SimpleNamespace(char="B", ctrl=False),
                SimpleNamespace(char="c", ctrl=False),
            ]
            kbd.press_strokes(strokes, modifier_lead_ms=0, modifier_tail_ms=0, chord_spread_ms=0)
            kbd.release_strokes(strokes)
            kbd.tap_strokes(strokes, hold_ms=0, modifier_lead_ms=0, modifier_tail_ms=0, chord_spread_ms=0)
            self.assertTrue(any(up for _, up in u32.sent))
            self.assertTrue(any(not up for _, up in u32.sent))

            bg = kw.BackgroundWindowsKeyboard(1234)
            bg.tap_char("A", hold_ms=0, modifier_lead_ms=0, modifier_tail_ms=0)
            bg.tap_chord("Ab", hold_ms=0, modifier_lead_ms=0, modifier_tail_ms=0, chord_spread_ms=0)
            self.assertTrue(any(m == kw.WM_KEYDOWN for _, m, _, _ in u32.posted))

            bg2 = kw.BackgroundWindowsKeyboardV2(1234, 5678, 222)
            bg2.tap_char("A", hold_ms=0, modifier_lead_ms=0, modifier_tail_ms=0)
            bg2.tap_chord("Ab", hold_ms=0, modifier_lead_ms=0, modifier_tail_ms=0, chord_spread_ms=0)
            bg2.close()
            self.assertIn((111, 222, True), u32.attached)
            self.assertIn((111, 222, False), u32.attached)
            self.assertIn(0x80, u32.kbd_states)
            self.assertIn(0x00, u32.kbd_states)

    def test_virtual_target_keyboard_lifecycle_and_rollback(self):
        msgs = vt.virtual_focus_messages(10, 20)
        self.assertEqual([m[0] for m in msgs], [vt.WM_ACTIVATEAPP, vt.WM_ACTIVATE, vt.WM_SETFOCUS])

        u32 = FakeUser32()
        with mock.patch.object(vt, "user32", u32), \
             mock.patch.object(kw, "user32", u32), \
             mock.patch.object(vt, "background_target_info", return_value={"target_hwnd": 400, "recipient_hwnd": 401}):
            vk = vt.VirtualTargetWindowsKeyboard(400, activation_lead_ms=0)
            vk.tap_char("A", hold_ms=0, modifier_lead_ms=0, modifier_tail_ms=0)
            vk.tap_chord("Ab", hold_ms=0, modifier_lead_ms=0, modifier_tail_ms=0, chord_spread_ms=0)
            strokes = [
                SimpleNamespace(char="a", ctrl=True),
                SimpleNamespace(char="B", ctrl=False),
                SimpleNamespace(char="c", ctrl=False),
            ]
            vk.press_strokes(strokes, modifier_lead_ms=0, modifier_tail_ms=0, chord_spread_ms=0)
            vk.release_strokes(strokes)
            vk.tap_strokes(strokes, hold_ms=0, modifier_lead_ms=0, modifier_tail_ms=0, chord_spread_ms=0)
            vk.close()
            self.assertTrue(any(m == vt.WM_KILLFOCUS for _, m, _, _ in u32.posted))
            self.assertTrue(any(m == vt.WM_ACTIVATEAPP and wp == 0 for _, m, wp, _ in u32.posted))

    def test_onlinesequencer_search_fetch_fallbacks_and_legacy_parser(self):
        prov = os_prov.OnlineSequencerProvider()
        self.assertTrue(prov.accepts("https://onlinesequencer.net/4619865"))
        self.assertFalse(prov.accepts("https://example.com/4619865"))
        self.assertEqual(prov.search("   "), [])

        # Known fallback survives network failure for 'avid'
        with mock.patch.object(os_prov, "get_html", side_effect=OSError("offline")):
            rows = prov.search("avid sawano")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["provider"], "onlinesequencer")
            with self.assertRaises(OSError):
                prov.search("unknown melody")

        # Live HTML search parsing
        search_html = '<a href="/12345">Moonlight Sonata</a><a href="/about">Ignore</a>'
        with mock.patch.object(os_prov, "get_html", return_value=(search_html, "https://onlinesequencer.net/sequences")):
            rows = prov.search("moonlight")
            self.assertEqual(rows[0]["url"], "https://onlinesequencer.net/12345")

        # Fetch fallback chain: proto fails -> midi fails -> legacy load.php parses notes & skips drums
        page_html = '<html><head><title>Hero Theme - Online Sequencer</title><meta property="og:title" content="Hero Theme OG - Online Sequencer"></head><body><a href="/dl/12345.mid">Download MIDI</a></body></html>'
        legacy_json = json.dumps({"data": "120:0 60 1 0;0 64 1 0;1 36 1 2;2 12 0.5 0"})

        def fake_get_html(url, timeout=15):
            if "ajax/load.php" in url:
                return (legacy_json, url)
            return (page_html, url)

        with mock.patch.object(os_prov, "get_html", side_effect=fake_get_html), \
             mock.patch.object(os_prov, "get_bytes", side_effect=ValueError("bad proto/midi")):
            res = prov.fetch("https://onlinesequencer.net/12345")
            self.assertEqual(res["title"], "Hero Theme OG")
            self.assertGreaterEqual(res["note_count"], 2)
            self.assertEqual(res["chord_count"], 1)
            self.assertEqual(res["timing_profile"], "midi")

        # Legacy parser error branches
        with self.assertRaises(ValueError):
            prov._legacy_performance("{bad")
        with self.assertRaises(ValueError):
            prov._legacy_performance(json.dumps({"data": "no-colon"}))
        with self.assertRaises(ValueError):
            prov._legacy_performance(json.dumps({"data": "nanbpm:0 60 1 0"}))
        with self.assertRaises(ValueError):
            prov._legacy_performance(json.dumps({"data": "120:0 36 1 2"}))


if __name__ == "__main__":
    unittest.main()
