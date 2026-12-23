"""Тесты домена cloud_logging (issue #11): 4 инструмента на моках."""
from __future__ import annotations

import json
import unittest

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry

DOMAIN = "cloud_logging"
DS_TYPE = "googlecloud-logging-datasource"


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
            if "/api/datasources/uid/" in req.url and "/resources" not in req.url \
                    and "/ds/query" not in req.url:
                return HttpResponse(200, {}, json.dumps({"type": DS_TYPE}).encode(), req.url)
            if "/resources/projects" in req.url:
                return HttpResponse(200, {}, b'["proj-a","proj-b"]', req.url)
            if "/resources/logbuckets" in req.url:
                return HttpResponse(200, {}, b'["global/buckets/_Default"]', req.url)
            if "/resources/logviews" in req.url:
                return HttpResponse(200, {}, b'["_AllLogs"]', req.url)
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


def entries_response() -> dict:
    return {"results": {"A": {"frames": [{
        "schema": {"fields": [
            {"name": "timestamp", "type": "time"}, {"name": "severity"},
            {"name": "body"}, {"name": "id"}, {"name": "traceId"},
            {"name": "labels"},
        ]},
        "data": {"values": [
            [1765324800000],
            ["ERROR"], ["boom"], ["e1"], ["t1"],
            ['{"resource":{"type":"k8s_container"}}'],
        ]},
    }]}}}


class CloudLoggingTests(unittest.TestCase):
    def test_lists(self):
        out, _ = call("listCloudLoggingProjects", {"datasourceUid": "gcp", "query": "prod"})
        self.assertEqual(out, ["proj-a", "proj-b"])
        out, _ = call("listCloudLoggingBuckets",
                      {"datasourceUid": "gcp", "projectId": "proj-a"})
        self.assertEqual(out, ["global/buckets/_Default"])
        out, _ = call("listCloudLoggingViews",
                      {"datasourceUid": "gcp", "projectId": "proj-a",
                       "bucketId": "global/buckets/_Default"})
        self.assertEqual(out, ["_AllLogs"])

    def test_query_entries(self):
        out, ctx = call("queryCloudLogging", {
            "datasourceUid": "gcp", "projectId": "proj-a",
            "filter": 'severity>=ERROR', "limit": 10}, entries_response())
        self.assertEqual(out["entryCount"], 1)
        self.assertEqual(out["entries"][0]["body"], "boom")
        self.assertEqual(out["entries"][0]["severity"], "ERROR")
        self.assertEqual(out["entries"][0]["labels"]["resource"]["type"], "k8s_container")
        q = json.loads(ctx.requests[-1].body.decode())["queries"][0]
        self.assertEqual(q["projectId"], "proj-a")
        self.assertEqual(q["queryText"], "severity>=ERROR")
        self.assertEqual(q["maxDataPoints"], 11)

    def test_view_requires_bucket(self):
        with self.assertRaises(McpgError) as exc:
            call("queryCloudLogging", {"datasourceUid": "gcp", "projectId": "p",
                                       "viewId": "_AllLogs"}, {})
        self.assertIn("viewId requires bucketId", str(exc.exception))

    def test_empty_hints(self):
        out, _ = call("queryCloudLogging", {"datasourceUid": "gcp", "projectId": "p"},
                      {"results": {"A": {"frames": []}}})
        self.assertEqual(out["entries"], [])
        self.assertIn("hints", out)


if __name__ == "__main__":
    unittest.main()
