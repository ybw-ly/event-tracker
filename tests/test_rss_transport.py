# -*- coding: utf-8 -*-
"""No network calls. Test public-feed retry policy and preservation of validation."""
import ssl
import unittest
import urllib.error
from unittest.mock import MagicMock, patch
from server import fetch


class TransportTests(unittest.TestCase):
    def request(self, url, exc):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.headers = {}
        response.read.return_value = b"<rss/>"
        response.geturl.return_value = url
        client = MagicMock()
        client.open.side_effect = [exc, response]
        validate = object()
        with patch.object(fetch, "_opener", return_value=client) as opener, \
             patch.object(fetch.time, "sleep"), patch.object(fetch.config, "settings", return_value={}):
            try:
                result = fetch.http_get(url, redirect_validator=validate)
            except fetch.FetchError as failure:
                result = failure
        self.assertTrue(all(c.args[1] is validate for c in opener.call_args_list))
        self.assertFalse(opener.call_args_list[0].kwargs.get("direct", False))
        return result, [c.kwargs.get("direct", False) for c in opener.call_args_list]

    def test_proxy_tunnel_state_is_not_reused_by_retry(self):
        url = next(iter(fetch._DIRECT_RETRY_FEEDS))
        from urllib.parse import urlsplit
        seen = []

        def attempt(request, **kwargs):
            seen.append(request)
            if len(seen) == 1:
                request.set_proxy("proxy.invalid:8080", "http")
                request.add_unredirected_header("Proxy-Authorization", "test-only")
                raise urllib.error.URLError(ssl.SSLEOFError("EOF"))
            raise urllib.error.HTTPError(url, 304, "not modified", {}, None)

        client = MagicMock()
        client.open.side_effect = attempt
        with patch.object(fetch, "_opener", return_value=client), patch.object(fetch.time, "sleep"), \
             patch.object(fetch.config, "settings", return_value={}):
            self.assertEqual(fetch.http_get(url, etag='"abc"').status, 304)
        self.assertEqual(len(seen), 2)
        self.assertIsNot(seen[0], seen[1])
        self.assertEqual(seen[1].host, urlsplit(url).hostname)
        self.assertEqual(seen[1].get_header("If-none-match"), '"abc"')
        self.assertFalse(seen[1].has_header("Proxy-authorization"))

    def test_only_two_verified_endpoints_can_use_existing_retry(self):
        self.assertEqual(len(fetch._DIRECT_RETRY_FEEDS), 2)
        for url in fetch._DIRECT_RETRY_FEEDS:
            result, routes = self.request(url, urllib.error.URLError(ssl.SSLEOFError("EOF")))
            self.assertEqual(routes, [False, True])
            self.assertEqual(result.body, b"<rss/>")

    def test_unrelated_and_lookalike_urls_keep_transport(self):
        for url in ["https://example.org/rss", "https://www.police.govt.nz/rss/news?other=true"]:
            _, routes = self.request(url, ConnectionResetError())
            self.assertEqual(routes, [False, False])

    def test_no_direct_retry_for_certificate_error(self):
        _, routes = self.request(next(iter(fetch._DIRECT_RETRY_FEEDS)), urllib.error.URLError(ssl.SSLCertVerificationError("invalid cert")))
        self.assertEqual(routes, [False, False])

    def test_no_direct_retry_for_denied_or_throttled_traffic(self):
        url = next(iter(fetch._DIRECT_RETRY_FEEDS))
        for status in [401, 403, 404, 407, 429, 451]:
            result, routes = self.request(url, urllib.error.HTTPError(url, status, "unavailable", {}, None))
            self.assertIsInstance(result, fetch.FetchError)
            self.assertEqual(routes, [False])
