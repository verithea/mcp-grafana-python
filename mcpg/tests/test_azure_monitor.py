"""Тесты домена azure_monitor (issue #11): 3 инструмента на моках /api/ds/query."""
from __future__ import annotations

import json
import unittest

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry

DOMAIN = "azure_monitor"
DS_TYPE = "grafana-azure-monitor-datasource"


def tool_name(handler: str) -> str:
    for t in default_registry().all():
        if t.contract.module == DOMAIN and t.contract.go_handler == handler:
            return t.name
    raise AssertionError(handler)


class Ctx:
    def __init__(self, response) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1

        def responder(req):
            if "/api/datasources/uid/" in req.url and "/ds/query" not in req.url:
                return HttpResponse(200, {}, json.dumps({"type": DS_TYPE}).encode(), req.url)
            return HttpResponse(200, {}, json.dumps(response).encode(), req.url)

        self.mt = MockTransport(self.cfg, responder)
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c

    @property
    def requests(self):
        return [r for r in self.mt.requests if "/ds/query" in r.url]


def call(handler: str, args: dict, response) -> tuple[dict, Ctx]:
    ctx = Ctx(response)
    result = default_registry().call(tool_name(handler), args, ctx)
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"]), ctx


def frames(columns: list[str], values: list[list], labels: dict | None = None) -> dict:
    fields = [{"name": c, "type": ("time" if c == "Time" else "number")} for c in columns]
    if labels:
        fields[-1]["labels"] = labels
    return {"results": {"A": {"frames": [
        {"schema": {"fields": fields}, "data": {"values": values}}]}}}


class AzureMonitorTests(unittest.TestCase):
    def test_log_analytics_take_and_rows(self):
        response = frames(["Time", "Count"], [["2026-12-10T00:00:00Z"], [2]])
        out, ctx = call("queryAzureLogAnalytics", {
            "datasourceUid": "az", "query": "AppRequests",
            "resources": ["/subscriptions/s/resourceGroups/rg/providers/"
                          "Microsoft.OperationalInsights/workspaces/w"],
            "limit": 1}, response)
        self.assertEqual(out["columns"], ["Time", "Count"])
        self.assertEqual(out["rows"][0], {"Time": "2026-12-10T00:00:00Z", "Count": 2})
        self.assertEqual(out["rowCount"], 1)
        body = json.loads(ctx.requests[-1].body.decode())
        q = body["queries"][0]
        self.assertEqual(q["queryType"], "Azure Log Analytics")
        self.assertTrue(q["azureLogAnalytics"]["query"].endswith("| take 2"))
        self.assertEqual(q["azureLogAnalytics"]["timeColumn"], "TimeGenerated")

    def test_log_analytics_validation(self):
        with self.assertRaises(McpgError):
            call("queryAzureLogAnalytics", {"datasourceUid": "az", "query": "x | render barchart",
                                            "resources": ["r"]}, {})
        with self.assertRaises(McpgError):
            call("queryAzureLogAnalytics", {"datasourceUid": "az", "query": "x",
                                            "resources": []}, {})

    def test_resource_graph(self):
        response = frames(["name"], [["app1"]])
        out, ctx = call("queryAzureResourceGraph", {
            "datasourceUid": "az", "query": "resources | project name",
            "subscriptions": ["s1"], "limit": 5}, response)
        self.assertEqual(out["rows"][0]["name"], "app1")
        body = json.loads(ctx.requests[-1].body.decode())
        q = body["queries"][0]
        self.assertEqual(q["queryType"], "Azure Resource Graph")
        self.assertEqual(q["subscriptions"], ["s1"])
        self.assertTrue(q["azureResourceGraph"]["query"].endswith("| take 6"))

    def test_monitor_metrics_series(self):
        response = frames(["Time", "Value"],
                          [["2026-12-10T00:00:00Z", "2026-12-10T00:01:00Z"], [1.0, 2.0]],
                          labels={"resource": "r1"})
        out, ctx = call("queryAzureMonitorMetrics", {
            "datasourceUid": "az",
            "resourceId": "/subscriptions/s/resourceGroups/rg/providers/"
                          "Microsoft.Web/sites/app",
            "metricName": "Cpu", "aggregation": "Average", "timeGrain": "PT1M"},
            response)
        self.assertEqual(out["series"][0]["labels"], {"resource": "r1"})
        self.assertEqual(len(out["series"][0]["samples"]), 2)
        body = json.loads(ctx.requests[-1].body.decode())
        q = body["queries"][0]
        self.assertEqual(q["azureMonitor"]["metricName"], "Cpu")
        self.assertEqual(q["azureMonitor"]["timeGrain"], "PT1M")

    def test_metrics_validation(self):
        with self.assertRaises(McpgError):
            call("queryAzureMonitorMetrics", {
                "datasourceUid": "az", "resourceId": "bad", "metricName": "Cpu",
                "aggregation": "Average", "timeGrain": "PT1M"}, {})
        with self.assertRaises(McpgError):
            call("queryAzureMonitorMetrics", {
                "datasourceUid": "az",
                "resourceId": "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Web/sites/app",
                "metricName": "Cpu", "aggregation": "avg", "timeGrain": "PT1M"}, {})


if __name__ == "__main__":
    unittest.main()
