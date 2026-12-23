"""Тесты домена cloud_watch_logs (issue #11): 3 инструмента на моках."""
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

DOMAIN = "cloud_watch_logs"


def tool_name(handler: str) -> str:
    for t in default_registry().all():
        if t.contract.module == DOMAIN and t.contract.go_handler == handler:
            return t.name
    raise AssertionError(handler)


def _ds_query_response(frame_payloads):
    return {"results": {"A": {"frames": frame_payloads}}}


START = _ds_query_response([{
    "schema": {"fields": [{"name": "queryId"}]},
    "data": {"values": [["q-1"]]},
}])
COMPLETE = _ds_query_response([{
    "schema": {"fields": [{"name": "@timestamp"}, {"name": "@message"},
                          {"name": "@ptr"}]},
    "data": {"values": [["2026-12-10T00:00:00Z"], ["error"], ["p"]]},
    "meta": {"custom": {"Status": "Complete"}},
}])


class Ctx:
    def __init__(self, responder=None) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1
        self.calls = 0

        def default(req):
            if "/api/datasources/uid/" in req.url and "/resources/" not in req.url:
                return HttpResponse(200, {}, b'{"type":"cloudwatch"}', req.url)
            if "/resources/log-groups" in req.url:
                return HttpResponse(200, {}, json.dumps([
                    {"value": {"name": "/aws/lambda/a",
                               "arn": "arn:aws:logs:us-east-1:1:log-group:/aws/lambda/a:*"}},
                ]).encode(), req.url)
            if "/resources/log-group-fields" in req.url:
                return HttpResponse(200, {}, json.dumps([
                    {"value": {"name": "@timestamp"}},
                    {"value": {"name": "@message"}},
                ]).encode(), req.url)
            body = json.loads(req.body.decode())
            subtype = body["queries"][0]["subtype"]
            return HttpResponse(200, {}, json.dumps(
                START if subtype == "StartQuery" else COMPLETE).encode(), req.url)

        self.mt = MockTransport(self.cfg, responder or default)
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c

    @property
    def requests(self):
        return self.mt.requests


def call(handler: str, args: dict, ctx=None) -> tuple[object, Ctx]:
    ctx = ctx or Ctx()
    result = default_registry().call(tool_name(handler), args, ctx)
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"]), ctx


class CloudWatchLogsTests(unittest.TestCase):
    def test_list_groups_and_fields(self):
        out, _ = call("listCloudWatchLogGroups",
                      {"datasourceUid": "cw", "region": "us-east-1",
                       "prefix": "/aws"})
        self.assertEqual(out, ["/aws/lambda/a"])
        out, _ = call("listCloudWatchLogGroups",
                      {"datasourceUid": "cw", "region": "us-east-1",
                       "accountId": "all"})
        self.assertEqual(out, ["arn:aws:logs:us-east-1:1:log-group:/aws/lambda/a"])
        out, _ = call("listCloudWatchLogGroupFields",
                      {"datasourceUid": "cw", "region": "us-east-1",
                       "logGroupName": "/aws/lambda/a"})
        self.assertEqual(out, ["@timestamp", "@message"])

    def test_query_logs_start_and_poll(self):
        out, ctx = call("queryCloudWatchLogs", {
            "datasourceUid": "cw", "region": "us-east-1",
            "logGroups": ["/aws/lambda/a"], "queryString": "fields @message",
            "limit": 10})
        self.assertEqual(out["status"], "Complete")
        self.assertEqual(out["logs"][0]["@message"], "error")
        self.assertNotIn("@ptr", out["logs"][0])
        starts = []
        polls = []
        for req in ctx.requests:
            if "/ds/query" not in req.url:
                continue
            q = json.loads(req.body.decode())["queries"][0]
            (starts if q["subtype"] == "StartQuery" else polls).append(q)
        self.assertEqual(starts[0]["logGroupNames"], ["/aws/lambda/a"])
        self.assertEqual(starts[0]["limit"], 10)
        self.assertEqual(polls[0]["queryId"], "q-1")

    def test_mixed_groups_rejected(self):
        with self.assertRaises(McpgError):
            call("queryCloudWatchLogs", {
                "datasourceUid": "cw", "region": "us-east-1",
                "logGroups": ["/aws/a", "arn:aws:logs:us-east-1:1:log-group:/aws/b"],
                "queryString": "x"})

    def test_no_groups(self):
        with self.assertRaises(McpgError):
            call("queryCloudWatchLogs", {"datasourceUid": "cw", "region": "us-east-1",
                                         "logGroups": [], "queryString": "x"})


if __name__ == "__main__":
    unittest.main()
