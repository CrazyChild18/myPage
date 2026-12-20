"""Exercise the final WebService GET requests without credentials or network access."""

import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit


class TencentRequests(unittest.TestCase):
    def setUp(self):
        from backend import providers

        self.provider = providers
        self.enterContext(
            patch.multiple(
                providers, TENCENT_MAP_SERVICE_KEY="test-key", TENCENT_MAP_SERVICE_SK="test-secret"
            )
        )
        self.read = self.enterContext(patch("backend.network.read_json", return_value={"status": 0}))

    def check_request(self, path, signature):
        request = self.read.call_args.args[0]
        url = urlsplit(request.full_url)
        self.assertEqual((url.scheme, url.netloc, url.path), ("https", "apis.map.qq.com", path))
        self.assertEqual(url.fragment, "")
        query = parse_qs(url.query, strict_parsing=True)
        self.assertEqual(query["key"], ["test-key"])
        self.assertEqual(query["output"], ["json"])
        self.assertEqual(query["sig"], [signature])
        self.assertNotIn("test-secret", request.full_url)
        self.assertNotIn("test-secret", str(request.header_items()))
        self.assertIsNone(request.data)
        return query

    def test_signs_raw_sorted_search_parameters_then_encodes_each_value(self):
        keyword = "美食 A+B & 茶#1"
        self.provider.tencent_text_search(keyword, region_code="杭州")
        # Independent fixtures include key, output, numeric pagination and the exact /ws/ path.
        query = self.check_request("/ws/place/v1/search", "299fbeff5a9e25f1017a234b03ecf616")
        self.assertEqual(query["keyword"], [keyword])
        self.assertEqual(query["boundary"], ["region(杭州,0)"])
        self.assertEqual(self.read.call_args.args[0].get_header("X-legacy-url-decode"), "no")

    def test_reverse_signs_trailing_slash_and_zero(self):
        self.provider.tencent_reverse(1.0, 2.0)
        query = self.check_request("/ws/geocoder/v1/", "15e0bee283acba78cdf416c45f476946")
        self.assertEqual(query["get_poi"], ["0"])

    def test_each_direction_mode_signs_its_own_path(self):
        line = {"polyline": [1, 2, 100, 200]}
        route = {**line, "steps": [line], "distance": 30, "duration": 1}
        self.read.return_value = {"status": 0, "result": {"routes": [route]}}
        for mode, path, signature in (
            ("walk", "walking", "5268aa3cca5b35278c8eebdc124418d4"),
            ("drive", "driving", "fa598c0157954e94360aa242f17a92b2"),
            ("transit", "transit", "97f69c2093bb1437300a54dc27d8aed6"),
        ):
            with self.subTest(mode=mode):
                self.provider.tencent_route(1.0, 2.0, 3.0, 4.0, mode)
                self.check_request(f"/ws/direction/v1/{path}/", signature)

    def test_unsigned_key_remains_supported(self):
        with patch.object(self.provider, "TENCENT_MAP_SERVICE_SK", ""):
            self.provider.tencent_text_search("公园")
        self.assertNotIn("sig", parse_qs(urlsplit(self.read.call_args.args[0].full_url).query))

    def test_missing_service_key_never_sends_a_request(self):
        with patch.object(self.provider, "TENCENT_MAP_SERVICE_KEY", ""):
            with self.assertRaisesRegex(RuntimeError, "TENCENT_MAP_SERVICE_KEY"):
                self.provider.tencent_text_search("公园")
        self.read.assert_not_called()

    def test_rejected_signature_is_not_retried_unsigned(self):
        self.read.return_value = {"status": 111, "message": "signature rejected"}
        with self.assertRaises(RuntimeError):
            self.provider.tencent_text_search("公园")
        self.read.assert_called_once()
        self.assertIn("sig", parse_qs(urlsplit(self.read.call_args.args[0].full_url).query))
