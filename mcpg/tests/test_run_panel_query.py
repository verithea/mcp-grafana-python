"""Тесты run_panel_query (issue #11): дашборд → панель → /api/ds/query."""
from __future__ import annotations

import json
import unittest

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry

DASHBOARD = {"dashboard": {
    "templating": {"list": [
        {"name": "job", "current": {"value": "api"}},
        {"name": "env", "current": {"value": "prod"}},
    ]},
    "panels": [
        {"id": 2, "title": "CPU", "targets": [
            {"expr": 'up{job="$job",env="${env}"}',
             "datasource": {"uid": "prom", "type": "prometheus"}}]},
        {"id": 3, "title": "Rows", "rows": [
            {"panels": [
                {"id": 4, "title": "Nested", "targets": [
                    {"expr": 'up{job="[[job]]"}',
                     "datasource": {"uid": "prom", "type": "prometheus"}}]},
            ]},
        ]},
    ],
}}


def tool_name() -> str:
    for t in default_registry().all():
        if t.contract.go_handler == "runPanelQuery":
            return t.name
    raise AssertionError("runPanelQuery")


class Ctx:
    def __init__(self) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1

        def responder(req):
            if "/api/dashboards/uid/db1" in req.url:
                return HttpResponse(200, {}, json.dumps(DASHBOARD).encode(), req.url)
            if "/api/datasources/uid/" in req.url and "/ds/query" not in req.url:
                return HttpResponse(200, {}, b'{"type":"prometheus"}', req.url)
            return HttpResponse(200, {}, json.dumps({"results": {"A": {"frames": [{
                "schema": {"fields": [{"name": "time", "type": "time"},
                                      {"name": "value", "type": "number"}]},
                "data": {"values": [["2026-12-10T00:00:00Z"], [1.0]]},
            }]}}}).encode(), req.url)

        self.mt = MockTransport(self.cfg, responder)
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c

    @property
    def requests(self):
        return self.mt.requests


def call(args: dict):
    ctx = Ctx()
    result = default_registry().call(tool_name(), args, ctx)
    return result, ctx


class RunPanelQueryTests(unittest.TestCase):
    def test_panels_variables_and_nested(self):
        result, ctx = call({"dashboardUid": "db1", "panelIds": [2, 4]})
        self.assertFalse(result["isError"], result)
        out = json.loads(result["content"][0]["text"])
        self.assertEqual(set(out["results"]), {"2", "4"})
        exprs = []
        for req in ctx.requests:
            if "/ds/query" in req.url:
                exprs.append(json.loads(req.body.decode())["queries"][0]["expr"])
        self.assertIn('up{job="api",env="prod"}', exprs)
        self.assertIn('up{job="api"}', exprs)

    def test_variable_override(self):
        result, ctx = call({"dashboardUid": "db1", "panelIds": [2],
                            "variables": {"job": "web"}})
        out = json.loads(result["content"][0]["text"])
        self.assertIn("web", out["results"]["2"]["query"])
        expr = next(json.loads(r.body.decode())["queries"][0]["expr"]
                    for r in ctx.requests if "/ds/query" in r.url)
        self.assertIn('job="web"', expr)

    def test_missing_panel_is_error_entry(self):
        result, _ = call({"dashboardUid": "db1", "panelIds": [99]})
        out = json.loads(result["content"][0]["text"])
        self.assertIn("99", out["errors"])
        self.assertIn("not found", out["errors"]["99"])

    def test_empty_panels_rejected(self):
        with self.assertRaises(McpgError):
            call({"dashboardUid": "db1", "panelIds": []})

    def test_query_index(self):
        result, _ = call({"dashboardUid": "db1", "panelIds": [2],
                          "queryIndex": 1})
        out = json.loads(result["content"][0]["text"])
        self.assertIn("2", out["errors"])
        self.assertIn("out of range", out["errors"]["2"])


if __name__ == "__main__":
    unittest.main()
