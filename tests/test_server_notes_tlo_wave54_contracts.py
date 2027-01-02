"""Wave 54 behavioral contracts for notes_workspace, tlo_chat, and compile_tracked_python."""
from __future__ import annotations

import base64
from contextlib import ExitStack
import io
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock
import zipfile

from server_modules import (
    agent_management_store,
    gemini_control,
    local_moe_control,
    notes_workspace as nw,
    notes_workspace_ops as nw_ops,
    tlo_backend_transport_route,
    tlo_chat as tc,
)

AUDIT_DIR = str(Path(__file__).resolve().parents[1] / "tools" / "audit")
if AUDIT_DIR not in sys.path:
    sys.path.insert(0, AUDIT_DIR)
import compile_tracked_python as ctp


class FakeHandler:
    def __init__(self, body: bytes = b"", headers: dict | None = None):
        self.headers = {"Content-Length": str(len(body)), **(headers or {})}
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.status_code = None
        self.sent_headers = []
        self.close_connection = False

    def send_response(self, code):
        self.status_code = int(code)

    def send_header(self, k, v):
        self.sent_headers.append((k, v))

    def end_headers(self):
        pass


class NotesWorkspaceWave54Contracts(unittest.TestCase):
    def test_root_paths_validation_imports_and_http_guards(self):
        self.assertTrue(nw._project_root().is_dir())
        self.assertTrue(str(nw._state_path()).endswith("notes-workspace.json"))
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            spatial = base / "spatial"
            state_path = base / "notes-state.json"
            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(nw, "_project_root", return_value=base))
                stack.enter_context(mock.patch.object(nw, "_state_path", return_value=state_path))
                self.assertTrue(nw._spatial_root().is_dir())
                stack.enter_context(mock.patch.object(nw, "_spatial_root", return_value=spatial))
                spatial.mkdir(exist_ok=True)

                state_path.write_text('["bad"]', encoding="utf-8")
                with self.assertRaises(ValueError):
                    nw._load_state()
                state_path.write_text('{"tracked": "not-list", "links": {}}', encoding="utf-8")
                with self.assertRaises(ValueError):
                    nw._load_state()
                state_path.unlink()

                # track validation & duplicate
                with self.assertRaises(ValueError):
                    nw.track("   ")
                with self.assertRaises(FileNotFoundError):
                    nw.track(str(base / "missing.txt"))
                bad_ext = base / "a.bin"
                bad_ext.write_text("x", encoding="utf-8")
                with self.assertRaises(ValueError):
                    nw.track(str(bad_ext))
                single = base / "solo.txt"
                single.write_text("hello", encoding="utf-8")
                t1 = nw.track(str(single))
                t2 = nw.track(str(single))
                self.assertIn("already tracked", t2["message"])
                rid = t1["root"]["id"]

                # _resolve single file + traversal + missing root
                with self.assertRaises(FileNotFoundError):
                    nw._root_record("unknown-id")
                with self.assertRaises(PermissionError):
                    nw._resolve(rid, "other.txt")
                with self.assertRaises(PermissionError):
                    nw._resolve(nw.SPATIAL_ROOT_ID, "../../escape.txt")
                self.assertEqual(len(nw.list_entries(rid, "", False)["entries"]), 1)

                # untrack guards
                with self.assertRaises(ValueError):
                    nw.untrack(nw.SPATIAL_ROOT_ID)
                with self.assertRaises(FileNotFoundError):
                    nw.untrack("missing-id")
                self.assertTrue(nw.untrack(rid)["ok"])

                # missing root path check
                with self.assertRaises(FileNotFoundError):
                    nw._root_path({"path": str(base / "gone")})

                # create_entry, list_entries markdown toggle, read/write/favorite/link guards
                (spatial / "note.md").write_text("# md", encoding="utf-8")
                (spatial / "a.txt").write_text("alpha", encoding="utf-8")
                (spatial / "sub").mkdir()
                self.assertEqual(len([e for e in nw.list_entries(nw.SPATIAL_ROOT_ID, "", False)["entries"] if e["name"] == "note.md"]), 0)
                with self.assertRaises(NotADirectoryError):
                    nw.create_entry(nw.SPATIAL_ROOT_ID, "a.txt", "b", "file")
                for bad_name in ("", "..", "a/b"):
                    with self.assertRaises(ValueError):
                        nw.create_entry(nw.SPATIAL_ROOT_ID, "", bad_name, "file")
                with self.assertRaises(ValueError):
                    nw.create_entry(nw.SPATIAL_ROOT_ID, "", "x", "symlink")
                nw.create_entry(nw.SPATIAL_ROOT_ID, "", "autoext", "file")
                self.assertTrue((spatial / "autoext.txt").is_file())
                with self.assertRaises(FileExistsError):
                    nw.create_entry(nw.SPATIAL_ROOT_ID, "", "autoext.txt", "file")

                with self.assertRaises(ValueError):
                    nw.read_note(nw.SPATIAL_ROOT_ID, "sub")
                with self.assertRaises(ValueError):
                    nw.write_note(nw.SPATIAL_ROOT_ID, "sub", "x", "")
                with self.assertRaises(ValueError):
                    nw.toggle_favorite(nw.SPATIAL_ROOT_ID, "sub")
                with self.assertRaises(ValueError):
                    nw.link_notes("badref", "spatial:a.txt")
                with self.assertRaises(ValueError):
                    nw.link_notes("spatial:sub", "spatial:a.txt")
                with self.assertRaises(ValueError):
                    nw.link_notes("spatial:a.txt", "spatial:a.txt")
                with mock.patch.object(nw, "MAX_TEXT_BYTES", 3):
                    with self.assertRaises(ValueError):
                        nw._read_note_bytes(spatial / "a.txt")
                    with self.assertRaises(ValueError):
                        nw.write_note(nw.SPATIAL_ROOT_ID, "a.txt", "toolong", "")

                # import_spatial limits & duplicate naming
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w") as zf:
                    zf.writestr("a.txt", "dup1")
                    zf.writestr("../evil.txt", "no")
                    zf.writestr("skip.bin", "no")
                b64 = base64.b64encode(buf.getvalue()).decode("ascii")
                self.assertEqual(nw.import_spatial(b64)["imported"], 1)
                self.assertEqual(nw.import_spatial(b64)["imported"], 1)
                self.assertTrue((spatial / "a (imported).txt").is_file())
                self.assertTrue((spatial / "a (imported 2).txt").is_file())
                with mock.patch.object(nw, "MAX_ARCHIVE_BYTES", 2):
                    with self.assertRaises(ValueError):
                        nw.import_spatial(b64)
                with mock.patch.object(nw, "MAX_ARCHIVE_MEMBERS", 1):
                    with self.assertRaises(ValueError):
                        nw.import_spatial(b64)
                with mock.patch.object(nw, "MAX_ARCHIVE_EXPANDED_BYTES", 1):
                    with self.assertRaises(ValueError):
                        nw.import_spatial(b64)

                # _read_body + handle_get_request + handle_post_request error routes
                h_big = FakeHandler(b"{}", {"Content-Length": str(nw.MAX_REQUEST_BYTES + 1)})
                with self.assertRaises(ValueError):
                    nw._read_body(h_big)
                with self.assertRaises(ValueError):
                    nw._read_body(FakeHandler(b"[]"))

                sent = []
                stack.enter_context(mock.patch.object(gemini_control, "send_json", side_effect=lambda h, p, s=200: sent.append((s, p))))
                stack.enter_context(mock.patch.object(gemini_control, "request_can_control", return_value=False))
                self.assertTrue(nw.handle_get_request(FakeHandler(), "/api/notes/workspace"))
                self.assertEqual(sent[-1][0], 403)
                self.assertTrue(nw.handle_post_request(FakeHandler(b"{}"), "/api/notes/list"))
                self.assertEqual(sent[-1][0], 403)
                self.assertFalse(nw.handle_post_request(FakeHandler(b"{}"), "/other"))

                stack.enter_context(mock.patch.object(gemini_control, "request_can_control", return_value=True))
                self.assertFalse(nw.handle_post_request(FakeHandler(b"{}"), "/api/notes/unknown"))
                with mock.patch.object(nw, "workspace", side_effect=ValueError("bad ws")):
                    nw.handle_get_request(FakeHandler(), "/api/notes/workspace")
                    self.assertEqual(sent[-1][0], 400)
                with mock.patch.object(nw_ops, "rename", side_effect=RuntimeError("revision-conflict")):
                    nw.handle_post_request(FakeHandler(b"{}"), "/api/notes/rename")
                    self.assertEqual(sent[-1][0], 409)
                with mock.patch.object(nw_ops, "rename", side_effect=RuntimeError("boom")):
                    nw.handle_post_request(FakeHandler(b"{}"), "/api/notes/rename")
                    self.assertEqual(sent[-1][0], 400)


