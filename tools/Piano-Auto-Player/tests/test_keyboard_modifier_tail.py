from unittest.mock import patch

import pytest

from app import keyboard_win as keyboard
from app.piano_layout import PianoStroke


@pytest.mark.skipif(not keyboard.IS_WINDOWS, reason="foreground backend uses Windows scan codes")
@pytest.mark.parametrize("method", ["press_strokes", "tap_strokes"])
def test_modifier_tail_occurs_while_the_modifier_is_still_down(method):
    sender = keyboard.WindowsKeyboard.__new__(keyboard.WindowsKeyboard)
    sender.ctrl_scan, sender.shift_scan = 29, 42
    log = []
    keys = {"a": (65, 30, False), "T": (84, 20, True), "q": (81, 16, False)}
    def sleep(ms, *_args):
        log.append(("wait", ms))
        return True

    with patch.object(keyboard, "_describe_char", side_effect=keys.__getitem__), \
         patch.object(keyboard, "_send_scans", side_effect=lambda scans, key_up=False:
                      log.append(("up" if key_up else "down", tuple(scans)))), \
         patch.object(sender, "_sleep_ms", side_effect=sleep):
        getattr(sender, method)([PianoStroke("q", ctrl=True), PianoStroke("T"), PianoStroke("a")],
                                modifier_lead_ms=6, modifier_tail_ms=3, chord_spread_ms=4)

    assert log[:13] == [
        ("down", (29,)), ("wait", 6), ("down", (16,)), ("wait", 3), ("up", (29,)),
        ("wait", 4), ("down", (42,)), ("wait", 6), ("down", (20,)), ("wait", 3),
        ("up", (42,)), ("wait", 4), ("down", (30,)),
    ]
    if method == "press_strokes":
        assert len(log) == 13
    else:
        assert log[13:] == [("wait", 22.0), ("up", (30, 20, 16))]
