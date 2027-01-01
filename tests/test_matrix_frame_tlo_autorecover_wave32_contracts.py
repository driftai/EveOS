"""Wave 32 contracts: server_modules/matrix_immersive_frame.py & tools/qualification/tlo_autorecover_workflow.py."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
QUAL_DIR = ROOT / "tools" / "qualification"
if str(QUAL_DIR) not in sys.path:
    sys.path.insert(0, str(QUAL_DIR))

from server_modules import matrix_immersive_frame as mif
import tlo_autorecover_workflow as taw


class FakeUser32:
    def __init__(self, style=mif.WS_CAPTION | mif.WS_THICKFRAME | 0x1000, aligned=False):
        self.alive = True
        self.style = style
        self.aligned = aligned
        self.set_pos_calls = []

    def IsWindow(self, _hwnd):
        return 1 if self.alive else 0

    def GetWindowLongW(self, _hwnd, _idx):
        return self.style

    def SetWindowLongW(self, _hwnd, _idx, val):
        prev = self.style
        self.style = int(val) & 0xFFFFFFFF
        return prev

    def SetWindowPos(self, _hwnd, _after, x, y, cx, cy, flags):
        self.set_pos_calls.append((x, y, cx, cy, flags))
        if cx > 0 and cy > 0:
            self.aligned = True
        return 1

    def GetWindowRect(self, _hwnd, rect_ptr):
        rect = ctypes.cast(rect_ptr, ctypes.POINTER(wintypes.RECT)).contents
        rect.left, rect.top, rect.right, rect.bottom = (0, 0, 1920, 1080) if self.aligned else (10, 20, 1910, 1060)
        return 1

    def GetClientRect(self, _hwnd, rect_ptr):
        rect = ctypes.cast(rect_ptr, ctypes.POINTER(wintypes.RECT)).contents
        rect.left, rect.top, rect.right, rect.bottom = (0, 0, 1920, 1080) if self.aligned else (0, 0, 1880, 1000)
        return 1

    def ClientToScreen(self, _hwnd, pt_ptr):
        pt = ctypes.cast(pt_ptr, ctypes.POINTER(wintypes.POINT)).contents
        pt.x, pt.y = (0, 0) if self.aligned else (20, 50)
        return 1

    def MonitorFromWindow(self, _hwnd, _flags):
        return 42

    def GetMonitorInfoW(self, _mon, info_ptr):
        info = ctypes.cast(info_ptr, ctypes.POINTER(mif.MONITORINFO)).contents
        info.rcMonitor.left, info.rcMonitor.top, info.rcMonitor.right, info.rcMonitor.bottom = (0, 0, 1920, 1080)
        return 1


class FakeDwm:
    def __init__(self, border=0x00112233):
        self.border = border
        self.writes = []

    def DwmGetWindowAttribute(self, _hwnd, _attr, val_ptr, _size):
        val = ctypes.cast(val_ptr, ctypes.POINTER(wintypes.DWORD)).contents
        val.value = self.border
        return 0

    def DwmSetWindowAttribute(self, _hwnd, _attr, val_ptr, _size):
        val = ctypes.cast(val_ptr, ctypes.POINTER(wintypes.DWORD)).contents
        self.border = int(val.value)
        self.writes.append(self.border)
        return 0


class MatrixImmersiveFrameWave32Tests(unittest.TestCase):
    def test_target_outer_rect_capture_reassert_guard_and_restore(self):
        self.assertEqual(
            mif.target_outer_rect((10, 20, 1910, 1060), (20, 50, 1900, 1050), (0, 0, 1920, 1080)),
            (-10, -30, 1930, 1090),
        )
        u32 = FakeUser32()
        dwm = FakeDwm()
        with mock.patch.object(mif, "_api", return_value=u32), \
             mock.patch.object(mif, "_dwm_api", return_value=dwm):
            state = mif.capture_and_suppress(1234)
            self.assertEqual(state["hwnd"], 1234)
            self.assertEqual(state["frameStyleBits"], mif.IMMERSIVE_FRAME_STYLE_MASK)
            self.assertTrue(state["clientAligned"])
            self.assertEqual(u32.style & mif.IMMERSIVE_FRAME_STYLE_MASK, 0)
            self.assertEqual(dwm.border, mif.DWMWA_COLOR_NONE)

            # guard_loop reasserts once then exits cleanly when window closes
            u32.style |= mif.WS_CAPTION
            ev = threading.Event()
            with mock.patch.object(mif, "FRAME_GUARD_INTERVAL_SECONDS", 0.001):
                t = threading.Thread(target=mif.guard_loop, args=(ev, state))
                t.start()
                for _ in range(50):
                    if (u32.style & mif.IMMERSIVE_FRAME_STYLE_MASK) == 0:
                        break
                    threading.Event().wait(0.002)
                ev.set()
                t.join(timeout=2)
            self.assertEqual(u32.style & mif.IMMERSIVE_FRAME_STYLE_MASK, 0)

            # restore puts back captured frame bits and DWM border color
            self.assertTrue(mif.restore(state))
            self.assertEqual(u32.style & mif.IMMERSIVE_FRAME_STYLE_MASK, mif.IMMERSIVE_FRAME_STYLE_MASK)
            self.assertEqual(dwm.border, 0x00112233)
            self.assertFalse(mif.restore({}))
            u32.alive = False
            self.assertFalse(mif.restore(state))
            with self.assertRaises(OSError):
                mif.capture_and_suppress(0)
            with self.assertRaises(OSError):
                mif.reassert({"hwnd": 1234})


class TloAutorecoverWorkflowWave32Tests(unittest.TestCase):
    def _make_args(self, **overrides):
        base = dict(
            command=["--", "python", "-c", "print('ok')"],
            max_attempts=1,
            allow_dirty_path=["js/a.js"],
            repair_file=["js/a.js"],
            preserve_file=[],
            context_file=["js/a.js"],
            invariant=["keep API"],
            branch="main",
            expected_head="a" * 40,
            retry_safety="safe",
        )
        base.update(overrides)
        return types.SimpleNamespace(**base)

    def test_validation_errors_and_immediate_green(self):
        with mock.patch.object(taw, "parse_recovery_args", return_value=self._make_args(command=[])):
            with self.assertRaisesRegex(RuntimeError, "No worker command"):
                taw.main([])
        with mock.patch.object(taw, "parse_recovery_args", return_value=self._make_args(max_attempts=99)):
            with self.assertRaisesRegex(RuntimeError, "Invalid worker repair budget"):
                taw.main([])
        with mock.patch.object(taw, "parse_recovery_args", return_value=self._make_args(repair_file=[])):
            with self.assertRaisesRegex(RuntimeError, "No repair files"):
                taw.main([])
        with mock.patch.object(taw, "parse_recovery_args", return_value=self._make_args(allow_dirty_path=[])):
            with self.assertRaisesRegex(RuntimeError, "allowed dirty"):
                taw.main([])

        with tempfile.TemporaryDirectory() as td:
            res_dir = Path(td) / "runs"
            with mock.patch.object(taw, "ROOT", Path(td)), \
                 mock.patch.object(taw, "RESULT_DIR", res_dir), \
                 mock.patch.object(taw, "parse_recovery_args", return_value=self._make_args()), \
                 mock.patch.object(taw, "capture_preserved", return_value={}), \
                 mock.patch.object(taw, "verify_preserved"), \
                 mock.patch.object(taw, "validate_tlo"), \
                 mock.patch.object(taw, "authority_guard"), \
                 mock.patch.object(taw, "run", return_value={"status": 0, "durationMs": 5, "stdout": "PASS\n", "stderr": ""}):
                self.assertEqual(taw.main([]), 0)

    def test_repair_proposal_cycle_deficit_rejection_and_recovery(self):
        with tempfile.TemporaryDirectory() as td:
            res_dir = Path(td) / "runs"
            run_results = iter([
                {"status": 1, "durationMs": 10, "stdout": "FAIL", "stderr": "err", "failureClass": "test"},
                {"status": 0, "durationMs": 8, "stdout": "PASS", "stderr": ""},
            ])
            triage_results = iter([
                ({"classification": "NEED_MORE_EVIDENCE", "confidence": 0.4, "reason": "need file", "evidenceRequest": "show b.js"}, "raw1", None),
                ({"classification": "SAFE_SMALL_RECOVERY", "confidence": 0.9, "reason": "bad patch", "edits": []}, "raw2", None),
                ({"classification": "SAFE_SMALL_RECOVERY", "confidence": 0.95, "reason": "good patch", "edits": [{"path": "js/a.js"}]}, "raw3", None),
            ])
            validate_calls = {"n": 0}
            def fake_validate_plan(plan, _repair_set):
                validate_calls["n"] += 1
                if validate_calls["n"] == 1:
                    raise taw.RepairProposalRejected("old text mismatch")
                return plan["edits"]

            with mock.patch.object(taw, "ROOT", Path(td)), \
                 mock.patch.object(taw, "RESULT_DIR", res_dir), \
                 mock.patch.object(taw, "MAX_PROPOSALS", 3), \
                 mock.patch.object(taw, "parse_recovery_args", return_value=self._make_args()), \
                 mock.patch.object(taw, "capture_preserved", return_value={}), \
                 mock.patch.object(taw, "verify_preserved"), \
                 mock.patch.object(taw, "validate_tlo"), \
                 mock.patch.object(taw, "authority_guard"), \
                 mock.patch.object(taw, "retry_disposition", return_value=(True, "")), \
                 mock.patch.object(taw, "git_text", return_value="a" * 40), \
                 mock.patch.object(taw, "repair_prompt", return_value="prompt"), \
                 mock.patch.object(taw, "request_tlo_triage", side_effect=lambda _p: next(triage_results)), \
                 mock.patch.object(taw, "evidence_deficit", side_effect=lambda p: p["classification"] == "NEED_MORE_EVIDENCE"), \
                 mock.patch.object(taw, "validate_plan", side_effect=fake_validate_plan), \
                 mock.patch.object(taw, "apply_edits", return_value=["js/a.js"]), \
                 mock.patch.object(taw, "run", side_effect=lambda _c, timeout=1800: next(run_results)):
                self.assertEqual(taw.main([]), 0)

            # Retry disallowed raises cleanly
            with mock.patch.object(taw, "ROOT", Path(td)), \
                 mock.patch.object(taw, "RESULT_DIR", res_dir), \
                 mock.patch.object(taw, "parse_recovery_args", return_value=self._make_args()), \
                 mock.patch.object(taw, "capture_preserved", return_value={}), \
                 mock.patch.object(taw, "verify_preserved"), \
                 mock.patch.object(taw, "validate_tlo"), \
                 mock.patch.object(taw, "authority_guard"), \
                 mock.patch.object(taw, "retry_disposition", return_value=(False, "OUTCOME_UNKNOWN")), \
                 mock.patch.object(taw, "run", return_value={"status": 1, "durationMs": 4, "stdout": "", "stderr": "boom"}):
                with self.assertRaisesRegex(RuntimeError, "Automatic replay"):
                    taw.main([])

            # HEAD changed after failure stops immediately
            with mock.patch.object(taw, "ROOT", Path(td)), \
                 mock.patch.object(taw, "RESULT_DIR", res_dir), \
                 mock.patch.object(taw, "parse_recovery_args", return_value=self._make_args()), \
                 mock.patch.object(taw, "capture_preserved", return_value={}), \
                 mock.patch.object(taw, "verify_preserved"), \
                 mock.patch.object(taw, "validate_tlo"), \
                 mock.patch.object(taw, "authority_guard"), \
                 mock.patch.object(taw, "retry_disposition", return_value=(True, "")), \
                 mock.patch.object(taw, "git_text", return_value="b" * 40), \
                 mock.patch.object(taw, "run", return_value={"status": 1, "durationMs": 4, "stdout": "", "stderr": "boom"}):
                with self.assertRaisesRegex(RuntimeError, "HEAD changed"):
                    taw.main([])


if __name__ == "__main__":
    unittest.main()