class TloChatAndCompileAuditWave54Contracts(unittest.TestCase):
    def test_tlo_body_history_harness_projection_stream_and_handlers(self):
        with self.assertRaises(tc.TloChatError):
            tc._read_body(FakeHandler(b"", {"Content-Length": "bad"}))
        h_big = FakeHandler(b"{}", {"Content-Length": str(tc.MAX_BODY_BYTES + 1)})
        with self.assertRaises(tc.TloChatError):
            tc._read_body(h_big)
        self.assertTrue(h_big.close_connection)
        with self.assertRaises(tc.TloChatError):
            tc._read_body(FakeHandler(b"[]"))

        with self.assertRaises(tc.TloChatError):
            tc._history([{"role": "user", "content": "hi"}] * (tc.MAX_HISTORY_MESSAGES + 1))
        with self.assertRaises(tc.TloChatError):
            tc._history([{"role": "user", "content": "x" * 13000}, {"role": "assistant", "content": "y" * 13000}])

        # _fetch_harness_json success, 500, OSError
        fake_conn = mock.MagicMock()
        fake_conn.getresponse.return_value = types.SimpleNamespace(status=200, read=lambda _n: b'{"ok":true}')
        with mock.patch.object(tc.http.client, "HTTPConnection", return_value=fake_conn):
            self.assertEqual(tc._fetch_harness_json("/api/status"), {"ok": True})
        fake_conn.getresponse.return_value = types.SimpleNamespace(status=500, read=lambda _n: b'{"ok":false}')
        with mock.patch.object(tc.http.client, "HTTPConnection", return_value=fake_conn):
            self.assertIsNone(tc._fetch_harness_json("/api/status"))
        with mock.patch.object(tc.http.client, "HTTPConnection", side_effect=OSError("refused")):
            self.assertIsNone(tc._fetch_harness_json("/api/status"))

        # _projection provider mismatch vs valid & status_payload model_switching
        proj_bad = {"agent": {"providerBinding": {"provider": "other"}}, "scope": {"id": "default"}}
        proj_ok = {"agent": {"providerBinding": {"provider": "local-moe", "modelId": "m1"}, "displayName": "TLO"}, "scope": {"id": "default"}}
        with mock.patch.object(agent_management_store, "scoped_projection", return_value=proj_bad):
            with self.assertRaises(tc.TloChatError) as ctx:
                tc._projection("default")
            self.assertEqual(ctx.exception.state, "provider_mismatch")

        with (
            mock.patch.object(agent_management_store, "scoped_projection", return_value=proj_ok),
            mock.patch.object(local_moe_control, "get_status", return_value={"running": True, "state": "running"}),
            mock.patch.object(tc, "_harness_json", return_value={"model_switch": {"status": "switching"}}),
        ):
            self.assertEqual(tc.status_payload()["state"], "model_switching")

        # _request_data invalid requestId & _upstream_error variants
        with self.assertRaises(tc.TloChatError):
            tc._request_data({"message": "hi", "requestId": "bad id!"})
        err_dict = tc._upstream_error(types.SimpleNamespace(status=409, read=lambda _n: b'{"detail":{"message":"busy"}}'))
        self.assertEqual((err_dict.state, str(err_dict)), ("model_switching", "busy"))
        err_str = tc._upstream_error(types.SimpleNamespace(status=500, read=lambda _n: b'{"detail":"oops"}'))
        self.assertEqual((err_str.state, str(err_str)), ("inference_failure", "oops"))

        # _stream_chat error & interrupted paths
        req = {"message": "hello", "scopeId": "default", "requestId": "req-12345678"}
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(tc, "_projection", return_value=dict(proj_ok)))
            stack.enter_context(mock.patch.object(local_moe_control, "get_status", return_value={"running": False, "state": "starting"}))
            with self.assertRaises(tc.TloChatError) as c1:
                tc._stream_chat(FakeHandler(), req)
            self.assertEqual(c1.exception.state, "harness_starting")

        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(tc, "_projection", return_value=dict(proj_ok)))
            stack.enter_context(mock.patch.object(local_moe_control, "get_status", return_value={"running": True}))
            stack.enter_context(mock.patch.object(tc, "_harness_json", return_value=None))
            with self.assertRaises(tc.TloChatError) as c2:
                tc._stream_chat(FakeHandler(), req)
            self.assertEqual(c2.exception.state, "stream_interrupted")

        harness_ready = {"runtime": {"ready": True}, "model_registry": [{"id": "m1"}], "settings": {"active_model_id": "m1"}}
        # Mid-stream exception & incomplete stream & pre-start failure
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(tc, "_projection", return_value=dict(proj_ok)))
            stack.enter_context(mock.patch.object(local_moe_control, "get_status", return_value={"running": True}))
            stack.enter_context(mock.patch.object(tc, "_harness_json", return_value=harness_ready))
            bad_conn = mock.MagicMock()
            bad_conn.request.side_effect = OSError("conn fail")
            stack.enter_context(mock.patch.object(tc.http.client, "HTTPConnection", return_value=bad_conn))
            with self.assertRaises(tc.TloChatError) as c3:
                tc._stream_chat(FakeHandler(), req)
            self.assertEqual(c3.exception.state, "inference_failure")

        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(tc, "_projection", return_value=dict(proj_ok)))
            stack.enter_context(mock.patch.object(local_moe_control, "get_status", return_value={"running": True}))
            stack.enter_context(mock.patch.object(tc, "_harness_json", return_value=harness_ready))
            mid_conn = mock.MagicMock()
            mid_resp = mock.MagicMock(status=200)
            mid_resp.read1.side_effect = [b"data: part\n\n", RuntimeError("mid-drop")]
            mid_conn.getresponse.return_value = mid_resp
            stack.enter_context(mock.patch.object(tc.http.client, "HTTPConnection", return_value=mid_conn))
            h_mid = FakeHandler()
            tc._stream_chat(h_mid, req)
            self.assertIn(b"stream_interrupted", h_mid.wfile.getvalue())

        # handle_get_request & handle_post_request error routes
        sent = []
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(tc, "send_json", side_effect=lambda h, s, p: sent.append((int(s), p))))
            stack.enter_context(mock.patch.object(tc, "_authorize_tlo_ui", return_value=True))
            with mock.patch.object(tc, "status_payload", side_effect=agent_management_store.AgentStoreError("bad prof")):
                tc.handle_get_request(FakeHandler(), f"{tc.BASE_PATH}/status", {})
                self.assertEqual(sent[-1][0], 400)
            with mock.patch.object(tc, "status_payload", side_effect=RuntimeError("boom")):
                tc.handle_get_request(FakeHandler(), f"{tc.BASE_PATH}/status", {})
                self.assertEqual(sent[-1][0], 500)

            bpath = f"{tc.BASE_PATH}{tlo_backend_transport_route.BACKEND_PATH_SUFFIX}"
            with mock.patch.object(tlo_backend_transport_route, "handle", side_effect=tc.TloChatError("deny", status=403, state="forbidden")):
                tc.handle_post_request(FakeHandler(b"{}"), bpath)
                self.assertEqual(sent[-1][0], 403)
            with mock.patch.object(tlo_backend_transport_route, "handle", side_effect=RuntimeError("crash")):
                tc.handle_post_request(FakeHandler(b"{}"), bpath)
                self.assertEqual(sent[-1][0], 500)

            tc.handle_post_request(FakeHandler(b'{"requestId":"bad!"}'), f"{tc.BASE_PATH}/chat/cancel")
            self.assertEqual(sent[-1][0], 400)
            with mock.patch.object(tc, "_stream_chat", side_effect=agent_management_store.AgentStoreError("bad")):
                tc.handle_post_request(FakeHandler(b'{"message":"hi"}'), f"{tc.BASE_PATH}/chat/stream")
                self.assertEqual(sent[-1][0], 400)
            with mock.patch.object(tc, "_stream_chat", side_effect=RuntimeError("unexpected")):
                tc.handle_post_request(FakeHandler(b'{"message":"hi"}'), f"{tc.BASE_PATH}/chat/stream")
                self.assertEqual(sent[-1][0], 500)

    def test_compile_tracked_python_audit_passes_and_reports_errors(self):
        tracked = ctp.tracked_python_files()
        self.assertTrue(any(p.name == "compile_tracked_python.py" for p in tracked))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = root / "good.py"
            good.write_text("x = 1 + 1\n", encoding="utf-8")
            bad = root / "bad.py"
            bad.write_text("def broken(:\n", encoding="utf-8")
            missing = root / "missing.py"
            with mock.patch.object(ctp, "ROOT", root):
                with mock.patch.object(ctp, "tracked_python_files", return_value=[good]):
                    self.assertEqual(ctp.main(), 0)
                with mock.patch.object(ctp, "tracked_python_files", return_value=[bad, missing]):
                    self.assertEqual(ctp.main(), 1)


if __name__ == "__main__":
    unittest.main()
