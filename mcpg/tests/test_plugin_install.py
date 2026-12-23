"""Тесты install_plugin (issue #11): подтверждение версии и установка."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.testing.mocks import MockTransport
from mcpg.tools import plugin
from mcpg.tools.registry import default_registry


def tool_name() -> str:
    for t in default_registry().all():
        if t.contract.go_handler == "installPlugin":
            return t.name
    raise AssertionError("installPlugin")


class Ctx:
    def __init__(self) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1

        def responder(req):
            if req.url.endswith("/install"):
                return HttpResponse(200, {}, b'{"status":"ok"}', req.url)
            if "/settings" in req.url:
                return HttpResponse(200, {}, b'{"type":"datasource"}', req.url)
            return HttpResponse(200, {}, b"{}", req.url)

        self.mt = MockTransport(self.cfg, responder)
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c

    @property
    def requests(self):
        return self.mt.requests


def call(args: dict, ctx=None) -> tuple[dict, Ctx]:
    ctx = ctx or Ctx()
    result = default_registry().call(tool_name(), args, ctx)
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"]), ctx


class InstallPluginTests(unittest.TestCase):
    def test_install_with_version(self):
        out, ctx = call({"pluginId": "grafana-image-renderer", "version": "3.0.0"})
        self.assertEqual(out["pluginId"], "grafana-image-renderer")
        self.assertIn("installed successfully", out["message"])
        self.assertEqual(out["suggestion"], "Configure a new data source for the plugin.")
        req = next(r for r in ctx.requests if r.url.endswith("/install"))
        self.assertEqual(json.loads(req.body.decode()), {"version": "3.0.0"})

    def test_no_version_returns_latest(self):
        with mock.patch.object(plugin, "fetch_catalog", return_value={
                "items": [{"slug": "grafana-image-renderer", "version": "3.0.1"}]}):
            out, _ = call({"pluginId": "grafana-image-renderer"})
        self.assertTrue(out["confirmationRequired"])
        self.assertEqual(out["latestVersion"], "3.0.1")

    def test_no_version_missing_from_catalog(self):
        with mock.patch.object(plugin, "fetch_catalog", return_value={"items": []}):
            out, _ = call({"pluginId": "unknown"})
        self.assertTrue(out["confirmationRequired"])
        self.assertIn("not found", out["message"])

    def test_plugin_id_required(self):
        with self.assertRaises(McpgError):
            call({"version": "1.0.0"})


if __name__ == "__main__":
    unittest.main()
