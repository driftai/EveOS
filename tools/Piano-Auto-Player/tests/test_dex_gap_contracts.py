"""Behavioural contracts for Piano Auto Player lines the DEX usefulness sample
showed no existing check would notice if removed."""
from __future__ import annotations

from app.audio_ghost_filter import GhostGuardConfig
from app.audio_note_cleanup import _dedupe_retriggers
from app.audio_stability_reducer import StabilityConfig
from app.library import SongLibrary
from app.parser import _consume_whitespace


def test_delete_removes_only_the_named_song_and_reports_it(tmp_path) -> None:
    library = SongLibrary(tmp_path / "songs.json")
    library.save({"id": "keep", "title": "Keep", "sheet": "a"})
    library.save({"id": "drop", "title": "Drop", "sheet": "b"})
    assert library.delete("drop") is True
    assert [song["id"] for song in library.list()] == ["keep"]
    assert library.delete("drop") is False


def test_whitespace_runs_become_space_or_paragraph_pauses() -> None:
    end, _units, kind = _consume_whitespace("a  b", 1)
    assert (end, kind) == (3, "space")
    end, _units, kind = _consume_whitespace("a \n\n b", 1)
    assert (end, kind) == (5, "paragraph")


def test_quiet_retriggers_of_the_same_pitch_are_dropped() -> None:
    notes = [(0.0, 50.0, 60, 80), (10.0, 60.0, 60, 70), (100.0, 150.0, 60, 70), (12.0, 40.0, 64, 70)]
    kept = _dedupe_retriggers(sorted(notes), window_ms=38.0)
    assert kept == [(0.0, 50.0, 60, 80), (12.0, 40.0, 64, 70), (100.0, 150.0, 60, 70)]


def test_audio_guard_defaults_keep_their_neighbor_and_chord_windows() -> None:
    assert GhostGuardConfig().neighbor_window_ms == 92.0
    assert StabilityConfig().max_dense_chord == 4


def test_ghost_filter_run_support_requires_velocity_for_one_sided_neighbor() -> None:
    from app.audio_ghost_filter import _run_support

    cfg = GhostGuardConfig()
    before_only = [(950.0, 1000.0, 61, 80)]
    two_sided = [(950.0, 1000.0, 61, 80), (1050.0, 1100.0, 63, 80)]
    assert _run_support(two_sided, 1000.0, 62, cfg.two_sided_below_velocity - 5, cfg) is True
    assert _run_support(before_only, 1000.0, 62, cfg.two_sided_below_velocity, cfg) is True
    assert _run_support(before_only, 1000.0, 62, cfg.two_sided_below_velocity - 1, cfg) is False


def test_transcriber_engine_allowlist_and_downloaded_audio_unpack(tmp_path) -> None:
    from app.audio_transcriber import DownloadedAudio, _ALLOWED_ENGINES

    assert {"auto_hifi", "transkun", "basic_pitch"}.issubset(_ALLOWED_ENGINES)
    dl = DownloadedAudio("https://youtu.be/abc", "Song", tmp_path / "a.wav", "wav", "direct")
    title, audio_path, method = dl
    assert (title, audio_path, method) == ("Song", tmp_path / "a.wav", "direct")


def test_onlinesequencer_proto_rejects_empty_and_dedupes_chord_tokens() -> None:
    import struct
    import pytest
    from app.providers.onlinesequencer_proto import proto_to_performance

    with pytest.raises(ValueError, match="empty sequence payload"):
        proto_to_performance(b"")

    def note_msg(midi_note: int, pos: float, length: float) -> bytes:
        # field 1 varint (note), field 2 fixed32 float (time), field 3 fixed32 float (length)
        return bytes([0x08, midi_note, 0x15]) + struct.pack("<f", pos) + bytes([0x1D]) + struct.pack("<f", length)

    def wrap(field_num: int, payload: bytes) -> bytes:
        return bytes([(field_num << 3) | 2, len(payload)]) + payload

    # NOTES_FIELD = 2; two identical C4 (60) notes at time 0 plus E4 (64) -> dedupes C4 token, counts 2 distinct keys in chord.
    blob = wrap(2, note_msg(60, 0.0, 1.0)) + wrap(2, note_msg(60, 0.0, 2.0)) + wrap(2, note_msg(64, 0.0, 1.0))
    perf, meta = proto_to_performance(blob)
    assert len(perf) == 1
    assert len(perf[0]["key"]) == 2
    assert meta["chord_count"] == 1


def test_window_focus_helpers_return_safe_values() -> None:
    from app.window_focus import ensure_interactive_desktop, foreground_window

    assert ensure_interactive_desktop() is None
    assert isinstance(foreground_window(), int)
