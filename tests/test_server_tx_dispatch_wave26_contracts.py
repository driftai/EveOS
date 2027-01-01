import io
import json
import sys
import threading
import unittest
from contextlib import contextmanager
from email.message import Message
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server_modules import eve_state_store_transaction_dispatch as tx_disp
from server_modules.eve_state_store_detached import FIELD as DETACHED_FIELD
from server_modules.eve_state_store_transaction import StaleGeneration, UncertainTransaction
from server_modules.eve_state_store_transaction_service import GENERATION_HEADER


class FakeConn:
    def __init__(self, timeout=10.0):
        self.timeout = timeout
        self.timeouts = []

    def gettimeout(self):
        return self.timeout

    def settimeout(self, value):
        self.timeout = value
        self.timeouts.append(value)


class FakeHandler:
    def __init__(self, body=b"", headers=None, read_error=None):
        self.headers = Message()
        for key, value in (headers or []):
            self.headers.add_header(key, value)
        self._body = body
        self._read_error = read_error
        self.rfile = self._make_rfile(body, read_error)
        self.wfile = io.BytesIO()
        self.connection = FakeConn()
        self.close_connection = False
        self.status_code = None
        self.sent_headers = []

    @staticmethod
    def _make_rfile(body, read_error):
        buf = io.BufferedReader(io.BytesIO(body))
        if read_error is not None:
            orig_read1 = buf.read1

            def broken_read1(size=-1):
                raise read_error

            buf.read1 = broken_read1
            buf.read = broken_read1
        return buf

    def send_response(self, status):
        self.status_code = int(status)

    def send_header(self, k, v):
        self.sent_headers.append((k, v))

    def end_headers(self):
        pass

    def response_json(self):
        return json.loads(self.wfile.getvalue().decode("utf-8"))


class FakeFacade:
    def __init__(self):
        self.default = Path("/default/store")
        self.ready_err = None
        self.load_result = ({"ok": True}, {"generation": "g1"})
        self.sel_err = None
        self.switch_err = None
        self.switch_calls = []
        self.switch_observation = {"generation": "g2"}

    def ready(self):
        if self.ready_err:
            raise self.ready_err

    def load(self):
        return self.load_result

    @contextmanager
    def selection_operation(self):
        if self.sel_err:
            raise self.sel_err
        yield

    def switch(self, value, create_if_missing=False, expected=None):
        self.switch_calls.append((value, create_if_missing, expected))
        if self.switch_err:
            raise self.switch_err
        return Path("/active/root")

    def selected(self):
        return {"requestedPath": "/active/root"}


