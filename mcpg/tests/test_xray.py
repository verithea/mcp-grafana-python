"""Тесты домена xray (issue #11): search/get через /api/ds/query."""
from __future__ import annotations

import json
import unittest

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry

DOMAIN = "xray"
DS_TYPE = "grafana-x-ray-datasource"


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


def summary_frame() -> dict:
    return {"results": {"A": {"frames": [{
        "schema": {"fields": [
            {"name": "Id"}, {"name": "Start Time"}, {"name": "Method"},
            {"name": "URL"}, {"name": "Response"}, {"name": "Response Time"},
        ]},
        "data": {"values": [
            ["t1", "t2"],
            ["2026-12-10T00:00:00Z", "2026-12-10T01:00:00Z"],
            ["GET", "POST"], ["/a", "/b"], [200, 500], [0.5, 2.0],
        ]},
    }]}}}


class XRayTests(unittest.TestCase):
    def test_search_newest_first_and_limit(self):
        out, ctx = call("searchXRayTraces", {
            "datasourceUid": "xr", "filterExpression": "service(\"checkout\")",
            "limit": 1}, summary_frame())
        self.assertEqual(out["traces"][0]["id"], "t2")
        self.assertEqual(out["traces"][0]["durationMs"], 2000.0)
        self.assertTrue(out["truncated"])
        q = json.loads(ctx.requests[-1].body.decode())["queries"][0]
        self.assertEqual(q["queryType"], "getTraceSummaries")
        self.assertEqual(q["query"], "service(\"checkout\")")

    def test_get_trace_tree(self):
        trace = {"Id": "1-abc", "Duration": 2.0, "Segments": [
            {"Document": json.dumps({
                "id": "seg1", "name": "checkout", "start_time": 10.0,
                "end_time": 12.0, "http": {"response": {"status": 200}},
                "subsegments": [{"id": "sub1", "name": "db", "start_time": 10.5,
                                 "end_time": 11.0}],
            })},
        ]}
        frame = {"results": {"A": {"frames": [{
            "schema": {"fields": [{"name": "Trace"}]},
            "data": {"values": [[json.dumps(trace)]]},
        }]}}}
        out, _ = call("getXRayTrace", {"datasourceUid": "xr", "traceId": "1-abc"}, frame)
        self.assertEqual(out["traceId"], "1-abc")
        self.assertEqual(out["segments"][0]["name"], "checkout")
        self.assertEqual(out["segments"][0]["children"][0]["name"], "db")

    def test_get_trace_requires_id(self):
        with self.assertRaises(McpgError):
            call("getXRayTrace", {"datasourceUid": "xr"}, {})

    def test_search_rejects_wrong_datasource(self):
        ctx = Ctx({})
        ctx.mt.opener._responder = lambda req: HttpResponse(
            200, {}, json.dumps({"type": "prometheus"}).encode(), req.url)
        with self.assertRaises(McpgError):
            default_registry().call(tool_name("searchXRayTraces"),
                                    {"datasourceUid": "xr"}, ctx)


if __name__ == "__main__":
    unittest.main()
