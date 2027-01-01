"""Wave 37 behavioral contracts for Gemini HTTP runtime, Lightpanda upgrade, WatchFusion modes, and World Book workspace."""
from __future__ import annotations

import importlib.util
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import types
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
WB_ROOT = ROOT / "tools" / "World-Book"
if str(WB_ROOT) not in sys.path:
    sys.path.insert(0, str(WB_ROOT))

from server_modules import lightpanda_upgrade as lp_up, watchfusion_modes as wf_modes
from worldbook_runtime.bootstrap import load_runtime as load_wb_runtime


def _load_http_runtime():
    path = ROOT / "server" / "gemini-backend" / "environment_setup" / "http_server_runtime.py"
    spec = importlib.util.spec_from_file_location("eveos_gemini_http_server_runtime_w37", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class GeminiHttpServerRuntimeContractsTest(unittest.TestCase):
    def test_certs_ports_and_process_management(self):
        rt = _load_http_runtime()
        with tempfile.TemporaryDirectory() as tmp:
            fake_file = Path(tmp) / "http_server_runtime.py"
            fake_file.write_text("", encoding="utf-8")
            ssl_dir = Path(tmp) / "ssl"
            ssl_dir.mkdir()
            cert, key = ssl_dir / "server.crt", ssl_dir / "server.key"

            with patch.object(rt, "__file__", str(fake_file)):
                cert.write_text("REAL CERT", encoding="utf-8")
                key.write_text("REAL KEY", encoding="utf-8")
                self.assertEqual(rt.create_self_signed_cert(), (str(cert), str(key)))

                cert.write_text("Placeholder cert", encoding="utf-8")
                with patch.object(rt.subprocess, "run", return_value=types.SimpleNamespace(returncode=0, stderr="")):
                    self.assertEqual(rt.create_self_signed_cert(), (str(cert), str(key)))

                cert.unlink(missing_ok=True)
                with patch.object(rt.subprocess, "run", return_value=types.SimpleNamespace(returncode=1, stderr="bad")):
                    self.assertEqual(rt.create_self_signed_cert(), (None, None))
                with patch.object(rt.subprocess, "run", side_effect=FileNotFoundError("no openssl")):
                    self.assertEqual(rt.create_self_signed_cert(), (None, None))

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
            srv.bind(("127.0.0.1", 0))
            srv.listen(1)
            busy_port = srv.getsockname()[1]
            self.assertTrue(rt.is_port_in_use(busy_port))
        self.assertFalse(rt.is_port_in_use(busy_port))

        netstat = "  TCP    127.0.0.1:9981   0.0.0.0:0   LISTENING   4242\n"
        with patch.object(rt.os, "name", "nt"):
            with patch.object(rt.subprocess, "check_output", return_value=netstat.encode()):
                self.assertEqual(rt.find_process_using_port(9981), 4242)
                self.assertIsNone(rt.find_process_using_port(9982))
            with patch.object(rt.subprocess, "check_output", side_effect=subprocess.CalledProcessError(1, "netstat")):
                self.assertIsNone(rt.find_process_using_port(9981))
            with patch.object(rt.subprocess, "run") as run_mock:
                self.assertTrue(rt.kill_process(4242))
                run_mock.assert_called_once()
            with patch.object(rt.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "taskkill")):
                self.assertFalse(rt.kill_process(4242))

        with patch.object(rt.os, "name", "posix"):
            with patch.object(rt.subprocess, "check_output", return_value=b"7777\n"):
                self.assertEqual(rt.find_process_using_port(9981), 7777)
            with patch.object(rt.subprocess, "check_output", side_effect=subprocess.CalledProcessError(1, "lsof")):
                self.assertIsNone(rt.find_process_using_port(9981))
            with patch.object(rt.os, "kill") as kill_mock:
                self.assertTrue(rt.kill_process(7777))
                kill_mock.assert_called_once_with(7777, signal.SIGTERM)
            with patch.object(rt.os, "kill", side_effect=OSError("no proc")):
                self.assertFalse(rt.kill_process(7777))

        with patch.object(rt, "find_process_using_port", return_value=555), patch.object(rt, "kill_process", return_value=True):
            self.assertTrue(rt.free_port(9981))
        with patch.object(rt, "find_process_using_port", return_value=None):
            self.assertFalse(rt.free_port(9981))


