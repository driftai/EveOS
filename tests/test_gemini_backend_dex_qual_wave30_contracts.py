"""Behavioral contracts for gemini-backend server modules & DEX qualification/browser evidence."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DEX_DIR = ROOT / "tools" / "dex"
GEMINI_ENV_DIR = ROOT / "server" / "gemini-backend" / "environment_setup"
GEMINI_INT_DIR = ROOT / "server" / "gemini-backend" / "interactions"
for p in (DEX_DIR, GEMINI_ENV_DIR, GEMINI_INT_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import browser_execution_evidence as bee
import qualification_log_evidence as qle


class GeminiBackendHttpAndTextBrainContracts(unittest.TestCase):
    def test_environment_http_server_fallback_and_port_handling(self):
        # Load http_server.py cleanly with stubbed signal registration
        spec = importlib.util.spec_from_file_location("gb_http_server_w30", GEMINI_ENV_DIR / "http_server.py")
        mod = importlib.util.module_from_spec(spec)
        with mock.patch("signal.signal"):
            spec.loader.exec_module(mod)

        # Port in use and cannot be freed -> returns False
        with mock.patch.object(mod, "is_port_in_use", return_value=True), \
             mock.patch.object(mod, "free_port", return_value=False):
            self.assertFalse(mod.run_server(port=19001, use_https=False))

        # HTTP mode: KeyboardInterrupt stops cleanly and returns True
        fake_sock = mock.Mock()
        fake_httpd = mock.Mock(socket=fake_sock)
        fake_httpd.serve_forever.side_effect = KeyboardInterrupt()
        with mock.patch.object(mod, "is_port_in_use", return_value=False), \
             mock.patch.object(mod, "HTTPServer", return_value=fake_httpd):
            self.assertTrue(mod.run_server(port=19002, use_https=False))
            fake_sock.close.assert_called()

        # HTTPS mode: missing certs falls back to HTTP
        fake_httpd2 = mock.Mock(socket=mock.Mock())
        fake_httpd2.serve_forever.side_effect = KeyboardInterrupt()
        with mock.patch.object(mod, "is_port_in_use", return_value=False), \
             mock.patch.object(mod, "HTTPServer", return_value=fake_httpd2), \
             mock.patch.object(mod, "create_self_signed_cert", return_value=(None, None)):
            self.assertTrue(mod.run_server(port=19003, use_https=True))

        # HTTPS mode: SSL error falls back to HTTP; serve_forever error returns False
        fake_httpd3 = mock.Mock(socket=mock.Mock())
        fake_httpd3.serve_forever.side_effect = RuntimeError("bind fail")
        with mock.patch.object(mod, "is_port_in_use", return_value=False), \
             mock.patch.object(mod, "HTTPServer", return_value=fake_httpd3), \
             mock.patch.object(mod, "create_self_signed_cert", side_effect=OSError("no openssl")):
            self.assertFalse(mod.run_server(port=19004, use_https=True))

    def test_text_brain_handler_contracts(self):
        fake_google = types.ModuleType("google")
        fake_genai = types.ModuleType("google.genai")
        fake_types = types.SimpleNamespace(GenerateContentConfig=lambda **kw: kw)
        fake_genai.types = fake_types
        fake_google.genai = fake_genai
        with mock.patch.dict(sys.modules, {"google": fake_google, "google.genai": fake_genai}):
            from main_server_files.text_brain import text_brain_handler as tbh

            sent = []
            class FakeMon:
                async def safe_send(self, raw):
                    sent.append(json.loads(raw))

            # Empty text error
            asyncio.run(tbh.handle_text_brain_request({"requestId": "r0", "text": "  "}, FakeMon(), None))
            self.assertEqual(sent[-1]["type"], "text_brain_error")

            # Missing client error
            asyncio.run(tbh.handle_text_brain_request({"requestId": "r1", "text": "hi"}, FakeMon(), None))
            self.assertEqual(sent[-1]["type"], "text_brain_error")

            # Full happy-path response with history, context, usage metadata
            usage_meta = types.SimpleNamespace(
                prompt_token_count=10, candidates_token_count=5,
                cached_content_token_count=2, thoughts_token_count=1, total_token_count=16,
            )
            fake_resp = types.SimpleNamespace(text="  Spoken reply  ", usage_metadata=usage_meta)
            fake_client = types.SimpleNamespace(
                aio=types.SimpleNamespace(
                    models=types.SimpleNamespace(
                        generate_content=mock.AsyncMock(return_value=fake_resp)
                    )
                )
            )
            asyncio.run(tbh.handle_text_brain_request(
                {
                    "requestId": "r2",
                    "text": "Explain DEX",
                    "context": "active workspace",
                    "history": [{"role": "assistant", "text": "prior"}, "skip", {"role": "user", "text": ""}],
                },
                FakeMon(),
                fake_client,
            ))
            self.assertEqual(sent[-1]["type"], "text_brain_response")
            self.assertEqual(sent[-1]["text"], "Spoken reply")
            self.assertEqual(sent[-1]["usage"]["total"], 16)

            # Fallback .parts text extraction when .text raises
            class BlockedResp:
                @property
                def text(self):
                    raise ValueError("blocked")
                parts = [types.SimpleNamespace(text="PartA"), types.SimpleNamespace(text="PartB")]
            self.assertEqual(tbh._extract_text(BlockedResp()), "PartA PartB")
            self.assertEqual(tbh._extract_usage(types.SimpleNamespace()), {"prompt": 0, "output": 0, "total": 0})

    def test_config_manager_initial_handshake_paths(self):
        from main_server_files.websocket_server.session_handler import config_manager as cm

        sent = []
        class FakeMon:
            async def safe_send(self, raw):
                sent.append(json.loads(raw))

        class FakeWS:
            def __init__(self, msgs):
                self._msgs = list(msgs)
            async def recv(self):
                item = self._msgs.pop(0)
                if isinstance(item, Exception):
                    raise item
                return json.dumps(item)

        err_handler = mock.Mock(
            handle_voice_config_timeout=mock.AsyncMock(),
            handle_voice_change_error=mock.AsyncMock(),
        )

        # clear_history -> get_history (with messages) -> close_session -> config
        history_items = [{"role": "user", "content": "hi", "timestamp": "2027-01-01T12:00:00"}]
        ws = FakeWS([
            {"command": "clear_history"},
            {"command": "get_history"},
            {"command": "close_session"},
            {"setup": {"generationConfig": {"speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Aoede"}}}}}},
        ])
        cm.active_sessions["c1"] = {"session": object()}
        with mock.patch.object(cm, "clear_chat_history") as clr, \
             mock.patch.object(cm, "load_chat_history", return_value=history_items), \
             mock.patch.object(cm.asyncio, "sleep", new=mock.AsyncMock()):
            voice, cfg = asyncio.run(cm.handle_initial_config(ws, FakeMon(), err_handler, "c1"))
            clr.assert_called_once()
            self.assertNotIn("c1", cm.active_sessions)
            self.assertIsNotNone(cfg)
            self.assertTrue(any(m.get("is_history") for m in sent))

        # close_session timeout path
        ws_to = FakeWS([{"command": "close_session"}, asyncio.TimeoutError()])
        v2, c2 = asyncio.run(cm.handle_initial_config(ws_to, FakeMon(), err_handler, "c2"))
        self.assertIsNone(v2)
        self.assertIsNone(c2)
        err_handler.handle_voice_config_timeout.assert_awaited()

        # realtime_input race branch + empty history
        ws_rt = FakeWS([{"realtime_input": {"mediaChunks": []}}])
        v3, c3 = asyncio.run(cm.handle_initial_config(ws_rt, FakeMon(), err_handler, "c3"))
        self.assertIn("realtime_input", c3)


class DexQualificationAndBrowserEvidenceContracts(unittest.TestCase):
    def test_qualification_log_evidence_readback_matches_and_comparator(self):
        policies = {
            "fix-a": {"gate": "fast", "marker": "FIXTURE_ALPHA_PASS", "collector": True},
        }
        self.assertEqual(qle.fixture_log_readback(ROOT, None, {"gate": "fast"}, policies)["state"], "UNSEALED_REPORT")
        self.assertEqual(
            qle.fixture_log_readback(ROOT, None, {"gate": "fast", "logSha256": "bad"}, policies)["state"],
            "CONTRADICTED_LOG_SEAL",
        )

        with tempfile.TemporaryDirectory(prefix="qle-w30-") as tmp:
            fake_repo = Path(tmp)
            run_dir = fake_repo / "data/runtime/smoke-results/timed-qualification/affected-20270101T000000000000Z"
            run_dir.mkdir(parents=True)
            report_path = run_dir / "report.json"
            log_path = run_dir / "fast.log"
            cap_sha = "a" * 64
            log_bytes = f"FIXTURE_ALPHA_PASS ok\nDEX_QUALIFICATION_CAPTURE fix-a {cap_sha}\n".encode("utf-8")
            log_path.write_bytes(log_bytes)
            log_pin = qle.sha(log_bytes)

            gate = {
                "gate": "fast",
                "log": log_path.relative_to(fake_repo).as_posix(),
                "logSha256": log_pin,
                "qualificationObservationMarkers": ["FIXTURE_ALPHA_PASS"],
                "qualificationCaptures": [{"fixture": "fix-a", "sha256": cap_sha}],
            }
            res = qle.fixture_log_readback(fake_repo, report_path, gate, policies)
            self.assertEqual(res["state"], "MATCHED_SEALED_GATE_LOG")
            self.assertEqual(res["captures"], {"fix-a": cap_sha})

            # Contradicted tokens
            bad_gate = {**gate, "qualificationObservationMarkers": []}
            self.assertEqual(qle.fixture_log_readback(fake_repo, report_path, bad_gate, policies)["state"], "CONTRADICTED_LOG_TOKENS")

            # Report matching, contract kind & partitioning
            reports = {"p1": ({"fast": ("FIXTURE_ALPHA_PASS",)}, None, "affected", None)}
            readbacks = {"p1": {"fast": res}}
            matches = qle.fixture_report_matches(reports, readbacks, "fix-a", policies["fix-a"])
            self.assertEqual(matches[0]["fixtureLogEvidence"]["reportedCaptureSha256"], cap_sha)
            self.assertEqual(qle.fixture_contract_kind(matches), "VALIDATED_FIXTURE_CONTRACT")
            self.assertEqual(qle.fixture_contract_kind([{"profile": "affected"}]), "REPORTED_FIXTURE_CONTRACT_ONLY")
            conf, rep = qle.partition_fixture_contracts({"a.js": [{"evidenceKind": "VALIDATED_FIXTURE_CONTRACT"}, {"evidenceKind": "REPORTED_FIXTURE_CONTRACT_ONLY"}]})
            self.assertEqual(len(conf["a.js"]), 1)
            self.assertEqual(len(rep["a.js"]), 1)

            # affected_log_comparator
            cmp_fn = qle.affected_log_comparator(None, types.SimpleNamespace(commit=None), types.SimpleNamespace(commit=None))
            st_same, _ = cmp_fn({"qualificationReports": [{"profile": "release"}]}, {"qualificationReports": [{"profile": "release"}]})
            self.assertEqual(st_same, "SAME_INPUTS")
            st_diff, _ = cmp_fn({"qualificationReports": [{"profile": "release"}]}, {"qualificationReports": matches})
            self.assertEqual(st_diff, "DIFFERENT_EVIDENCE_BASIS")
            st_unv, _ = cmp_fn({"qualificationReports": [{"profile": "affected"}]}, {"qualificationReports": matches})
            self.assertEqual(st_unv, "EVIDENCE_READER_UNVERIFIED")

        # combined_named_gate rejects invalid shape
        self.assertEqual(qle.combined_named_gate(ROOT, "a" * 40, Path("r.json"), {"gates": []}), {})

    def test_browser_execution_evidence_outcomes_bom_and_running_text(self):
        # named_outcomes
        raw = json.dumps({
            "lane": "selection-native",
            "status": "QUALIFIED",
            "pageErrors": [],
            "rows": [{"name": "c1", "pass": True}],
            "reload": {"status": "QUALIFIED", "rows": [{"name": "c2", "pass": True}]},
            "hydration": {"reload": {"status": "QUALIFIED", "rows": [{"name": "h1", "pass": True}]}},
            "requestContainment": {"ok": True},
            "initialScriptResponses": [],
        })
        out = bee.named_outcomes(
            raw, "selection-native", ["c1", "c2"], 3,
            containment=lambda r: {"checked": True},
            initial_responses=lambda r: {"routes": 0},
        )
        self.assertEqual(out["phases"]["main"], ["c1"])
        self.assertEqual(out["requestContainment"], {"checked": True})
        self.assertEqual(out["initialScriptResponses"], {"routes": 0})

        # signature_source_pair with exact UTF-8 BOM
        body = "const a = 1;\nconst b = 2;"
        src = b"\xef\xbb\xbf" + body.encode("utf-8")
        obs = {
            "leadingUtf8Signature": True,
            "rawSha256": bee.sha(src),
            "rawBytes": len(src),
            "decodedSha256": bee.sha(src[3:]),
            "independentSameUrlWire": {"status": 200, "media": "text/javascript; charset=utf-8", "size": len(src), "sha256": bee.sha(src)},
            "browserResponse": {"status": 200, "resourceType": "script", "sameMainFrame": True, "digest": bee.sha(src[3:]), "bytes": len(src) - 3},
            "cdp": {
                "sha256": bee.sha(src[3:]), "scriptId": "42", "executionContextId": 1,
                "mainDefaultContext": True, "start": [0, 0], "end": [1, len("const b = 2;")],
                "sourceMap": False, "utf16Length": len(body), "parsedLength": len(body),
                "relation": "EXACT_SINGLE_LEADING_BOM_REMOVAL",
            },
        }
        pair = bee.signature_source_pair(src, obs)
        self.assertEqual(pair["relation"], "EXACT_SINGLE_LEADING_BOM_REMOVAL")

        # running_text handles exact LF and CRLF normalization
        lf = b"a\nb\n"
        crlf = b"a\r\nb\r\n"
        self.assertEqual(bee.running_text(lf, bee.sha(lf)), ("a\nb\n", "a\nb\n"))
        self.assertEqual(bee.running_text(lf, bee.sha(crlf)), ("a\r\nb\r\n", "a\nb\n"))
        with self.assertRaises(ValueError):
            bee.running_text(lf, "0" * 64)

        # historical_browser_fixtures empty & unverified
        earlier = types.SimpleNamespace(summary={})
        self.assertEqual(bee.historical_browser_fixtures(ROOT, earlier, earlier)["state"], "NO_HISTORICAL_BROWSER_FIXTURE")
        earlier2 = types.SimpleNamespace(summary={"producerFixtureEvidence": {"fixtures": [{"x": 1}], "receiptSha256": "a" * 64}})
        self.assertEqual(bee.historical_browser_fixtures(ROOT, earlier2, earlier2)["state"], "ORIGIN_NOT_VERIFIED")


if __name__ == "__main__":
    unittest.main()
