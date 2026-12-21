from __future__ import annotations

import heapq
import time
from dataclasses import dataclass, replace
from typing import Any

from .keyboard_win import char_needs_shift
from .performance_notes import span_stroke, target_note_spans
from .piano_layout import PianoStroke, display_strokes


@dataclass(frozen=True)
class LifecycleAction:
    at_ms: float
    kind: str
    event_index: int
    owner: str
    stroke: PianoStroke
    physical_id: str
    velocity: int
    display_token: str


def has_note_lifecycle(events: list[dict[str, Any]]) -> bool:
    return any(isinstance(event.get("note_spans"), list) and event.get("note_spans") for event in events)


# Windows targets that sample key state need a visible key-up before a reattack.
FOREGROUND_RETRIGGER_GAP_MS = 18.0
FOREGROUND_MIN_STALLED_HOLD_MS = 18.0
BATCH_WINDOW_MS = 0.5


def build_lifecycle_actions(events: list[dict[str, Any]], layout: str, start_zero_index: int = 0,
                            *, retrigger_gap_ms: float = 0.0, chord_window_ms: float = 0.0) -> list[LifecycleAction]:
    actions: list[LifecycleAction] = []
    for zero_index in range(max(0, start_zero_index), len(events)):
        event = events[zero_index]
        spans = target_note_spans(event, layout)
        if not spans:
            continue
        strokes = [span_stroke(span) for span in spans]
        display = display_strokes(strokes) or str(event.get("key") or "")
        event_at = float(event.get("at_ms") or 0.0)
        for span_index, span in enumerate(spans):
            stroke = span_stroke(span)
            owner = f"{zero_index}:{span_index}:{span['source_midi']}"
            start = event_at + float(span["offset_ms"])
            end = start + float(span["duration_ms"])
            common = dict(event_index=zero_index + 1, owner=owner, stroke=stroke,
                          physical_id=str(span["physical_id"]), velocity=int(span.get("velocity") or 0),
                          display_token=display)
            actions.append(LifecycleAction(start, "down", **common))
            actions.append(LifecycleAction(end, "up", **common))
    actions.sort(key=_action_order)
    if retrigger_gap_ms > 0:
        release_index = {action.owner: index for index, action in enumerate(actions) if action.kind == "up"}
        previous_by_key: dict[str, LifecycleAction] = {}
        for action in actions:
            if action.kind != "down":
                continue
            previous = previous_by_key.get(action.physical_id)
            if previous and action.at_ms - previous.at_ms <= BATCH_WINDOW_MS:
                # Match the existing winner rule for notes sharing one physical key in a chord.
                if (action.velocity, action.event_index) > (previous.velocity, previous.event_index):
                    previous_by_key[action.physical_id] = action
                continue
            previous_by_key[action.physical_id] = action
            if previous and action.at_ms - previous.at_ms > 2 * BATCH_WINDOW_MS:
                index = release_index[previous.owner]
                release = actions[index]
                # Preserve the next onset and at least half of very fast repeats.
                cutoff = max((previous.at_ms + action.at_ms) / 2, action.at_ms - retrigger_gap_ms)
                if release.at_ms > cutoff:
                    actions[index] = replace(release, at_ms=cutoff)
        actions.sort(key=_action_order)
    if chord_window_ms > BATCH_WINDOW_MS:
        _batch_adjacent_onsets(actions, chord_window_ms, retrigger_gap_ms)
        actions.sort(key=_action_order)
    return actions


def _batch_adjacent_onsets(actions: list[LifecycleAction], window_ms: float, gap_ms: float) -> None:
    """Share one modifier envelope across nearby different keys, not across releases."""
    anchor: LifecycleAction | None = None
    keys: set[str] = set()
    released_at: dict[str, float] = {}
    for index, action in enumerate(actions):
        if action.kind == "up":
            released_at[action.physical_id] = action.at_ms
            anchor = None
            continue
        modifier = (action.stroke.ctrl, not action.stroke.ctrl and char_needs_shift(action.stroke.char))
        if (anchor is not None and action.physical_id not in keys
                and anchor.at_ms >= released_at.get(action.physical_id, float("-inf")) + gap_ms
                and action.at_ms - anchor.at_ms <= window_ms
                and modifier == anchor_modifier):
            keys.add(action.physical_id)
            actions[index] = replace(action, at_ms=anchor.at_ms)
        else:
            anchor, anchor_modifier = action, modifier
            keys = {action.physical_id}


