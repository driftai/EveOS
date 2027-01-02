"""Wave 48 HTTP & runtime contracts for World-Book 80_http_handler and World-Portal server."""
from __future__ import annotations

import http.client
import importlib.util
import io
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
WB_ROOT = ROOT / "tools" / "World-Book"
WP_ROOT = WB_ROOT / "tools" / "World-Portal"


def _load_worldbook_runtime():
    if str(WB_ROOT) not in sys.path:
        sys.path.insert(0, str(WB_ROOT))
    from worldbook_runtime.bootstrap import load_runtime
    return load_runtime()


def _load_worldportal_server():
    if str(WP_ROOT) not in sys.path:
        sys.path.insert(0, str(WP_ROOT))
    spec = importlib.util.spec_from_file_location("worldportal_server_w48", WP_ROOT / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _http_req(port: int, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        hdrs = {"Connection": "close", **(headers or {})}
        if body is not None and "Content-Length" not in hdrs:
            hdrs["Content-Length"] = str(len(body))
        conn.request(method, path, body=body, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        return resp.status, dict(resp.getheaders()), raw
    finally:
        conn.close()


class WorldBookHttpHandlerWave48Tests(unittest.TestCase):
    def test_worldbook_get_post_options_delete_contracts(self):
        ns = _load_worldbook_runtime()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            ws = base / "workspace"
            ws.mkdir()
            (ws / "hello.md").write_text("# Hello\nworld", encoding="utf-8")
            imports_dir = base / "imports"
            imports_dir.mkdir()
            (imports_dir / "snap1.json").write_text(json.dumps({"project": {"title": "S1"}}), encoding="utf-8")

            ns["CONFIG"]["rootPath"] = str(ws)
            ns["STATE"]["fileMeta"] = {"hello.md": {"tags": ["lore"]}, "dir1/a.md": {"tags": ["x"]}}
            ns["IMPORTS_DIR"] = imports_dir
            open_mock = mock.Mock()
            rev_mock = mock.Mock()
            ns.update({
                "save_config": lambda **kw: ns["CONFIG"].update(kw),
                "save_state": lambda: None,
                "commit_loaded_state": lambda _s: None,
                "create_state_rollback": lambda _r: {"id": "rb-1"},
                "open_external": open_mock,
                "reveal_external": rev_mock,
                "build_copy_scope": lambda **_kw: {"text": "tree"},
                "copy_physical_to_worldbook": lambda _p, _d: {"node": {"name": "hello.md"}, "entryCount": 1},
                "export_virtual_to_live_zip": lambda _v, _d, _z: {"entry": {"name": "out.zip"}},
                "import_payload": lambda _s, _m: {"imported": True},
            })

            srv = ns["ThreadingHTTPServer"](("127.0.0.1", 0), ns["WorldBookHandler"])
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            port = srv.server_address[1]
            try:
                # OPTIONS forbidden vs allowed health origin.
                st_opt, _, _ = _http_req(port, "OPTIONS", "/api/other")
                self.assertEqual(st_opt, 403)
                st_opt2, _, _ = _http_req(port, "OPTIONS", "/api/health", headers={"Origin": "http://127.0.0.1:8765"})
                self.assertEqual(st_opt2, 204)

                # GET routes: health, config, state, list, read, search, tag-index, imports, import, export, 404.
                for ep in ("/api/health", "/api/config", "/api/state", "/api/list", "/api/read?path=hello.md",
                           "/api/search?q=hello", "/api/tag-index", "/api/imports", "/api/import?id=snap1", "/api/export"):
                    st, _, raw = _http_req(port, "GET", ep)
                    self.assertEqual(st, 200, f"GET {ep} failed: {raw}")
                self.assertEqual(_http_req(port, "GET", "/api/import")[0], 400)
                self.assertEqual(_http_req(port, "GET", "/api/import?id=missing")[0], 404)
                self.assertEqual(_http_req(port, "GET", "/api/unknown")[0], 404)

                # POST routes: config, state, rollback, create (folder, file, bad ext, dup), write, rename, copy, zip, open/reveal, import.
                jhdr = {"Content-Type": "application/json"}
                self.assertEqual(_http_req(port, "POST", "/api/config", json.dumps({"rootPath": str(ws)}).encode(), jhdr)[0], 200)
                self.assertEqual(_http_req(port, "POST", "/api/config", json.dumps({"rootPath": ""}).encode(), jhdr)[0], 400)
                self.assertEqual(_http_req(port, "POST", "/api/config", json.dumps({"rootPath": str(base / "no")}).encode(), jhdr)[0], 404)
                self.assertEqual(_http_req(port, "POST", "/api/state", json.dumps({"state": {"project": {}}}).encode(), jhdr)[0], 200)
                self.assertEqual(_http_req(port, "POST", "/api/state/rollback", json.dumps({"reason": "test"}).encode(), jhdr)[0], 200)

                self.assertEqual(_http_req(port, "POST", "/api/create", json.dumps({"kind": "folder", "name": "notes"}).encode(), jhdr)[0], 200)
                self.assertEqual(_http_req(port, "POST", "/api/create", json.dumps({"kind": "file", "parentPath": "notes", "name": "a.md", "content": "hi"}).encode(), jhdr)[0], 200)
                self.assertEqual(_http_req(port, "POST", "/api/create", json.dumps({"kind": "file", "parentPath": "notes", "name": "a.md"}).encode(), jhdr)[0], 409)
                self.assertEqual(_http_req(port, "POST", "/api/create", json.dumps({"kind": "file", "name": "bad.exe"}).encode(), jhdr)[0], 400)
                self.assertEqual(_http_req(port, "POST", "/api/write", json.dumps({"path": "notes/a.md", "content": "updated"}).encode(), jhdr)[0], 200)
                self.assertEqual((ws / "notes" / "a.md").read_text(encoding="utf-8"), "updated")

                ns["STATE"]["fileMeta"]["notes/a.md"] = {"tags": ["t1"]}
                st_ren, _, _ = _http_req(port, "POST", "/api/rename", json.dumps({"path": "notes/a.md", "newName": "b.md"}).encode(), jhdr)
                self.assertEqual(st_ren, 200)
                self.assertIn("notes/b.md", ns["STATE"]["fileMeta"])
                self.assertNotIn("notes/a.md", ns["STATE"]["fileMeta"])

                self.assertEqual(_http_req(port, "POST", "/api/copy-scope", json.dumps({"source": "physical"}).encode(), jhdr)[0], 200)
                self.assertEqual(_http_req(port, "POST", "/api/physical-to-virtual", json.dumps({"path": "hello.md"}).encode(), jhdr)[0], 200)
                self.assertEqual(_http_req(port, "POST", "/api/virtual-to-zip", json.dumps({"virtualId": "v1"}).encode(), jhdr)[0], 200)
                self.assertEqual(_http_req(port, "POST", "/api/virtual-to-zip", json.dumps({"virtualId": ""}).encode(), jhdr)[0], 400)
                self.assertEqual(_http_req(port, "POST", "/api/open", json.dumps({"path": "hello.md"}).encode(), jhdr)[0], 200)
                self.assertEqual(_http_req(port, "POST", "/api/reveal", json.dumps({"path": "hello.md"}).encode(), jhdr)[0], 200)
                open_mock.assert_called_once()
                rev_mock.assert_called_once()
                self.assertEqual(_http_req(port, "POST", "/api/import", json.dumps({"snapshot": {}}).encode(), jhdr)[0], 200)
                self.assertEqual(_http_req(port, "POST", "/api/unknown", b"{}", jhdr)[0], 404)
                self.assertEqual(_http_req(port, "DELETE", "/api/unknown")[0], 404)
            finally:
                srv.shutdown()
                srv.server_close()


class WorldPortalServerWave48Tests(unittest.TestCase):
    def test_sync_endpoints_texture_cache_and_outer_tools_status(self):
        wp = _load_worldportal_server()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            sync_rt = wp.OrogenSyncRuntime(base / "sync")
            import_main = base / "import-main.js"
            import_main.write_text('fetch("assets/earth.png");', encoding="utf-8")
            status_out = base / "outer-tools.runtime.json"
            tex_path = base / "earth.png"
            tex_manifest = base / "texture-manifest.json"
            tex_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 700_000)
            tex_manifest.write_text(json.dumps({"file": "earth.png", "sha256": wp.sha256(tex_path)}), encoding="utf-8")

            with (mock.patch.object(wp, "OROGEN_SYNC", sync_rt),
                  mock.patch.object(wp, "OROGEN_IMPORT_MAIN", import_main),
                  mock.patch.object(wp, "OUTER_TOOLS_STATUS", status_out),
                  mock.patch.object(wp, "TEXTURE_PATH", tex_path),
                  mock.patch.object(wp, "TEXTURE_MANIFEST", tex_manifest),
                  mock.patch.object(wp, "submodule_commit", return_value="abcdef1234567890abcdef1234567890abcdef12")):
                self.assertEqual(wp.sync_supported()[0], True)
                self.assertEqual(wp.ensure_texture()["file"], "earth.png")
                tools_list = wp.write_outer_tools_status()
                self.assertTrue(status_out.is_file())
                self.assertEqual(tools_list[0]["id"], "orogen")

                srv = wp.ThreadingServer(("127.0.0.1", 0), wp.NoCacheHandler)
                threading.Thread(target=srv.serve_forever, daemon=True).start()
                port = srv.server_address[1]
                try:
                    # GET sync status & update check.
                    st, _, raw = _http_req(port, "GET", f"{wp.SYNC_ENDPOINT}?worldKey=terra")
                    self.assertEqual(st, 200)
                    self.assertTrue(json.loads(raw)["supported"])
                    with mock.patch.object(wp, "check_orogen_update", return_value={"ok": True, "upToDate": True}):
                        st_u, _, _ = _http_req(port, "GET", wp.UPDATE_ENDPOINT)
                        self.assertEqual(st_u, 200)

                    # POST sync validation guards (404 unknown, 413 empty, 415 non-PNG, 409 commit mismatch, 400 bad rev, 200 valid PNG).
                    self.assertEqual(_http_req(port, "POST", "/__outer/unknown", b"{}")[0], 404)
                    self.assertEqual(_http_req(port, "POST", wp.SYNC_ENDPOINT, b"")[0], 413)
                    self.assertEqual(_http_req(port, "POST", wp.SYNC_ENDPOINT, b"not-a-png")[0], 415)
                    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
                    bad_hdr = {"X-World-Portal-Source-Commit": "0" * 40}
                    self.assertEqual(_http_req(port, "POST", wp.SYNC_ENDPOINT, png, bad_hdr)[0], 409)
                    good_hdr = {
                        "X-World-Portal-Source-Commit": "abcdef1234567890abcdef1234567890abcdef12",
                        "X-World-Portal-World-Key": "terra",
                        "X-World-Portal-World-Name": "Terra",
                        "X-World-Portal-Revision": "1",
                        "X-World-Portal-Sync-Token": "tok-1234567890abcdef",
                        "X-World-Portal-Handoff-Id": "ho-12345678",
                        "X-World-Portal-Tool-Id": "orogen",
                    }
                    self.assertEqual(_http_req(port, "POST", wp.SYNC_ENDPOINT, png, {**good_hdr, "X-World-Portal-Revision": "bad"})[0], 400)
                    st_post, _, raw_post = _http_req(port, "POST", wp.SYNC_ENDPOINT, png, good_hdr)
                    self.assertEqual(st_post, 200, raw_post)
                    self.assertTrue(json.loads(raw_post)["syncing"])

                    # DELETE sync conflict without token (409), valid clear with token (200), & unknown endpoint (404).
                    self.assertEqual(_http_req(port, "DELETE", "/__outer/unknown")[0], 404)
                    self.assertEqual(_http_req(port, "DELETE", f"{wp.SYNC_ENDPOINT}?worldKey=terra")[0], 409)
                    st_del, _, raw_del = _http_req(port, "DELETE", f"{wp.SYNC_ENDPOINT}?worldKey=terra",
                                                   headers={"X-World-Portal-If-Token": "tok-1234567890abcdef"})
                    self.assertEqual(st_del, 200, raw_del)
                finally:
                    srv.shutdown()
                    srv.server_close()


if __name__ == "__main__":
    unittest.main()
