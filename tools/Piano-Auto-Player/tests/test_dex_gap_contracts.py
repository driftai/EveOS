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


def test_performance_notation_and_provider_allowlists() -> None:
    from app.performance_notation import performance_to_sheet
    from app.providers.gamepianosheets import GamePianoSheetsProvider
    from app.providers.myvirtualpiano import MyVirtualPianoSheetsProvider

    assert performance_to_sheet([]) == ""
    assert performance_to_sheet([{"key": "a"}, {"key": ""}, {"key": "ab"}, {"key": "c"}], events_per_line=2) == "a [ab]\nc"
    assert MyVirtualPianoSheetsProvider.ALLOWED_HOSTS == {"myvirtualpianosheets.com", "www.myvirtualpianosheets.com"}
    assert GamePianoSheetsProvider.ALLOWED_HOSTS == {"gamepianosheets.com", "www.gamepianosheets.com"}


def test_onlinesequencer_fetch_and_toonkeys_catalog_normalization(monkeypatch) -> None:
    import struct
    from app.providers import onlinesequencer as os_mod
    from app.providers import toonkeys as tk_mod

    fetched_urls: list[str] = []

    def fake_os_html(url: str, timeout: int = 15):
        fetched_urls.append(url)
        return ("<html><title>Test Piece - Online Sequencer</title></html>", url)

    note = bytes([0x08, 60, 0x15]) + struct.pack("<f", 0.0) + bytes([0x1D]) + struct.pack("<f", 1.0)
    proto_blob = bytes([(2 << 3) | 2, len(note)]) + note
    monkeypatch.setattr(os_mod, "get_html", fake_os_html)
    monkeypatch.setattr(os_mod, "get_bytes", lambda url, **_kw: (proto_blob, url))
    out = os_mod.OnlineSequencerProvider().fetch("https://onlinesequencer.net/98765")
    assert fetched_urls == ["https://onlinesequencer.net/98765"]
    assert out["performance"] and len(out["performance"]) == 1

    tk_html = (
        '<table><tr><td>  Blue\n\t  Bird   Sheet </td>'
        '<td><a href="/sheet/1">Sheet</a> <a href="/m.mid">MIDI</a></td></tr></table>'
    )
    monkeypatch.setattr(tk_mod, "get_html", lambda url, timeout=12: (tk_html, url))
    rows = tk_mod.ToonKeysProvider()._catalog()
    assert rows and rows[0]["title"] == "Blue Bird"
    assert rows[0]["midi_url"].endswith("/m.mid")


def test_sustain_repair_min_left_duration_and_audio_consensus_non_dict_skip(tmp_path) -> None:
    import json
    from app.audio_consensus import load_consensus_notes
    from app.audio_sustain_repair import SustainRepairConfig, repair_sustain_fragments

    assert SustainRepairConfig().min_left_duration_ms == 170.0
    _short, short_joins = repair_sustain_fragments([(0.0, 120.0, 60, 80), (150.0, 260.0, 60, 78)])
    _long, long_joins = repair_sustain_fragments([(0.0, 200.0, 60, 80), (230.0, 340.0, 60, 78)])
    assert short_joins == 0
    assert long_joins == 1
    assert len(_long) == 1 and _long[0][1] == 340.0

    p = tmp_path / "consensus.json"
    p.write_text(
        json.dumps({
            "passes": [
                "non-dict-sentinel",
                {"name": "p1", "notes": [[0.0, 250.0, 60, 80, 0.9, 0.9]]},
                {"name": "p2", "notes": [[5.0, 255.0, 60, 82, 0.9, 0.9]]},
            ]
        }),
        encoding="utf-8",
    )
    notes, _stats = load_consensus_notes(p)
    assert len(notes) >= 1


def test_youtube_attempts_media_reference_focus_guard_and_hifi_sparse(monkeypatch) -> None:
    import time
    from app import youtube_access
    from app.focus_guard import TargetFocusGuard, TargetFocusState
    from app.hifi_sparse import SparseFidelityConfig, rescue_sparse_attacks
    from app.media_reference import MediaReferenceResolver

    monkeypatch.setattr(youtube_access, "browser_cookie_specs", lambda _b: ["chrome"])
    attempts = youtube_access.youtube_attempts("chrome")
    assert len(attempts) == 3
    assert "Safari-HLS" in attempts[0][0]
    assert "youtube:player_client=web_safari" in attempts[0][1]

    queries = MediaReferenceResolver.reference_queries("Main Theme (Alternate Subtitle)")
    assert "Alternate Subtitle" in queries

    guard = TargetFocusGuard(
        target_hwnd=1234,
        on_lost=lambda: None,
        on_regained=lambda: None,
        interval_ms=10,
        transient_ms=20,
    )
    guard.arm()
    guard.disarm()
    assert guard._stop.is_set() is True
    guard.arm()
    try:
        assert guard.state is TargetFocusState.ARMED
        assert guard._stop.is_set() is False
        time.sleep(0.03)
        assert guard._thread is not None and guard._thread.is_alive()
    finally:
        guard.disarm()

    cfg = SparseFidelityConfig(
        rescue_min_velocity=50,
        rescue_min_duration_ms=80.0,
        rescue_onset_clearance_ms=-1.0,
        rescue_spacing_ms=0.0,
        rescue_acoustic_window_ms=30.0,
        rescue_min_peak_strength=0.4,
        rescue_neighbor_window_ms=300.0,
        rescue_max_interval=5,
    )
    fused = [(350.0, 480.0, 62, 90), (500.0, 700.0, 80, 90)]
    basic = [(500.0, 700.0, 62, 90), (650.0, 850.0, 60, 90)]
    onsets = [(500.0, 0.9), (650.0, 0.9)]
    rescued, stats = rescue_sparse_attacks(basic, set(), fused, onsets, config=cfg)
    assert len(rescued) == 2
    assert stats["hifi_sparse_attack_rescues"] == 2


