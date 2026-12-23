"""Offline Lightpanda renderer cookie contract; no file, browser or provider access."""
import base64
import copy
import json
import unittest
from unittest.mock import patch

from server_modules import lightpanda_runtime as runtime


URL = "https://sub.example.invalid/path"


def decode(encoded):
    return json.loads(base64.b64decode(encoded)) if encoded else []


class LightpandaCookieContract(unittest.TestCase):
    def test_normalized_map_and_list_preserve_explicit_scope_and_attributes(self):
        entries = [
            ({"session": "synthetic"}, {
                "name": "session", "value": "synthetic", "domain": "sub.example.invalid",
                "path": "/", "secure": True, "httpOnly": False,
            }),
            ([{"name": "session", "value": "synthetic", "domain": ".example.invalid",
               "path": "/private", "secure": True, "httpOnly": True,
               "sameSite": "Lax", "expires": 1893456000}], {
                "name": "session", "value": "synthetic", "domain": ".example.invalid",
                "path": "/private", "secure": True, "httpOnly": True,
                "sameSite": "Lax", "expires": 1893456000,
            }),
        ]
        for raw, expected in entries:
            with self.subTest(raw=type(raw).__name__), patch.object(
                runtime, "_load_local_cookie_config", return_value={"cookies": {"example.invalid": raw}}
            ):
                self.assertEqual(decode(runtime._cookies_base64_for_target(URL)), [expected])
                self.assertEqual(runtime._cookie_dict_for_requests(URL), {"session": "synthetic"})
                self.assertIn("url", runtime._cookies_for_target(URL)[0])

    def test_domain_path_projection_copies_rows_without_widening_other_inputs(self):
        valid = {"name": "a", "value": "1", "domain": "sub.example.invalid", "path": "/p", "url": URL}
        url_only = {"name": "b", "value": "2", "url": URL}
        incomplete = {"name": "c", "value": "3", "domain": "sub.example.invalid", "url": URL}
        malformed = {"name": "d", "value": "4", "domain": "https://example.invalid", "path": "/", "url": URL}
        bad_path = {"name": "e", "value": "5", "domain": "sub.example.invalid", "path": "relative", "url": URL}
        rows = [valid, url_only, incomplete, malformed, bad_path]
        before = copy.deepcopy(rows)
        with patch.object(runtime, "_cookies_for_target", return_value=rows):
            expected = [{key: value for key, value in valid.items() if key != "url"}, *rows[1:]]
            self.assertEqual(decode(runtime._cookies_base64_for_target(URL)), expected)
            self.assertEqual(rows, before)
        with patch.object(runtime, "_cookies_for_target", return_value=[]):
            self.assertEqual(runtime._cookies_base64_for_target(URL), "")


if __name__ == "__main__":
    unittest.main()