class LightpandaUpgradeContractsTest(unittest.TestCase):
    def test_render_extract_and_upgrade_pipeline(self):
        self.assertGreater(lp_up._find_free_local_port(), 0)

        with patch.object(lp_up.os.path, "exists", return_value=False):
            self.assertIsNone(lp_up._render_extract_with_playwright("https://example.com"))

        payload = {"metadata": {"title": "Hero Wiki", "coverUrl": "https://img/a.png", "description": "Desc", "quickLinks": [1]}, "html": "<html>ok</html>"}
        with patch.object(lp_up.os.path, "exists", return_value=True), \
             patch.object(lp_up, "_lightpanda_binary_path", return_value="C:\\lp\\lightpanda"), \
             patch.object(lp_up, "_cookies_base64_for_target", return_value=""), \
             patch.object(lp_up.subprocess, "run", return_value=types.SimpleNamespace(returncode=0, stdout=json_bytes(payload), stderr=b"")):
            rendered = lp_up._render_extract_with_playwright("https://example.com/wiki/Hero")
            self.assertEqual(rendered["html"], "<html>ok</html>")
            self.assertTrue(rendered["metadata"]["quality"]["hasCover"])
            self.assertEqual(rendered["metadata"]["quality"]["quickLinkCount"], 1)

        with patch.object(lp_up.os.path, "exists", return_value=True), \
             patch.object(lp_up, "_lightpanda_binary_path", return_value="/usr/bin/lp"), \
             patch.object(lp_up, "_cookies_base64_for_target", return_value=""), \
             patch.object(lp_up.subprocess, "run", return_value=types.SimpleNamespace(returncode=1, stdout=b"", stderr=b"err")):
            self.assertIsNone(lp_up._render_extract_with_playwright("https://example.com"))

        # Upgrade progression: weak primary -> retry wins -> local extractor merges -> rendered fills cover.
        weak_html = "<html><title>Home</title></html>"
        better_html = "<html><title>Better Title</title><meta name='description' content='Nice'></html>"
        calls = iter([
            types.SimpleNamespace(returncode=0, stdout=weak_html, stderr=""),
            types.SimpleNamespace(returncode=0, stdout=better_html, stderr=""),
        ])
        with patch.object(lp_up, "fetch_lightpanda_html", side_effect=lambda *a, **kw: next(calls)), \
             patch.object(lp_up, "_run_local_extractor", return_value={"metadata": {"description": "Local"}, "html": better_html + " extra"}), \
             patch.object(lp_up, "_render_extract_with_playwright", return_value={"metadata": {"coverUrl": "https://img/cover.jpg"}, "html": better_html + " extra rendered"}):
            res, html, meta, used_retry, used_rendered, used_local = lp_up._fetch_with_upgrade("https://example.com/p")
            self.assertEqual(res.returncode, 0)
            self.assertTrue((used_retry, used_local, used_rendered) == (True, True, True))
            self.assertEqual(meta.get("coverUrl"), "https://img/cover.jpg")
            self.assertIn("rendered", html)

        # Failed primary recovers cleanly through local extractor.
        with patch.object(lp_up, "fetch_lightpanda_html", return_value=types.SimpleNamespace(returncode=1, stdout="", stderr="fail")), \
             patch.object(lp_up, "_run_local_extractor", return_value={"metadata": {"title": "Recovered Title", "coverUrl": "https://img/c.png", "description": "Long enough description"}, "html": "<html>recovered</html>"}), \
             patch.object(lp_up, "_render_extract_with_playwright", return_value=None):
            res, html, meta, used_retry, used_rendered, used_local = lp_up._fetch_with_upgrade("https://example.com/r")
            self.assertEqual(res.returncode, 0)
            self.assertTrue(used_local)
            self.assertFalse(used_retry)
            self.assertEqual(html, "<html>recovered</html>")


def json_bytes(obj):
    import json
    return json.dumps(obj).encode("utf-8")