def test_wave17_piano_cleanup_engine_neighbors_providers_validation_and_registry(tmp_path) -> None:
    import dataclasses
    from pathlib import Path
    import pytest
    from app import instagram_source, virtual_target
    from app.audio_engine import transcribe_audio
    from app.audio_ghost_filter import _neighbors
    from app.audio_note_cleanup import basic_pitch_args, preset_for
    from app.providers.dynshii import DynShiiProvider
    from app.providers.playpianosheets import PlayPianoSheetsProvider
    from app.providers.registry import ProviderRegistry
    from app.providers.roblox_current import _RobloxPageParser
    from app.sheet_validation import validate_sheet_text

    # audio_note_cleanup: use_melodia=False appends --no-melodia
    base_preset = preset_for("rhythm_clean")
    no_mel = dataclasses.replace(base_preset, use_melodia=False)
    yes_mel = dataclasses.replace(base_preset, use_melodia=True)
    assert "--no-melodia" in basic_pitch_args(no_mel, "88")
    assert "--no-melodia" not in basic_pitch_args(yes_mel, "88")

    # audio_engine: fallback basic_pitch path creates temp/midi and parses CSV note events
    called_dirs: list[str] = []

    def fake_run_checked(cmd: list[str]) -> None:
        out_dir = Path(cmd[1])
        called_dirs.append(out_dir.name)
        (out_dir / "out_notes.csv").write_text(
            "start_time_s,end_time_s,pitch_midi,velocity\n0.0,0.4,60,80\n",
            encoding="utf-8",
        )

    audio_file = tmp_path / "clip.wav"
    audio_file.write_bytes(b"RIFF")
    perf, stats = transcribe_audio(fake_run_checked, "python", "basic-pitch", audio_file, tmp_path, base_preset, "88")
    assert called_dirs == ["midi"]
    assert len(perf) == 1 and stats["transcription_engine"] == "basic_pitch"

    # audio_ghost_filter._neighbors scans backward from index - 1
    notes = [(0.0, 100.0, 60, 80), (100.0, 200.0, 62, 80), (200.0, 300.0, 64, 80)]
    nbrs = _neighbors(notes, 1, 200.0)
    assert (0.0, 100.0, 60, 80) in nbrs and (200.0, 300.0, 64, 80) in nbrs

    # virtual_target Win32 restype binding (when user32 is present on Windows)
    if hasattr(virtual_target, "user32") and virtual_target.user32 is not None:
        from ctypes import wintypes
        assert virtual_target.user32.GetForegroundWindow.restype is wintypes.HWND

    # roblox_current HTML parser collects stripped button text
    parser = _RobloxPageParser()
    parser.feed('<button>  Copy\n Sheet  </button><a href="/s">Open</a>')
    assert parser.buttons == ["Copy\n Sheet"]

    # Provider host/base constants & instagram default servers
    assert DynShiiProvider.ALLOWED_HOSTS == {"virtualpianoitzdyn.blogspot.com"}
    assert PlayPianoSheetsProvider.BASE == "https://playpianosheets.com"
    assert instagram_source._DEFAULT_SERVERS == ("http://127.0.0.1:8765", "http://localhost:8765")

    # sheet_validation rejects blank candidate
    with pytest.raises(ValueError, match="Sheet is empty"):
        validate_sheet_text("   \n\t  ")

    # SheetProviderRegistry.fetch returns result with default interval baseline
    class FakeProvider:
        id = "fake"
        def accepts(self, url: str) -> bool:
            return url.startswith("https://fake.test/")
        def fetch(self, _url: str) -> dict:
            return {"title": "Song", "sheet": "t y u i o p a s d f"}

    reg = ProviderRegistry()
    reg.providers = [FakeProvider()]
    reg.by_id = {"fake": reg.providers[0]}
    fetched = reg.fetch("https://fake.test/1", provider_id="fake")
    assert fetched["title"] == "Song"
    assert fetched["recommended_interval_ms"] == 115.0


