"""Behavioural contracts for server lines the DEX usefulness sample showed no
existing check would notice if they were removed."""
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server_modules import audioflix_provider_file_auth as file_auth  # noqa: E402
from server_modules.eve_state_store_api_post import handle_post_request  # noqa: E402
from server_modules.eve_state_store_transaction import Transaction  # noqa: E402


class _Headers(dict):
    def get_all(self, name):
        return None


class _Handler:
    def __init__(self, body: bytes):
        self.headers = _Headers({"Content-Length": str(len(body))})
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.statuses = []

    def send_response(self, status):
        self.statuses.append(int(status))

    def send_header(self, *_):
        pass

    def end_headers(self):
        pass


class _Deps(dict):
    def __missing__(self, key):
        return lambda *a, **k: {}


class _Logger:
    def exception(self, *_):
        pass


def _save(writer):
    handler = _Handler(b'{"bookmarks": {}}')
    deps = _Deps(logger=_Logger(), write_modular_state=writer)
    handled = handle_post_request(handler, "/api/eve-state/modular/save", deps)
    return handled, handler.statuses


class ServerGapContracts(unittest.TestCase):
    def test_modular_save_reports_handled_after_success_and_failure(self):
        def broken(*_a, **_k):
            raise RuntimeError("disk gone")
        self.assertEqual(_save(lambda *a, **k: {"summary": {"n": 1}}), (True, [200]))
        # A None here lets python-server fall through and answer the same request twice.
        self.assertEqual(_save(broken), (True, [500]))

    def test_private_static_path_matches_only_the_credential_script(self):
        self.assertIs(file_auth.is_private_static_path(str(file_auth.SCRIPT_PATH)), True)
        self.assertIs(file_auth.is_private_static_path(str(ROOT / "EveOS.html")), False)

    def test_transaction_save_announces_every_phase_in_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "store"
            phases = []

            def write(stage):
                stage.mkdir(parents=True, exist_ok=True)
                (stage / "state.json").write_text("{}", encoding="utf-8")
                return {"ok": True}

            result = Transaction(root).save(write, lambda stage: None, phases.append)
            self.assertEqual(result, {"ok": True})
            self.assertEqual(phases, ["intent", "staged", "prepared", "old-moved",
                                      "new-promoted", "verified", "complete"])
            self.assertTrue((root / "state.json").is_file())


if __name__ == "__main__":
    unittest.main()
