"""Тесты домена pyroscope (issue #11): list/query на моках."""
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

DOMAIN = "pyroscope"
DS_TYPE = "grafana-pyroscope-datasource"
FLAME = {"flamebearer": {"names": ["root", "foo", "bar"],
                         "levels": [[0, 100, 10, 0, 10, 60, 60, 1, 70, 30, 30, 2]]}}


def tool_name(handler: str) -> str:
    for t in default_registry().all():
        if t.contract.module == DOMAIN and t.contract.go_handler == handler:
            return t.name
    raise AssertionError(handler)


class Ctx:
    def __init__(self) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1

        def responder(req):
            url = req.url
            if "/api/datasources/uid/" in url and "/ds/query" not in url \
                    and "/proxy/" not in url:
                return HttpResponse(200, {}, json.dumps({"type": DS_TYPE}).encode(), url)
            if "QuerierService/LabelNames" in url:
                return HttpResponse(200, {}, b'{"names":["app","env"]}', url)
            if "QuerierService/LabelValues" in url:
                return HttpResponse(200, {}, b'{"names":["foo"]}', url)
            if "QuerierService/ProfileTypes" in url:
                return HttpResponse(200, {}, json.dumps({"profileTypes": [
                    {"id": "process_cpu:cpu:nanoseconds:cpu:nanoseconds"}]}).encode(), url)
            if "/pyroscope/render" in url:
                params = parse_qs(urlsplit(url).query)
                if params.get("format") == ["dot"]:
                    return HttpResponse(200, {}, b'digraph G { N1 [fontsize=12]; }\n', url)
                return HttpResponse(200, {}, json.dumps(FLAME).encode(), url)
            return HttpResponse(200, {}, json.dumps({"results": {"A": {"frames": [{
                "name": "series",
                "schema": {"fields": [
                    {"name": "time", "type": "time"},
                    {"name": "value", "type": "number", "labels": {"app": "x"}}]},
                "data": {"values": [[1000, 2000], [1.0, 3.0]]},
            }]}}}).encode(), url)

        self.mt = MockTransport(self.cfg, responder)
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c

    @property
    def requests(self):
        return self.mt.requests


def call(handler: str, args: dict) -> tuple[Any, Ctx]:
    ctx = Ctx()
    result = default_registry().call(tool_name(handler), args, ctx)
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"]), ctx


class PyroscopeTests(unittest.TestCase):
    def test_lists(self):
        out, _ = call("listPyroscopeLabelNames", {"data_source_uid": "pyro"})
        self.assertEqual(out, ["app", "env"])
        out, _ = call("listPyroscopeLabelValues",
                      {"data_source_uid": "pyro", "name": "app"})
        self.assertEqual(out, ["foo"])
        out, _ = call("listPyroscopeProfileTypes", {"data_source_uid": "pyro"})
        self.assertEqual(out, ["process_cpu:cpu:nanoseconds:cpu:nanoseconds"])

    def test_query_metrics(self):
        out, ctx = call("queryPyroscope", {
            "data_source_uid": "pyro", "profile_type": "cpu", "query_type": "metrics"})
        self.assertEqual(out["query_type"], "metrics")
        self.assertEqual(out["metrics"]["series"][0]["points"], [[1000, 1.0], [2000, 3.0]])
        q = json.loads(ctx.requests[-1].body.decode())["queries"][0]
        self.assertEqual(q["queryType"], "metrics")
        self.assertEqual(q["labelSelector"], "{}")

    def test_query_table_and_dot(self):
        out, _ = call("queryPyroscope", {
            "data_source_uid": "pyro", "profile_type": "cpu",
            "query_type": "profile", "format": "table"})
        self.assertIn("foo", out["profile"])
        out, _ = call("queryPyroscope", {
            "data_source_uid": "pyro", "profile_type": "cpu",
            "query_type": "profile", "format": "dot"})
        self.assertIn("digraph", out["profile"])

    def test_invalid_query_type(self):
        with self.assertRaises(McpgError):
            call("queryPyroscope", {"data_source_uid": "pyro", "profile_type": "cpu",
                                    "query_type": "nope"})

    def test_both_metrics_and_profile(self):
        out, _ = call("queryPyroscope", {
            "data_source_uid": "pyro", "profile_type": "cpu", "query_type": "both"})
        self.assertIn("profile", out)
        self.assertIn("metrics", out)


if __name__ == "__main__":
    unittest.main()