class WatchFusionModesContractsTest(unittest.TestCase):
    def test_request_state_pid_ownership_and_mode_switching(self):
        self.assertEqual(wf_modes._normalize("remote"), "cloudflare")
        self.assertEqual(wf_modes._normalize("LAN"), "lan")
        self.assertEqual(wf_modes._normalize("bogus"), "")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tool_root = root / "tools" / "WatchFusion"
            runtime_dir = tool_root / ".runtime"
            runtime_dir.mkdir(parents=True)
            (tool_root / "scripts").mkdir(parents=True)
            bat = tool_root / "scripts" / "START-WATCHFUSION-REMOTE.bat"
            bat.write_text("@echo off\n", encoding="utf-8")

            with patch.object(wf_modes, "_root", return_value=root):
                wf_modes._write_request("lan")
                self.assertEqual(wf_modes._read_request()["mode"], "lan")

                # Owned PID is killed; unrelated PID is never killed.
                owned_pid = runtime_dir / "server.pid"
                owned_pid.write_text("1234", encoding="utf-8")
                foreign_pid = runtime_dir / "cloudflared.pid"
                foreign_pid.write_text("9999", encoding="utf-8")
                (runtime_dir / "remote-url.txt").write_text("https://x", encoding="utf-8")

                killed = []
                fake_proc = types.SimpleNamespace(poll=lambda: None, terminate=lambda: killed.append("proc"))
                wf_modes._MODE_PROCESS = fake_proc
                self.addCleanup(lambda: setattr(wf_modes, "_MODE_PROCESS", None))

                def fake_cmdline(pid):
                    return f"node {tool_root}\\server.js" if pid == 1234 else "notepad.exe"

                with patch.object(wf_modes.os, "name", "nt"), \
                     patch.object(wf_modes, "_pid_command_line", side_effect=fake_cmdline), \
                     patch.object(wf_modes, "_taskkill", side_effect=lambda p: killed.append(p) or True):
                    wf_modes.stop_remote_helpers()
                self.assertEqual(killed, ["proc", 1234])
                self.assertFalse((runtime_dir / "remote-url.txt").exists())

                # decorate_status handles pending, matched, expired, and exited remote launcher.
                wf_modes._write_request("lan")
                pending = wf_modes.decorate_status({"running": True, "exposureMode": "local"})
                self.assertTrue(pending["exposurePending"])
                self.assertEqual(pending["requestedExposureMode"], "lan")

                matched = wf_modes.decorate_status({"running": True, "exposureMode": "lan"})
                self.assertNotIn("exposurePending", matched)
                self.assertEqual(wf_modes._read_request(), {})

                wf_modes._request_path().write_text('{"mode":"lan","at":1}', encoding="utf-8")
                expired = wf_modes.decorate_status({"running": False, "exposureMode": "local"})
                self.assertNotIn("exposurePending", expired)

                wf_modes._write_request("cloudflare")
                wf_modes._MODE_PROCESS = types.SimpleNamespace(poll=lambda: 1)
                exited = wf_modes.decorate_status({"running": True, "exposureMode": "local"})
                self.assertIn("exited", exited["message"])
                wf_modes._MODE_PROCESS = None

                # apply_request routes invalid, local, lan, and cloudflare modes cleanly.
                with patch.object(wf_modes.watchfusion_control, "get_status", return_value={"running": True, "exposureMode": "local"}), \
                     patch.object(wf_modes.watchfusion_control, "stop_server") as stop_mock, \
                     patch.object(wf_modes.watchfusion_control, "start_server", return_value={"ok": True, "running": True, "exposureMode": "lan"}) as start_mock:
                    bad = wf_modes.apply_request({"mode": "invalid"})
                    self.assertFalse(bad["ok"])
                    lan_res = wf_modes.apply_request({"mode": "lan"})
                    self.assertTrue(lan_res["ok"])
                    stop_mock.assert_called_once()
                    start_mock.assert_called_once_with(host="0.0.0.0")

                with patch.object(wf_modes.os, "name", "nt"), \
                     patch.object(wf_modes.watchfusion_control, "get_status", return_value={"running": False, "exposureMode": "local"}), \
                     patch.object(wf_modes.subprocess, "Popen", return_value=types.SimpleNamespace(poll=lambda: None, terminate=lambda: None)):
                    cf_res = wf_modes.apply_request({"mode": "remote"})
                    self.assertTrue(cf_res["ok"])
                    self.assertEqual(cf_res["state"], "starting")


