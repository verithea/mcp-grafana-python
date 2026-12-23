from __future__ import annotations

import unittest
from unittest import mock

import mcpg.clients.transport as transport_mod
from mcpg.clients.transport import HttpResponse, HttpTransport
from mcpg.core.config import Config
from mcpg.core.context import ToolContext
from mcpg.tools import docs, plugin

CFG = Config(url="http://grafana.test:3000", api_key="k", org_id=1)


class _Recorder:
    calls = []

    def __init__(self, tls=None):
        pass

    def request(self, method, url, headers, body, timeout):
        _Recorder.calls.append({"method": method, "url": url, "headers": dict(headers)})
        return HttpResponse(200, {"content-type": "application/json"}, b'{"items": []}', url)


class TestExternalAuth(unittest.TestCase):
    def setUp(self):
        _Recorder.calls.clear()

    def _headers(self, idx=0):
        self.assertTrue(_Recorder.calls, "no request recorded")
        return {k.lower(): v for k, v in _Recorder.calls[idx]["headers"].items()}

    def test_fetch_url_carries_no_grafana_auth(self):
        with mock.patch.object(transport_mod, "StdlibOpener", _Recorder):
            ctx = ToolContext(CFG)
            docs.fetch_url(ctx, "https://example.test/page", "docs")
        self.assertEqual(len(_Recorder.calls), 1)
        self.assertEqual(_Recorder.calls[0]["url"], "https://example.test/page")
        h = self._headers(0)
        self.assertNotIn("authorization", h)
        self.assertNotIn("x-grafana-org-id", h)

    def test_fetch_catalog_carries_no_grafana_auth(self):
        with mock.patch.object(transport_mod, "StdlibOpener", _Recorder):
            ctx = ToolContext(CFG)
            plugin.fetch_catalog(ctx)
        self.assertEqual(len(_Recorder.calls), 1)
        h = self._headers(0)
        self.assertNotIn("authorization", h)
        self.assertNotIn("x-grafana-org-id", h)

    def test_request_with_grafana_auth_disabled(self):
        t = HttpTransport(CFG, opener=_Recorder())
        t.request("GET", "https://grafana.com/x", grafana_auth=False)
        self.assertEqual(len(_Recorder.calls), 1)
        self.assertEqual(_Recorder.calls[0]["url"], "https://grafana.com/x")
        h = self._headers(0)
        self.assertNotIn("authorization", h)
        self.assertNotIn("x-grafana-org-id", h)

    def test_request_default_carries_grafana_auth(self):
        t = HttpTransport(CFG, opener=_Recorder())
        t.request("GET", "/api/health")
        self.assertEqual(len(_Recorder.calls), 1)
        h = self._headers(0)
        self.assertEqual(h.get("authorization"), "Bearer k")
        self.assertEqual(h.get("x-grafana-org-id"), "1")


if __name__ == "__main__":
    unittest.main()