class TestTxDispatchWave26Contracts(unittest.TestCase):
    def test_legacy_startup_repair_and_fallback(self):
        persisted = []
        set_calls = []
        logger = mock.Mock()
        tx_disp.legacy_startup(
            load=lambda: ("/saved", True),
            select=lambda p, create_if_missing, persist: Path(p),
            persist=lambda root, requested_path: persisted.append((root, requested_path)),
            set_paths=lambda d: set_calls.append(d),
            default=Path("/def"),
            logger=logger,
        )
        self.assertEqual(len(persisted), 1)
        self.assertEqual(set_calls, [])

        tx_disp.legacy_startup(
            load=lambda: (_ for _ in ()).throw(RuntimeError("corrupt")),
            select=lambda *a, **k: None,
            persist=lambda *a, **k: None,
            set_paths=lambda d: set_calls.append(d),
            default=Path("/def"),
            logger=logger,
        )
        self.assertEqual(set_calls, [Path("/def")])
        logger.warning.assert_called_once()

    def test_hold_unread_post_drains_valid_and_skips_invalid(self):
        h = FakeHandler(body=b"123456", headers=[("Content-Length", "6")])
        self.assertTrue(tx_disp._hold_unread_post(h, 503, "STORAGE_HELD"))
        self.assertTrue(h.close_connection)
        self.assertEqual(h.status_code, 503)
        self.assertEqual(h.response_json()["code"], "STORAGE_HELD")
        self.assertEqual(h.rfile.read(), b"")

        h_err = FakeHandler(body=b"abc", headers=[("Content-Length", "3")], read_error=OSError("boom"))
        self.assertTrue(tx_disp._hold_unread_post(h_err, 400, "INVALID_SELECTION"))
        self.assertEqual(h_err.response_json()["code"], "INVALID_SELECTION")
        self.assertEqual(h_err.connection.timeout, 10.0)

        h_big = FakeHandler(body=b"x", headers=[("Content-Length", str(70 * 1024 * 1024))])
        tx_disp._hold_unread_post(h_big, 400, "TOO_BIG")
        self.assertEqual(h_big.connection.timeouts, [])

    def test_dispatch_get_representation_selection_and_legacy_hold(self):
        lock = threading.Lock()
        facade = FakeFacade()
        api_calls = []
        deps = lambda: {"get_active_store_root": lambda: Path("/store")}
        api = lambda h, p, q, d: (api_calls.append(p), True)[1]

        # tlo/agent short-circuit and progress bypass
        self.assertTrue(tx_disp.dispatch_get(FakeHandler(), "/x", "", facade, lock, lambda *a: True, lambda *a: False, api, deps))
        self.assertTrue(tx_disp.dispatch_get(FakeHandler(), "/api/eve-state/modular/progress", "", facade, lock, lambda *a: False, lambda *a: False, api, deps))
        self.assertEqual(api_calls, ["/api/eve-state/modular/progress"])

        # Detached representation opt-in gate
        facade.load_result = ({DETACHED_FIELD: {"v": 1}}, {"generation": "g1"})
        h_v1 = FakeHandler()
        tx_disp.dispatch_get(h_v1, "/api/eve-state/modular/load", "", facade, lock, lambda *a: False, lambda *a: False, api, deps)
        self.assertEqual(h_v1.status_code, 409)
        self.assertEqual(h_v1.response_json()["code"], "STORE_REPRESENTATION_UNSUPPORTED")

        h_v2 = FakeHandler(headers=[("X-Eve-Store-Representation", "2")])
        tx_disp.dispatch_get(h_v2, "/api/eve-state/modular/load", "", facade, lock, lambda *a: False, lambda *a: False, api, deps)
        self.assertEqual(h_v2.status_code, 200)
        self.assertTrue(h_v2.response_json()["ok"])

        # Disallowed endpoint / query held, ready failure -> 503, selection_operation ok & error
        h_held = FakeHandler()
        tx_disp.dispatch_get(h_held, "/api/eve-state/modular/unknown", "", facade, lock, lambda *a: False, lambda *a: False, api, deps)
        self.assertEqual(h_held.response_json()["code"], "OPERATION_HELD")

        tx_disp.dispatch_get(FakeHandler(), "/api/eve-state/modular/status", "", facade, lock, lambda *a: False, lambda *a: False, api, deps)
        self.assertIn("/api/eve-state/modular/status", api_calls)

        facade.sel_err = RuntimeError("uncertain")
        h_sel = FakeHandler()
        tx_disp.dispatch_get(h_sel, "/api/eve-state/modular/path", "", facade, lock, lambda *a: False, lambda *a: False, api, deps)
        self.assertEqual(h_sel.status_code, 503)
        facade.sel_err = None

        facade.ready_err = RuntimeError("not ready")
        h_nr = FakeHandler()
        tx_disp.dispatch_get(h_nr, "/api/eve-state/modular/load", "", facade, lock, lambda *a: False, lambda *a: False, api, deps)
        self.assertEqual(h_nr.response_json()["code"], "STORAGE_HELD")

        # Legacy store held when facade is None
        with mock.patch("server_modules.eve_state_store_transaction_service.has_transaction_ownership", return_value=True):
            h_leg = FakeHandler()
            tx_disp.dispatch_get(h_leg, "/api/eve-state/modular/load", "", None, lock, lambda *a: False, lambda *a: False, api, deps)
            self.assertEqual(h_leg.response_json()["code"], "TRANSACTION_REQUIRED")
        with mock.patch("server_modules.eve_state_store_transaction_service.has_transaction_ownership", side_effect=OSError("io")):
            self.assertTrue(tx_disp._legacy_store_held(deps))

    def test_dispatch_post_path_validation_and_errors(self):
        lock = threading.Lock()
        facade = FakeFacade()
        deps = lambda: {"get_active_store_root": lambda: Path("/store")}
        api = lambda h, p, d: True

        def post_json(path, obj, headers=None):
            raw = json.dumps(obj).encode("utf-8") if not isinstance(obj, bytes) else obj
            hdrs = [("Content-Length", str(len(raw)))] + list(headers or [])
            h = FakeHandler(body=raw, headers=hdrs)
            tx_disp.dispatch_post(h, path, facade, lock, lambda *a: False, lambda *a: False, api, deps)
            return h

        # Ready failure
        facade.ready_err = RuntimeError("down")
        self.assertEqual(post_json("/api/eve-state/modular/path", {"path": ""}).response_json()["code"], "STORAGE_HELD")
        facade.ready_err = None

        # Bad framing / bad JSON / missing & duplicate generation / invalid payload fields
        h_nf = FakeHandler(body=b"{}", headers=[("Transfer-Encoding", "chunked")])
        tx_disp.dispatch_post(h_nf, "/api/eve-state/modular/path", facade, lock, lambda *a: False, lambda *a: False, api, deps)
        self.assertEqual(h_nf.response_json()["code"], "INVALID_SELECTION")
        self.assertEqual(post_json("/api/eve-state/modular/path", b"{bad").response_json()["code"], "INVALID_SELECTION")
        self.assertEqual(post_json("/api/eve-state/modular/path", {"path": ""}).response_json()["code"], "GENERATION_REQUIRED")
        self.assertEqual(post_json("/api/eve-state/modular/path", {"path": ""}, [(GENERATION_HEADER, "g1"), (GENERATION_HEADER, "g2")]).response_json()["code"], "INVALID_GENERATION")
        self.assertEqual(post_json("/api/eve-state/modular/path", {"path": "", "extra": 1}, [(GENERATION_HEADER, "g1")]).response_json()["code"], "INVALID_SELECTION")

        # Valid default path switch + error branches
        h_ok = post_json("/api/eve-state/modular/path", {"path": "<default>", "createIfMissing": True}, [(GENERATION_HEADER, "g1")])
        self.assertEqual(h_ok.status_code, 200)
        self.assertEqual(facade.switch_calls[-1][0], facade.default)

        for err, expected_code in [
            (StaleGeneration("stale"), "STALE_GENERATION"),
            (UncertainTransaction("unc"), "STORAGE_HELD"),
            (ValueError("bad"), "SELECTION_HELD"),
        ]:
            facade.switch_err = err
            h_e = post_json("/api/eve-state/modular/path", {"path": "/custom"}, [(GENERATION_HEADER, "g1")])
            self.assertEqual(h_e.response_json()["code"], expected_code)
        facade.switch_err = None

        # Unknown modular POST held; legacy POST held when facade is None
        self.assertEqual(post_json("/api/eve-state/modular/other", {}).response_json()["code"], "OPERATION_HELD")
        with mock.patch("server_modules.eve_state_store_transaction_service.has_transaction_ownership", return_value=True):
            h_lp = FakeHandler(body=b"{}", headers=[("Content-Length", "2")])
            tx_disp.dispatch_post(h_lp, "/api/eve-state/modular/save", None, lock, lambda *a: False, lambda *a: False, api, deps)
            self.assertEqual(h_lp.response_json()["code"], "TRANSACTION_REQUIRED")

    def test_dispatch_snapshot_all_four_modes_and_errors(self):
        facade = FakeFacade()

        def call_snap(path, payload, headers=None):
            raw = json.dumps(payload).encode("utf-8") if not isinstance(payload, bytes) else payload
            hdrs = [("Content-Length", str(len(raw)))] + list(headers or [])
            h = FakeHandler(body=raw, headers=hdrs)
            tx_disp.dispatch_snapshot(h, path, facade)
            return h

        self.assertEqual(call_snap("/api/eve-state/modular/selection-review", b"bad").response_json()["code"], "INVALID_SNAPSHOT_REQUEST")
        self.assertEqual(call_snap("/api/eve-state/modular/selection-review", {"mode": "wrong", "layer": "store"}).response_json()["code"], "OPERATION_HELD")
        self.assertEqual(call_snap("/api/eve-state/modular/selection-review", {"mode": "review-selection-v1", "layer": "store"}).response_json()["code"], "GENERATION_REQUIRED")
        self.assertEqual(call_snap("/api/eve-state/modular/selection-review", {"mode": "review-selection-v1", "layer": "store"}, [(GENERATION_HEADER, "a"), (GENERATION_HEADER, "b")]).response_json()["code"], "INVALID_GENERATION")

        gen = [(GENERATION_HEADER, "g1")]
        with mock.patch("server_modules.eve_state_store_snapshot.review_selection", return_value={"reviewed": True}), \
             mock.patch("server_modules.eve_state_store_snapshot.commit_reviewed_selection", return_value={"committed": True}), \
             mock.patch("server_modules.eve_state_store_snapshot.backup_snapshot", return_value={"backedUp": True}), \
             mock.patch("server_modules.eve_state_store_snapshot.restore_snapshot", return_value={"restored": True}):
            self.assertTrue(call_snap("/api/eve-state/modular/selection-review", {"mode": "review-selection-v1", "layer": "store", "targetPath": "/t"}, gen).response_json()["reviewed"])
            self.assertTrue(call_snap("/api/eve-state/modular/selection-commit", {"mode": "commit-selection-v1", "layer": "store", "targetPath": "/t", "targetFingerprint": "fp", "confirmed": True}, gen).response_json()["committed"])
            self.assertTrue(call_snap("/api/eve-state/modular/backup-layer", {"mode": "exact-snapshot-v1", "layer": "store", "destinationPath": "/dst", "overwrite": False}, gen).response_json()["backedUp"])
            self.assertTrue(call_snap("/api/eve-state/modular/import-layer", {"mode": "exact-snapshot-v1", "layer": "store", "sourcePath": "/src", "sourceFingerprint": "fp", "replaceExisting": True}, gen).response_json()["restored"])
            # Validation errors -> SNAPSHOT_HELD
            self.assertEqual(call_snap("/api/eve-state/modular/selection-commit", {"mode": "commit-selection-v1", "layer": "store", "targetPath": "/t", "targetFingerprint": "fp", "confirmed": False}, gen).response_json()["code"], "SNAPSHOT_HELD")
            self.assertEqual(call_snap("/api/eve-state/modular/backup-layer", {"mode": "exact-snapshot-v1", "layer": "store", "destinationPath": "/dst", "overwrite": True}, gen).response_json()["code"], "SNAPSHOT_HELD")
            self.assertEqual(call_snap("/api/eve-state/modular/import-layer", {"mode": "exact-snapshot-v1", "layer": "store", "sourcePath": "/src", "sourceFingerprint": "fp", "replaceExisting": False}, gen).response_json()["code"], "SNAPSHOT_HELD")

        for exc, code in [
            (StaleGeneration("s"), "STALE_GENERATION"),
            (UncertainTransaction("u"), "STORAGE_HELD"),
            (RuntimeError("boom"), "STORAGE_HELD"),
        ]:
            with mock.patch("server_modules.eve_state_store_snapshot.review_selection", side_effect=exc):
                h = call_snap("/api/eve-state/modular/selection-review", {"mode": "review-selection-v1", "layer": "store", "targetPath": "/t"}, gen)
                self.assertEqual(h.response_json()["code"], code)


if __name__ == "__main__":
    unittest.main()
