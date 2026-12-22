"""Exercise the installed SDK without sockets, real credentials or generation."""
from unittest import TestCase
from unittest.mock import patch

import httpx2 as http

from sdk_catalog_transport import sdk_transport, page, SYNTHETIC_KEY
from gemini_video.catalog import CatalogError, list_models, catalog_message
from gemini_video.credentials import ProfileCredential
from gemini_video.worker import make_sdk_client


class SDKCatalogHTTPTests(TestCase):
    def discover(self):
        return list_models(ProfileCredential(SYNTHETIC_KEY))

    def test_real_pager_request_and_empty_intermediate_page(self):
        with sdk_transport([page("first", token="one"), page(token="two"), page("last")]) as requests:
            self.assertEqual(self.discover(), ("first", "last"))
        self.assertEqual(len(requests), 3)
        for index, (method, host_ok, path, query, header_ok, query_key) in enumerate(requests):
            self.assertEqual((method, host_ok, path, header_ok, query_key),
                             ("GET", True, "/v1/models", True, False))
            self.assertEqual(query, {"pageSize": "100", **(
                {"pageToken": ("one", "two")[index - 1]} if index else {})})

    def test_sdk_iterator_empty_intermediate_page_limitation(self):
        with sdk_transport([page("first", token="one"), page(token="two"), page("last")]) as requests:
            client = make_sdk_client(ProfileCredential(SYNTHETIC_KEY))
            try:
                pager = client.models.list(config={"query_base": True, "page_size": 100})
                self.assertEqual(next(pager).name, "models/first")
                with self.assertRaises(IndexError):
                    next(pager)
                self.assertEqual(len(requests), 2)
            finally:
                client.close()

    def test_statuses_and_sanitization(self):
        for status, reason, expected in [
            (400, "API_KEY_INVALID", "invalid_key"), (400, None, "bad_request"),
            (401, None, "authentication"), (403, None, "permission"),
            (404, None, "not_found"), (429, None, "rate_limit"),
            (500, None, "service"), (503, None, "service"),
        ]:
            with self.subTest(status=status, reason=reason):
                error = {"code": status, "message": "synthetic-sensitive-marker",
                         "details": [{"reason": reason}] if reason else []}
                with sdk_transport([{"status": status, "body": {"error": error}}]) as requests:
                    with self.assertRaises(CatalogError) as caught:
                        self.discover()
                self.assertEqual(caught.exception.code, expected)
                self.assertEqual(len(requests), 1)
                self.assertNotIn("synthetic", str(caught.exception) + catalog_message(expected))

    def test_transport_timeout_and_malformed(self):
        for response, expected in [
            (http.ReadTimeout, "timeout"), (http.ConnectError, "transport"),
            ((200, b"not-json"), "response"),
            ({"body": {"models": "invalid"}}, "response"),
            ({"body": {"models": [{"displayName": "missing name"}]}}, "response"),
        ]:
            with self.subTest(expected=expected), sdk_transport([response]) as requests:
                with self.assertRaises(CatalogError) as caught:
                    self.discover()
                self.assertEqual(caught.exception.code, expected)
                self.assertEqual(len(requests), 1)

    def test_later_page_failure_and_repeated_token(self):
        for responses, expected in [
            ([page("first", token="one"), {"status": 403, "body": {"error": {"message": "secret"}}}], "permission"),
            ([page("first", token="one"), page("second", token="one")], "response"),
        ]:
            with sdk_transport(responses) as requests:
                with self.assertRaises(CatalogError) as caught:
                    self.discover()
                self.assertEqual(caught.exception.code, expected)
                self.assertEqual(len(requests), 2)

    def test_client_construction_failure(self):
        with patch("gemini_video.catalog.make_sdk_client", side_effect=ValueError("synthetic-sensitive-marker")), \
             patch("socket.socket.connect", side_effect=AssertionError):
            with self.assertRaises(CatalogError) as caught:
                self.discover()
        self.assertEqual(caught.exception.code, "client_configuration")
