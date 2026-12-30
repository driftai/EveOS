"""Behavioural contracts for server lines the DEX usefulness sample showed no
existing check would notice if they were removed."""
import io
import importlib.util
import json
import threading
from contextlib import ExitStack
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler
from unittest.mock import patch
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


class PopupBridgeRouteContracts(unittest.TestCase):
    def test_native_popup_bridge_routes_and_refuses_out_of_scope_proxy(self):
        spec = importlib.util.spec_from_file_location(
            "eveos_popup_bridge_contract", ROOT / "server/bridges/popup-bridge.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        calls = []

        def endpoint(name):
            def handle(handler, query):
                calls.append((name, query))
                handler.send_json({"route": name, "query": query})
            return handle

        # Real local HTTP parser, CORS, dispatch and response; only external
        # providers are replaced, so no actual network request leaves loopback.
        with ExitStack() as stack:
            for owner, attr, label in (
                (module.proxy, "handle_proxy_request", "proxy-get"),
                (module.proxy, "handle_proxy_post_request", "proxy-post"),
                (module.wikipedia, "handle_wikipedia_search", "search"),
                (module.popup_viewer, "handle_popup_view", "view"),
                (module.popup_viewer, "handle_popup_resource_request", "resource"),
            ):
                stack.enter_context(patch.object(owner, attr, endpoint(label)))
            with module.ReusableThreadingTCPServer(("127.0.0.1", 0), module.BridgeHandler) as server:
                port = server.server_address[1]
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                opener = build_opener(ProxyHandler({}))

                def request(path, method="GET", origin="null"):
                    req = Request(f"http://127.0.0.1:{port}{path}", method=method,
                                  headers={"Origin": origin}, data=b"" if method == "POST" else None)
                    try:
                        response = opener.open(req, timeout=3)
                    except HTTPError as error:
                        response = error
                    with response:
                        data = response.read()
                        return response.status, response.headers, json.loads(data) if data else None

                try:
                    code, headers, status = request("/api/status")
                    self.assertEqual(code, 200)
                    self.assertEqual(headers["Access-Control-Allow-Origin"], "null")
                    self.assertEqual(status["bridgePort"], port)
                    self.assertEqual(status["service"], "popup-bridge")
                    self.assertTrue(status["wikimediaTransport"])
                    self.assertEqual(set(status["capabilities"]),
                                     {"popup-view", "popup-resource", "wikimedia-proxy", "wikipedia-search"})
                    code, headers, _ = request("/api/proxy", "OPTIONS")
                    self.assertEqual(code, 204)
                    self.assertIn("POST", headers["Access-Control-Allow-Methods"])
                    _, headers, _ = request("/api/status", origin="https://unrelated.example")
                    self.assertIsNone(headers["Access-Control-Allow-Origin"])

                    valid = "https://en.wikipedia.org/w/api.php"
                    query = "?" + urlencode({"url": valid})
                    self.assertEqual(request("/api/proxy" + query)[2]["route"], "proxy-get")
                    self.assertEqual(request("/api/proxy" + query, "POST")[2]["route"], "proxy-post")
                    self.assertEqual(request("/api/wikipedia/search?q=Example")[2],
                                     {"route": "search", "query": {"q": ["Example"]}})
                    self.assertEqual(request("/api/popup-view/item" + query)[2]["route"], "view")
                    self.assertEqual(request("/api/popup-resource" + query)[2]["route"], "resource")
                    self.assertEqual(request("/api/popup-resource/item" + query, "POST")[2]["route"], "resource")
                    self.assertEqual(calls[0], ("proxy-get", {"url": [valid]}))

                    before = len(calls)
                    for method in ("GET", "POST"):
                        for target in ("", "https://wikipedia.org.example/"):
                            suffix = "?" + urlencode({"url": target}) if target else ""
                            code, _, body = request("/api/proxy" + suffix, method)
                            self.assertEqual(code, 403)
                            self.assertIn("only proxies", body["error"])
                        self.assertEqual(request("/unknown", method)[0], 404)
                    self.assertEqual(len(calls), before, "rejected routes never reach providers")
                finally:
                    server.shutdown()
                    worker.join(timeout=3)

class BufferedProxyResponseContracts(unittest.TestCase):
    def test_buffered_wikimedia_gzip_has_decoded_body_length(self):
        import gzip
        from server_modules import proxy

        body = json.dumps({"results": ["synthetic wiki title"] * 80}).encode("utf-8")
        wire = gzip.compress(body)

        class Upstream:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return wire
            def getheader(self, name, default=None):
                fields = {"Content-Encoding": "gzip", "Content-Type": "application/json",
                          "Content-Length": str(len(wire))}
                return fields.get(name, default)

        class Handler(_Handler):
            def __init__(self):
                super().__init__(b"")
                self.response_headers = {}
            def send_header(self, key, value): self.response_headers[key] = str(value)

        handler = Handler()
        opener = type("SyntheticOpener", (), {"open": lambda *a, **kw: Upstream()})()
        with patch.object(proxy, "validate_proxy_target", return_value=(True, "")),              patch.object(proxy, "_throttle_wikimedia_request"),              patch.object(proxy, "build_public_opener", return_value=opener):
            proxy.handle_proxy_request(handler, {"url": ["https://en.wikipedia.org/w/api.php"]})
        self.assertEqual(handler.statuses, [200])
        self.assertEqual(handler.wfile.getvalue(), body)
        self.assertNotEqual(len(wire), len(body))
        self.assertEqual(handler.response_headers["Content-Length"], str(len(body)))
        self.assertNotIn("Content-Encoding", handler.response_headers)

    def test_wikimedia_inline_retry_respects_http_date_and_long_wait_refusal(self):
        from email.utils import formatdate
        from server_modules import proxy
        now = 1700000000
        target = "https://en.wikipedia.org/w/api.php"
        small_date = formatdate(now + 3, usegmt=True)

        class Successful:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return b'{}'
            def getheader(self, name, default=None):
                return {"Content-Type": "application/json", "Content-Length": "2"}.get(name, default)

        def handle(retry_after):
            calls, sleeps = [], []
            def open_request(*args, **kwargs):
                calls.append(True)
                if len(calls) == 1:
                    raise HTTPError(target, 429, "Too Many Requests",
                                    {"Retry-After": retry_after}, io.BytesIO(b"limited"))
                return Successful()
            handler = _Handler(b"")
            opener = type("SyntheticOpener", (), {"open": staticmethod(open_request)})()
            with (patch.object(proxy, "validate_proxy_target", return_value=(True, "")),
                  patch.object(proxy, "_throttle_wikimedia_request"),
                  patch.object(proxy, "build_public_opener", return_value=opener),
                  patch.object(proxy.time, "time", return_value=now),
                  patch.object(proxy.time, "sleep", side_effect=sleeps.append)):
                proxy.handle_proxy_request(handler, {"url": [target]})
            return handler.statuses, calls, sleeps

        self.assertEqual(handle(small_date), ([200], [True, True], [3.0]))
        self.assertEqual(handle("2"), ([200], [True, True], [2.0]))
        for value in ("86400", "inf", formatdate(now + 86400, usegmt=True)):
            self.assertEqual(handle(value), ([429], [True], []),
                             "Long or invalid backoffs must return 429 without retrying early")

if __name__ == "__main__":
    unittest.main()
