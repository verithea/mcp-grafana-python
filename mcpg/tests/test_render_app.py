"""Тесты render_grafana_app + meta/capability (issue #37, PR-4)."""
from __future__ import annotations

import json
import unittest

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.resources.ui import GRAFANA_APP_URI
from mcpg.server import McpServer
from mcpg.testing.mocks import MockTransport
from mcpg.tools import app
from mcpg.tools.registry import default_registry


class Ctx:
    def __init__(self) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1
        self.mt = MockTransport(self.cfg, lambda req: HttpResponse(
            200, {}, json.dumps({"results": {"A": {"frames": [{
                "schema": {"fields": [{"name": "time", "type": "time"},
                                      {"name": "value", "type": "number"}]},
                "data": {"values": [[1000], [1.0]]}}]}}}).encode(), req.url))
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c


def tool_meta() -> dict:
    for t in McpServer(Config(url="http://grafana.test:3000", api_key="k")).tools_list()["tools"]:
        if t.get("name") == "render_grafana_app":
            return t
    raise AssertionError("render_grafana_app")


class RenderAppTests(unittest.TestCase):
    def test_tool_meta_resource(self):
        tool = tool_meta()
        self.assertEqual(tool["_meta"]["ui"]["resourceUri"], GRAFANA_APP_URI)

    def test_query_datasource_empty_returns_schema(self):
        result = app.render_grafana_app_handler(
            {"toolName": "query_datasource", "arguments": {}}, Ctx())
        self.assertTrue(result["isError"])
        self.assertIn("Schema of arguments:", result["content"][0]["text"])

    def test_query_datasource_dispatch(self):
        result = app.render_grafana_app_handler({
            "toolName": "query_datasource",
            "arguments": {"datasourceUid": "prom",
                          "queries": [{"expr": "up"}]}}, Ctx())
        self.assertFalse(result["isError"], result)
        self.assertIn("structuredContent", result)
        self.assertIn("results", result["structuredContent"])

    def test_existing_source_dispatch(self):
        result = app.render_grafana_app_handler({
            "toolName": "query_prometheus",
            "arguments": {"datasourceUid": "prom", "expr": "up",
                          "queryType": "range", "startTime": "now-1h",
                          "endTime": "now", "stepSeconds": 60}}, Ctx())
        self.assertFalse(result["isError"], result)
        self.assertIn("structuredContent", result)
        self.assertIn("Sent the query_prometheus result", result["content"][0]["text"])

    def test_unknown_source(self):
        with self.assertRaises(McpgError):
            app.render_grafana_app_handler({"toolName": "nope", "arguments": {}}, Ctx())

    def test_capability_gate(self):
        srv = McpServer(Config(url="http://grafana.test:3000", api_key="k"))
        srv.initialize({"capabilities": {}})
        result = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": "render_grafana_app",
                                        "arguments": {"toolName": "query_datasource",
                                                      "arguments": {}}}})
        self.assertTrue(result["result"]["isError"])
        self.assertIn("does not display MCP Apps", result["result"]["content"][0]["text"])
        srv.initialize({"capabilities": {"extensions": {
            "io.modelcontextprotocol/ui": {}}}})
        result = srv.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                             "params": {"name": "render_grafana_app",
                                        "arguments": {"toolName": "query_datasource",
                                                      "arguments": {}}}})
        self.assertTrue(result["result"]["isError"])
        self.assertIn("Schema of arguments", result["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