def _action_order(action: LifecycleAction) -> tuple[float, int, int]:
    return action.at_ms, 0 if action.kind == "up" else 1, action.event_index


class LifecycleKeyState:
    def __init__(self, keyboard, options) -> None:
        self.keyboard = keyboard
        self.options = options
        self.active: dict[str, tuple[str, PianoStroke]] = {}
        self.minimum_holds: dict[str, float] = {}
        self.release_not_before: dict[str, float] = {}

    def configure_stalled_holds(self, actions: list[LifecycleAction], speed: float) -> None:
        starts = {action.owner: action.at_ms for action in actions if action.kind == "down"}
        self.minimum_holds = {
            action.owner: min(FOREGROUND_MIN_STALLED_HOLD_MS, max(0.0, (action.at_ms - starts[action.owner]) / speed)) / 1000
            for action in actions if action.kind == "up" and action.owner in starts
        }

    def apply_batch(self, actions: list[LifecycleAction]) -> list[tuple[float, LifecycleAction]]:
        releases = [action for action in actions if action.kind == "up"]
        presses = [action for action in actions if action.kind == "down"]
        reattacks = {action.physical_id for action in presses}
        release_strokes: list[PianoStroke] = []
        delayed: list[tuple[float, LifecycleAction]] = []
        now = time.perf_counter()
        for action in releases:
            current = self.active.get(action.physical_id)
            if current and current[0] == action.owner:
                earliest = self.release_not_before.get(action.owner, 0)
                if earliest > now and action.physical_id not in reattacks:
                    delayed.append((earliest, action))
                    continue
                self.release_not_before.pop(action.owner, None)
                release_strokes.append(current[1])
                del self.active[action.physical_id]
        self._release(release_strokes)

        winners: dict[str, LifecycleAction] = {}
        for action in presses:
            prior = winners.get(action.physical_id)
            if prior is None or (action.velocity, action.event_index) > (prior.velocity, prior.event_index):
                winners[action.physical_id] = action

        displaced: list[PianoStroke] = []
        for physical_id in winners:
            current = self.active.pop(physical_id, None)
            if current:
                self.release_not_before.pop(current[0], None)
                displaced.append(current[1])
        self._release(displaced)

        to_press = [action.stroke for action in winners.values()]
        if to_press and self.keyboard is not None:
            self.keyboard.press_strokes(to_press, self.options.modifier_lead_ms,
                                       self.options.modifier_tail_ms, self.options.chord_spread_ms)
        now = time.perf_counter()
        for physical_id, action in winners.items():
            self.active[physical_id] = (action.owner, action.stroke)
            minimum = self.minimum_holds.get(action.owner, 0)
            if minimum:
                self.release_not_before[action.owner] = now + minimum
        return delayed

    def release_all(self) -> None:
        strokes = [entry[1] for entry in self.active.values()]
        self.active.clear()
        self.release_not_before.clear()
        self._release(strokes)

    def _release(self, strokes: list[PianoStroke]) -> None:
        if strokes and self.keyboard is not None:
            self.keyboard.release_strokes(strokes)


