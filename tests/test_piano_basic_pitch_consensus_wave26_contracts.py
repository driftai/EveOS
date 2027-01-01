"""Behavioral contracts for Piano-Auto-Player app/basic_pitch_consensus.py with synthetic spectral stubs."""
from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PIANO_DIR = ROOT / "tools" / "Piano-Auto-Player"
if str(PIANO_DIR) not in sys.path:
    sys.path.insert(0, str(PIANO_DIR))

from app import basic_pitch_consensus as bpc


class _FakeArray:
    """Minimal 1D/2D array implementing the exact numpy operations used by basic_pitch_consensus."""

    def __init__(self, data):
        self._data = data

    @property
    def size(self):
        if not self._data:
            return 0
        if isinstance(self._data[0], list):
            return len(self._data) * len(self._data[0])
        return len(self._data)

    @property
    def shape(self):
        if not self._data:
            return (0,)
        if isinstance(self._data[0], list):
            return (len(self._data), len(self._data[0]))
        return (len(self._data),)

    def copy(self):
        if self._data and isinstance(self._data[0], list):
            return _FakeArray([list(row) for row in self._data])
        return _FakeArray(list(self._data))

    def max(self, axis=None, keepdims=False):
        if axis == 0 and isinstance(self._data[0], list):
            cols = [max(self._data[r][c] for r in range(len(self._data))) for c in range(len(self._data[0]))]
            return _FakeArray([cols] if keepdims else cols)
        vals = [x for row in self._data for x in row] if isinstance(self._data[0], list) else self._data
        return max(vals)

    def mean(self):
        vals = [x for row in self._data for x in row] if isinstance(self._data[0], list) else self._data
        return sum(vals) / max(1, len(vals))

    def __mul__(self, other):
        if isinstance(other, _FakeArray):
            return _FakeArray([a * b for a, b in zip(self._data, other._data)])
        return _FakeArray([a * other for a in self._data])

    def __truediv__(self, other):
        if isinstance(other, _FakeArray) and isinstance(self._data[0], list):
            denom = other._data[0]
            return _FakeArray([[row[c] / denom[c] for c in range(len(row))] for row in self._data])
        return _FakeArray([a / other for a in self._data])

    def __getitem__(self, key):
        if isinstance(key, tuple):
            r, col_slice = key
            return _FakeArray(self._data[r][col_slice])
        return self._data[key]


def _install_fake_audio_modules():
    fake_np = types.ModuleType("numpy")
    fake_np.maximum = lambda arr, floor: _FakeArray(
        [[max(v, floor) for v in row] for row in arr._data] if isinstance(arr._data[0], list) else [max(v, floor) for v in arr._data]
    )
    fake_np.abs = lambda arr: _FakeArray([[abs(v) for v in row] for row in arr._data])
    fake_np.mean = lambda arr: arr.mean()
    fake_np.max = lambda arr: arr.max()

    fake_librosa = types.ModuleType("librosa")
    fake_librosa.load = lambda path, sr=22050, mono=True: (_FakeArray([] if "empty" in path else [0.5, -0.5, 0.25, -0.25]), sr)
    fake_librosa.effects = types.SimpleNamespace(
        hpss=lambda y, margin=1.0: (_FakeArray([0.4, 0.4, 0.4, 0.4]), _FakeArray([0.1, 0.1, 0.1, 0.1]))
    )
    fake_librosa.feature = types.SimpleNamespace(
        chroma_stft=lambda y, sr, n_fft, hop_length, center: _FakeArray([[0.8 if r == 0 else 0.2 for _ in range(10)] for r in range(12)])
    )
    fake_librosa.cqt = lambda y, sr, hop_length, fmin, n_bins, bins_per_octave: _FakeArray(
        [[0.9 if r == 39 else 0.1 for _ in range(10)] for r in range(n_bins)]
    )
    fake_librosa.onset = types.SimpleNamespace(
        onset_strength=lambda y, sr, hop_length, n_fft: _FakeArray([0.0, 0.5, 1.0, 0.2]),
        onset_detect=lambda onset_envelope, sr, hop_length, backtrack, units, normalize: [1, 2, 99],
    )

    fake_bp = types.ModuleType("basic_pitch")
    fake_bp.ICASSP_2022_MODEL_PATH = "fake-model"
    fake_bp_consts = types.ModuleType("basic_pitch.constants")
    fake_bp_consts.AUDIO_SAMPLE_RATE = 22050
    fake_bp_consts.FFT_HOP = 256
    fake_bp_nc = types.ModuleType("basic_pitch.note_creation")
    fake_bp_nc.model_output_to_notes = lambda model_output, onset_thresh, frame_thresh, **kw: (
        None,
        [(0.05, 0.25, 60, 0.8, None)] if onset_thresh <= 0.50 else [],
    )
    fake_bp_inf = types.ModuleType("basic_pitch.inference")
    fake_bp_inf.run_inference = lambda audio, model_path: {"note": _FakeArray([0.1, 0.9])}

    return {
        "numpy": fake_np,
        "librosa": fake_librosa,
        "basic_pitch": fake_bp,
        "basic_pitch.constants": fake_bp_consts,
        "basic_pitch.note_creation": fake_bp_nc,
        "basic_pitch.inference": fake_bp_inf,
    }


class BasicPitchConsensusWave26Tests(unittest.TestCase):
    def test_frame_window_scores_tonal_profile_and_main_cli_pipeline(self):
        # Empty / None guard defaults
        self.assertEqual(bpc._tonal_score(0, 100, 60, None, 22050, 512), 0.5)
        self.assertEqual(bpc._spectral_score(0, 100, 60, None, 22050, 512), 0.5)
        s0, e0 = bpc._frame_window(50.0, 50.0, 22050, 512, 10)
        self.assertGreater(e0, s0)

        stubs = _install_fake_audio_modules()
        with patch.dict(sys.modules, stubs):
            # Empty audio returns neutral profile
            ch, cq, sr, hop, ratio, onsets = bpc._tonal_profile("empty.wav")
            self.assertIsNone(ch)
            self.assertEqual(onsets, [])

            # Out-of-range MIDI pitch (< 21) returns spectral score 0.0
            chroma, cqt, sr, hop, ratio, onsets = bpc._tonal_profile("song.wav")
            self.assertGreater(ratio, 0.0)
            self.assertEqual(len(onsets), 2)  # out-of-bounds frame 99 filtered out
            self.assertEqual(bpc._spectral_score(50.0, 200.0, 10, cqt, sr, hop), 0.0)
            self.assertGreater(bpc._tonal_score(50.0, 200.0, 60, chroma, sr, hop), 0.9)
            self.assertGreater(bpc._spectral_score(50.0, 200.0, 60, cqt, sr, hop), 0.9)

            # End-to-end main() CLI emits schema 3 JSON with 4 passes
            with tempfile.TemporaryDirectory() as tmp:
                out_json = Path(tmp) / "consensus.json"
                with patch.object(sys, "argv", ["basic_pitch_consensus.py", "song.wav", str(out_json), "--layout", "88"]):
                    self.assertEqual(bpc.main(), 0)
                payload = json.loads(out_json.read_text(encoding="utf-8"))
                self.assertEqual(payload["schema"], 3)
                self.assertEqual([p["name"] for p in payload["passes"]], ["recovery", "sensitive", "primary", "strict"])
                self.assertEqual(len(payload["passes"][0]["notes"]), 1)
                self.assertEqual(payload["passes"][0]["notes"][0][2], 60)
                self.assertEqual(len(payload["passes"][3]["notes"]), 0)


if __name__ == "__main__":
    unittest.main()