class WorldBookWorkspaceLayerContractsTest(unittest.TestCase):
    def test_workspace_paths_readers_docx_listing_search_and_external_openers(self):
        rt = load_wb_runtime()
        prev_root = rt["CONFIG"].get("rootPath")
        self.addCleanup(lambda: rt["CONFIG"].__setitem__("rootPath", prev_root))

        rt["CONFIG"]["rootPath"] = ""
        with self.assertRaises(ValueError):
            rt["configured_root"]()

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            rt["CONFIG"]["rootPath"] = str(ws / "missing")
            with self.assertRaises(FileNotFoundError):
                rt["configured_root"]()

            file_as_root = ws / "not-dir.txt"
            file_as_root.write_text("x", encoding="utf-8")
            rt["CONFIG"]["rootPath"] = str(file_as_root)
            with self.assertRaises(NotADirectoryError):
                rt["configured_root"]()

            rt["CONFIG"]["rootPath"] = str(ws)
            with self.assertRaises(PermissionError):
                rt["resolve_relative"]("../outside.txt")

            sub = ws / "Chapters"
            sub.mkdir()
            (ws / ".hidden").mkdir()
            (ws / ".hidden" / "secret_match.md").write_text("skip", encoding="utf-8")
            note = sub / "chapter_one.md"
            note.write_text("Hello World Book", encoding="utf-8")
            utf16_note = sub / "utf16.txt"
            utf16_note.write_bytes("UTF16 text".encode("utf-16"))
            bin_file = sub / "blob.bin"
            bin_file.write_bytes(b"\x00\x01\x02")

            # Valid DOCX extraction including tabs and line breaks + invalid DOCX error.
            good_docx = sub / "draft.docx"
            doc_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:p><w:r><w:t>LineA</w:t><w:tab/><w:t>Col2</w:t><w:br/><w:t>LineB</w:t></w:r></w:p></w:body>'
                '</w:document>'
            )
            with zipfile.ZipFile(good_docx, "w") as zf:
                zf.writestr("word/document.xml", doc_xml)
            bad_docx = sub / "corrupt.docx"
            bad_docx.write_bytes(b"not a zip")

            text, editable, kind = rt["read_supported_file"](note)
            self.assertEqual((text, editable, kind), ("Hello World Book", True, "text"))
            self.assertEqual(rt["read_text_file"](utf16_note), "UTF16 text")
            dtext, dedit, dkind = rt["read_supported_file"](good_docx)
            self.assertEqual((dtext, dedit, dkind), ("LineA\tCol2\nLineB", False, "docx"))
            with self.assertRaises(ValueError):
                rt["read_supported_file"](bad_docx)
            with self.assertRaises(ValueError):
                rt["read_supported_file"](bin_file)

            entries = rt["list_directory"]("")
            self.assertEqual(entries[0]["kind"], "folder")
            with self.assertRaises(NotADirectoryError):
                rt["list_directory"]("Chapters/chapter_one.md")

            self.assertEqual(rt["search_workspace"]("   "), [])
            found = rt["search_workspace"]("chapter")
            self.assertTrue(any(e["relativePath"] == "Chapters/chapter_one.md" for e in found))
            self.assertEqual(rt["search_workspace"]("secret_match"), [])

            # Platform opener & reveal branches (fully mocked, no GUI launched).
            with patch.object(os, "name", "nt"), patch.object(os, "startfile", create=True) as sf_mock, \
                 patch.object(subprocess, "Popen") as popen_mock:
                rt["open_external"](note)
                sf_mock.assert_called_once_with(str(note))
                rt["reveal_external"](note)
                rt["reveal_external"](sub)
                self.assertEqual(popen_mock.call_count, 2)

            with patch.object(os, "name", "posix"), patch.object(subprocess, "Popen") as popen_mock:
                prev_plat = rt["sys_platform"]
                rt["sys_platform"] = lambda: "darwin"
                try:
                    rt["open_external"](note)
                    rt["reveal_external"](note)
                    rt["reveal_external"](sub)
                    rt["sys_platform"] = lambda: "linux"
                    rt["open_external"](note)
                    rt["reveal_external"](note)
                finally:
                    rt["sys_platform"] = prev_plat
                self.assertEqual(popen_mock.call_count, 5)


if __name__ == "__main__":
    unittest.main()
