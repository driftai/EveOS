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
@pytest.mark.parametrize("method", ["press_strokes", "tap_strokes"])
def test_virtual_modifier_tail_occurs_before_release(method):
    from app import virtual_target as virtual
    from types import SimpleNamespace
    sender = object.__new__(virtual.VirtualTargetWindowsKeyboard)
    sender.closed = True
    log = []
    keys = {"a": (65, 30, False), "T": (84, 20, True), "q": (81, 16, False)}
    def sleep(ms, *_args):
        log.append(("wait", ms))
        return True
    with patch.object(virtual, "_describe_char", side_effect=keys.__getitem__), \
         patch.object(virtual, "user32", SimpleNamespace(MapVirtualKeyW=lambda vk, _: {virtual.VK_CONTROL:29,virtual.VK_SHIFT:42}[vk]), create=True), \
         patch.object(sender, "_arm"), patch.object(sender, "_sleep_ms", side_effect=sleep), \
         patch.object(sender, "_key", side_effect=lambda vk, scan, key_up=False: log.append(("up" if key_up else "down", scan))):
        getattr(sender, method)([PianoStroke("q", ctrl=True), PianoStroke("T"), PianoStroke("a")],
                                modifier_lead_ms=6, modifier_tail_ms=3, chord_spread_ms=4)
    assert log[:13] == [
        ("down",29),("wait",6),("down",16),("wait",3),("up",29),
        ("wait",4),("down",42),("wait",6),("down",20),("wait",3),
        ("up",42),("wait",4),("down",30),
    ]
    if method == "press_strokes":
        assert len(log) == 13
    else:
        assert log[13:] == [("wait",22.0),("up",30),("up",20),("up",16)]
def test_virtual_partial_hold_failure_releases_only_posted_notes():
    from app import virtual_target as virtual
    from types import SimpleNamespace
    sender = object.__new__(virtual.VirtualTargetWindowsKeyboard)
    sender.closed = True
    log = []
    def send(vk, scan, key_up=False):
        if scan == 30 and not key_up:
            raise OSError("simulated target post failure")
        log.append(("up" if key_up else "down", scan))
    keys = {"a":(65,30,False),"q":(81,16,False)}
    with patch.object(virtual,"_describe_char",side_effect=keys.__getitem__), \
         patch.object(virtual,"user32",SimpleNamespace(MapVirtualKeyW=lambda *_: 29),create=True), \
         patch.object(sender,"_arm"), patch.object(sender,"_sleep_ms",return_value=True), \
         patch.object(sender,"_key",side_effect=send):
        with pytest.raises(OSError, match="post failure"):
            sender.press_strokes([PianoStroke("q",ctrl=True),PianoStroke("a")])
    assert log == [("down",29),("down",16),("up",29),("up",16)]
def test_virtual_cancel_during_modifier_tail_releases_note_and_modifier():
    from app import virtual_target as virtual
    from types import SimpleNamespace
    sender = object.__new__(virtual.VirtualTargetWindowsKeyboard)
    sender.closed = True
    log = []
    with patch.object(virtual,"_describe_char",return_value=(81,16,False)), \
         patch.object(virtual,"user32",SimpleNamespace(MapVirtualKeyW=lambda *_: 29),create=True), \
         patch.object(sender,"_arm"), patch.object(sender,"_sleep_ms",side_effect=lambda ms,*_: ms != 3), \
         patch.object(sender,"_key",side_effect=lambda vk,scan,key_up=False: log.append(("up" if key_up else "down",scan))):
        sender.tap_strokes([PianoStroke("q",ctrl=True)],modifier_tail_ms=3)
    assert log == [("down",29),("down",16),("up",16),("up",29)]
