"""Тесты домена cloud_watch (issue #11): 5 инструментов на моках."""
from __future__ import annotations

import json
import unittest
from urllib.parse import parse_qs, urlsplit

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry

DOMAIN = "cloud_watch"
DS_TYPE = "cloudwatch"


def tool_name(handler: str) -> str:
    for t in default_registry().all():
        if t.contract.module == DOMAIN and t.contract.go_handler == handler:
            return t.name
    raise AssertionError(handler)


class Ctx:
    def __init__(self, response=None) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1

        def responder(req):
            if "/api/datasources/uid/" in req.url and "/resources/" not in req.url \
                    and "/ds/query" not in req.url:
                return HttpResponse(200, {}, json.dumps({"type": DS_TYPE}).encode(), req.url)
            if "/resources/namespaces" in req.url:
                return HttpResponse(200, {}, json.dumps(
                    [{"text": "AWS/EC2", "value": "AWS/EC2"}]).encode(), req.url)
            if "/resources/metrics" in req.url:
                return HttpResponse(200, {}, json.dumps(
                    [{"value": {"name": "CPUUtilization", "namespace": "AWS/EC2"}}]).encode(),
                    req.url)
            if "/resources/dimension-keys" in req.url:
                return HttpResponse(200, {}, json.dumps(
                    [{"text": "InstanceId", "value": "InstanceId"}]).encode(), req.url)
            if "/resources/dimension-values" in req.url:
                return HttpResponse(200, {}, json.dumps(
                    [{"text": "i-1", "value": "i-1"}]).encode(), req.url)
            return HttpResponse(200, {}, json.dumps(response or {}).encode(), req.url)

        self.mt = MockTransport(self.cfg, responder)
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c

    @property
    def requests(self):
        return self.mt.requests


def call(handler: str, args: dict, response=None) -> tuple[object, Ctx]:
    ctx = Ctx(response)
    result = default_registry().call(tool_name(handler), args, ctx)
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"]), ctx


def query_response() -> dict:
    return {"results": {"A": {"frames": [{
        "name": "CPU",
        "schema": {"fields": [{"name": "time", "type": "time"},
                              {"name": "value", "type": "number"}]},
        "data": {"values": [[1000, 2000], [1.0, 3.0]]},
    }]}}}


class CloudWatchTests(unittest.TestCase):
    def test_lists(self):
        out, _ = call("listCloudWatchNamespaces", {"datasourceUid": "cw",
                                                   "region": "us-east-1"})
        self.assertEqual(out, ["AWS/EC2"])
        out, _ = call("listCloudWatchMetrics", {"datasourceUid": "cw",
                                                "namespace": "AWS/EC2",
                                                "region": "us-east-1"})
        self.assertEqual(out, ["CPUUtilization"])
        out, _ = call("listCloudWatchDimensions", {
            "datasourceUid": "cw", "namespace": "AWS/EC2",
            "metricName": "CPUUtilization", "region": "us-east-1"})
        self.assertEqual(out, ["InstanceId"])
        out, _ = call("listCloudWatchDimensionValues", {
            "datasourceUid": "cw", "namespace": "AWS/EC2",
            "metricName": "CPUUtilization", "dimensionKey": "InstanceId",
            "region": "us-east-1"})
        self.assertEqual(out, ["i-1"])

    def test_query_series_and_statistics(self):
        out, ctx = call("queryCloudWatch", {
            "datasourceUid": "cw", "region": "us-east-1", "namespace": "AWS/EC2",
            "metricName": "CPUUtilization", "period": 60,
            "dimensions": {"InstanceId": "i-1"}}, query_response())
        self.assertEqual(out["series"][0]["label"], "CPU")
        self.assertEqual(out["series"][0]["values"], [1.0, 3.0])
        self.assertEqual(out["series"][0]["statistics"]["avg"], 2.0)
        q = json.loads(ctx.requests[-1].body.decode())["queries"][0]
        self.assertEqual(q["dimensions"], {"InstanceId": ["i-1"]})
        self.assertEqual(q["period"], "60")
        self.assertEqual(q["statistic"], "Average")

    def test_empty_hints(self):
        out, _ = call("queryCloudWatch", {
            "datasourceUid": "cw", "region": "us-east-1", "namespace": "AWS/EC2",
            "metricName": "CPUUtilization"}, {"results": {"A": {"frames": []}}})
        self.assertEqual(out["series"], [])
        self.assertIn("No data found", out["hints"][0])

    def test_wrong_datasource(self):
        ctx = Ctx()
        ctx.mt.opener._responder = lambda req: HttpResponse(
            200, {}, b'{"type":"prometheus"}', req.url)
        with self.assertRaises(McpgError):
            default_registry().call(tool_name("queryCloudWatch"), {
                "datasourceUid": "cw", "region": "us-east-1",
                "namespace": "AWS/EC2", "metricName": "CPUUtilization"}, ctx)


if __name__ == "__main__":
    unittest.main()
