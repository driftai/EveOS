import io
import json
import sys
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
PORTAL_ROOT = REPO_ROOT / "tools" / "World-Book" / "tools" / "World-Portal"
if str(PORTAL_ROOT) not in sys.path:
    sys.path.insert(0, str(PORTAL_ROOT))

import server as portal_server
from tools.outer_tool_runtime import OrogenSyncRuntime, RuntimeRequestError


class DummyHandler(portal_server.NoCacheHandler):
    def __init__(self, path, headers=None, body=b""):
        self.path = path
        self.headers = Message()
        for k, v in (headers or []):
            self.headers[k] = v
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.status = None
        self.resp_headers = {}

    def send_response(self, status, message=None):
        self.status = int(status)

    def send_header(self, k, v):
        self.resp_headers[k] = v

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")

    def address_string(self):
        return "127.0.0.1"

    def response_json(self):
        return json.loads(self.wfile.getvalue().decode("utf-8"))


class TestWorldPortalServerWave27(unittest.TestCase):
    def test_version_sync_supported_status_sha256_and_texture_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / "PROJECT-MANIFEST.json"
            manifest.write_text(json.dumps({"version": "2.5.0"}), encoding="utf-8")
            with mock.patch.object(portal_server, "PROJECT_MANIFEST", manifest):
                self.assertEqual(portal_server.project_version(), "2.5.0")
            with mock.patch.object(portal_server, "PROJECT_MANIFEST", root / "missing.json"):
                self.assertEqual(portal_server.project_version(), "dev")

            import_main = root / "import-main.js"
            with mock.patch.object(portal_server, "OROGEN_IMPORT_MAIN", import_main):
                self.assertFalse(portal_server.sync_supported()[0])
                import_main.write_text("fetch('other.png')", encoding="utf-8")
                self.assertFalse(portal_server.sync_supported()[0])
                import_main.write_text("fetch('assets/earth.png')", encoding="utf-8")
                self.assertTrue(portal_server.sync_supported()[0])

            # write_outer_tools_status writes valid JSON into temp path
            out_status = root / "outer-tools.runtime.json"
            entry = root / "outer" / "orogen" / "import.html"
            entry.parent.mkdir(parents=True)
            entry.write_text("<html></html>", encoding="utf-8")
            with mock.patch.object(portal_server, "PROJECT_ROOT", root), \
                 mock.patch.object(portal_server, "OUTER_TOOLS_STATUS", out_status), \
                 mock.patch.object(portal_server, "OROGEN_IMPORT_MAIN", import_main), \
                 mock.patch.object(portal_server, "submodule_commit", return_value="abcdef1234567"):
                tools = portal_server.write_outer_tools_status()
                self.assertEqual(tools[0]["commitShort"], "abcdef1")
                self.assertTrue(out_status.is_file())

            # sha256 + ensure_texture cached path + download fallback
            tex = root / "earth.png"
            tex.write_bytes(b"X" * 650_000)
            tex_manifest = root / "texture-manifest.json"
            with mock.patch.object(portal_server, "TEXTURE_PATH", tex), \
                 mock.patch.object(portal_server, "TEXTURE_MANIFEST", tex_manifest):
                info = portal_server.ensure_texture(refresh=False)
                self.assertEqual(info["sha256"], portal_server.sha256(tex))

                class FakeResp:
                    def __init__(self, data):
                        self._b = io.BytesIO(data)
                        self.headers = {"Content-Length": str(len(data))}
                    def read(self, n=-1): return self._b.read(n)
                    def __enter__(self): return self
                    def __exit__(self, *a): return False

                with mock.patch.object(portal_server.urllib.request, "urlopen", return_value=FakeResp(b"P" * 2_000_010)):
                    fresh = portal_server.ensure_texture(refresh=True)
                    self.assertEqual(fresh["bytes"], 2_000_010)
                    self.assertTrue(tex_manifest.is_file())

    def test_handler_get_post_delete_sync_and_error_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            sync_dir = Path(tmp) / "sync"
            sync_rt = OrogenSyncRuntime(sync_dir)
            commit = "0123456789abcdef0123456789abcdef01234567"
            png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32

            with mock.patch.object(portal_server, "OROGEN_SYNC", sync_rt), \
                 mock.patch.object(portal_server, "sync_supported", return_value=(True, "World sync ready.")), \
                 mock.patch.object(portal_server, "submodule_commit", return_value=commit):
                # GET sync status + update check
                hg = DummyHandler("/__outer/orogen/sync?worldKey=terra")
                hg.do_GET()
                self.assertEqual(hg.status, 200)
                self.assertTrue(hg.response_json()["supported"])

                with mock.patch.object(portal_server, "check_orogen_update", return_value={"upToDate": True}):
                    hu = DummyHandler("/__outer/orogen/update")
                    hu.do_GET()
                    self.assertEqual(hu.status, 200)
                    self.assertTrue(hu.response_json()["upToDate"])

                with mock.patch.object(portal_server, "check_orogen_update", side_effect=RuntimeRequestError(502, "offline", {"checked": False})):
                    hu2 = DummyHandler("/__outer/orogen/update")
                    hu2.do_GET()
                    self.assertEqual(hu2.status, 502)

                # POST unknown endpoint, bad content-length, empty, non-PNG, commit mismatch, valid PNG
                h404 = DummyHandler("/__outer/other")
                h404.do_POST()
                self.assertEqual(h404.status, 404)

                h400 = DummyHandler("/__outer/orogen/sync", headers=[("Content-Length", "nope")])
                h400.do_POST()
                self.assertEqual(h400.status, 400)

                h413 = DummyHandler("/__outer/orogen/sync", headers=[("Content-Length", "0")])
                h413.do_POST()
                self.assertEqual(h413.status, 413)

                h415 = DummyHandler("/__outer/orogen/sync", headers=[("Content-Length", "4")], body=b"JUNK")
                h415.do_POST()
                self.assertEqual(h415.status, 415)

                h409 = DummyHandler("/__outer/orogen/sync", headers=[
                    ("Content-Length", str(len(png))),
                    ("X-World-Portal-Source-Commit", "deadbeef"),
                ], body=png)
                h409.do_POST()
                self.assertEqual(h409.status, 409)

                hp = DummyHandler("/__outer/orogen/sync", headers=[
                    ("Content-Length", str(len(png))),
                    ("X-World-Portal-Source-Commit", commit),
                    ("X-World-Portal-World-Key", "terra"),
                    ("X-World-Portal-World-Name", "Terra"),
                    ("X-World-Portal-Revision", "1"),
                    ("X-World-Portal-Sync-Token", "tok-1234567890abcdef"),
                    ("X-World-Portal-Handoff-Id", "handoff-1"),
                    ("X-World-Portal-Tool-Id", "orogen"),
                ], body=png)
                hp.do_POST()
                self.assertEqual(hp.status, 200)
                self.assertTrue(hp.response_json()["syncing"])

                # GET sync detects pinned commit change
                with mock.patch.object(portal_server, "submodule_commit", return_value="ffffffff"):
                    hg2 = DummyHandler("/__outer/orogen/sync?worldKey=terra")
                    hg2.do_GET()
                    self.assertFalse(hg2.response_json()["syncing"])

                # DELETE unknown endpoint -> 404; valid DELETE clears sync
                hd404 = DummyHandler("/__outer/other")
                hd404.do_DELETE()
                self.assertEqual(hd404.status, 404)

                hd = DummyHandler("/__outer/orogen/sync?worldKey=terra", headers=[("X-World-Portal-If-Token", "tok-1234567890abcdef")])
                hd.do_DELETE()
                self.assertEqual(hd.status, 200)
                self.assertFalse(hd.response_json()["syncing"])


if __name__ == "__main__":
    unittest.main()