def run_lifecycle_performance(controller, events, song_name, options) -> None:
    keyboard = None
    key_state = None
    try:
        total = len(events)
        zero_index = controller._start_zero_index(total, options.start_event)
        keyboard = controller._prepare(song_name, total, options, zero_index + 1)
        if controller._stop.is_set():
            return
        key_state = LifecycleKeyState(keyboard, options)
        speed = controller._speed(options)

        while zero_index < total:
            # Convert the real-time release gap into source time before playback speed is applied.
            foreground = keyboard is not None and options.input_mode == "foreground"
            gap = FOREGROUND_RETRIGGER_GAP_MS * speed if foreground else 0.0
            chord_window = min(4.0, options.chord_spread_ms) * speed if foreground else 0.0
            actions = build_lifecycle_actions(events, options.piano_layout, zero_index,
                                              retrigger_gap_ms=gap, chord_window_ms=chord_window)
            if not actions:
                break
            base_at_ms = float(events[zero_index]["at_ms"])
            clock = time.perf_counter()
            paused_total = 0.0
            cursor = 0
            release_order = 0
            deferred: list[tuple[float, int, LifecycleAction]] = []
            if foreground:
                key_state.configure_stalled_holds(actions, speed)

            while cursor < len(actions) or deferred:
                requested = controller._consume_seek(total)
                if requested is not None:
                    key_state.release_all()
                    zero_index = requested
                    controller.state.update(current_index=zero_index + 1, current_token="", message=f"Seeked to event {zero_index + 1}")
                    break
                if controller._should_stop():
                    key_state.release_all()
                    zero_index = total
                    break

                action = actions[cursor] if cursor < len(actions) else None
                target = clock + ((action.at_ms - base_at_ms) / 1000.0 / speed) if action else float("inf")
                use_deferred = bool(deferred and deferred[0][0] < target + paused_total)
                if use_deferred:
                    target = deferred[0][0] - paused_total
                paused_total = _wait_until(controller, target, paused_total, key_state, options)
                if controller._has_seek_request() or controller._should_stop():
                    continue
                # The asynchronous guard owns pause/resume, but it is not the
                # final authority for generated input. Re-check the real target
                # immediately before consuming this batch so a transient focus
                # switch cannot leak lifecycle key-downs to another window.
                if not controller._target_is_ready(options):
                    key_state.release_all()
                    paused_total += controller._wait_if_paused()
                    continue

                due: list[LifecycleAction] = []
                if use_deferred:
                    _, _, row = heapq.heappop(deferred)
                    due.append(row)
                else:
                    stamp = action.at_ms
                    while cursor < len(actions) and abs(actions[cursor].at_ms - stamp) <= BATCH_WINDOW_MS:
                        due.append(actions[cursor])
                        cursor += 1
                if not controller._target_is_ready(options):
                    key_state.release_all()
                    # Rewind the batch so it is retried after focus returns.
                    if not use_deferred:
                        cursor -= len(due)
                    paused_total += controller._wait_if_paused()
                    continue
                downs = [row for row in due if row.kind == "down"]
                if downs:
                    latest = max(downs, key=lambda row: row.event_index)
                    controller.state.update(current_index=latest.event_index, current_token=latest.display_token)
                # Hold a late note long enough to be visible to a polling target
                # without delaying other onsets or same-key reattacks.
                for deadline, row in key_state.apply_batch(due):
                    release_order += 1
                    heapq.heappush(deferred, (deadline, release_order, row))
            else:
                zero_index = total
                continue
            if zero_index >= total:
                break
            continue

        controller._finish(total)
    except Exception as exc:
        controller.state.update(status="error", message=str(exc), current_token="")
    finally:
        if key_state is not None:
            try:
                key_state.release_all()
            except Exception:
                pass
        if keyboard is not None and hasattr(keyboard, "close"):
            keyboard.close()
        controller._reset_flags()


def _wait_until(controller, base_target: float, paused_total: float, key_state: LifecycleKeyState, options) -> float:
    while True:
        if controller._should_stop() or controller._has_seek_request():
            return paused_total
        if not controller._target_is_ready(options):
            key_state.release_all()
            paused_total += controller._wait_if_paused()
            continue
        if controller._pause.is_set():
            key_state.release_all()
            paused_total += controller._wait_if_paused()
            continue
        remaining = base_target + paused_total - time.perf_counter()
        if remaining <= 0:
            return paused_total
        time.sleep(min(0.003, remaining))
