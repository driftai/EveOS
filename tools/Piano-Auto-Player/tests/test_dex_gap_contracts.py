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
