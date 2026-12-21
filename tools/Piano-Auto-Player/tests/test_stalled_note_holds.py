"""The foreground timing owner must not collapse a delayed note's release."""
from types import SimpleNamespace

import pytest

from app import performance_lifecycle as lifecycle
from app.playback import PlaybackOptions


class Timeline:
    now = 0.0

    def perf_counter(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Keys:
    def __init__(self, clock):
        self.clock = clock
        self.calls = []
        self.closed = False

    def press_strokes(self, strokes, *_):
        self.calls.extend((s.midi, "down", self.clock.now) for s in strokes)

    def release_strokes(self, strokes):
        self.calls.extend((s.midi, "up", self.clock.now) for s in strokes)

    def close(self):
        self.closed = True


def run(monkeypatch, *, stop_during_hold=False, stall=0.0):
    clock = Timeline()
    monkeypatch.setattr(lifecycle, "time", clock)
    keys = Keys(clock)
    original = lifecycle.LifecycleKeyState.apply_batch
    def delayed_batch(state, actions):
        if any(row.event_index == 1 and row.kind == "down" for row in actions):
            clock.now += stall
        return original(state, actions)

    monkeypatch.setattr(lifecycle.LifecycleKeyState, "apply_batch", delayed_batch)
    errors = []
    controller = SimpleNamespace(
        _start_zero_index=lambda *_: 0, _prepare=lambda *_: keys,
        _stop=SimpleNamespace(is_set=lambda: False), _speed=lambda _: 1.0,
        _consume_seek=lambda _: None, _has_seek_request=lambda: False,
        _should_stop=lambda: stop_during_hold and clock.now > stall + 0.003,
        _target_is_ready=lambda _: True, _pause=SimpleNamespace(is_set=lambda: False),
        state=SimpleNamespace(update=lambda **v: errors.append(v) if v.get("status") == "error" else None),
        _finish=lambda _: None, _reset_flags=lambda: None,
    )
    events = [{"at_ms": at, "note_spans": [{"midi": midi, "offset_ms": 0,
               "duration_ms": length, "velocity": 70}]}
              for at, midi, length in [(0, 60, 80), (240, 62, 80), (600, 64, 7)]]
    lifecycle.run_lifecycle_performance(controller, events, "Fixture", PlaybackOptions(piano_layout="88"))
    assert not errors
    assert keys.closed
    return {(m, kind): round(at * 1000, 6) for m, kind, at in keys.calls}


def test_late_key_gets_visible_hold_without_moving_future_onsets(monkeypatch):
    observed = run(monkeypatch, stall=0.23)
    assert observed[(60, "down")] == 230
    assert observed[(60, "up")] == pytest.approx(248)
    assert observed[(62, "down")] == pytest.approx(240)
    assert observed[(64, "up")] - observed[(64, "down")] == pytest.approx(7)


def test_unstalled_duration_and_stop_safety(monkeypatch):
    normal = run(monkeypatch)
    assert normal[(60, "up")] - normal[(60, "down")] == pytest.approx(80)
    stopped = run(monkeypatch, stall=0.23, stop_during_hold=True)
    assert stopped[(60, "up")] < 248
    assert (62, "down") not in stopped