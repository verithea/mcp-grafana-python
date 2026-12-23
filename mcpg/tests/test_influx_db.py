"""Тесты домена influx_db (issue #11): query_influxdb."""
from __future__ import annotations

import json
import unittest

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry

DOMAIN = "influx_db"


def tool_name() -> str:
    for t in default_registry().all():
        if t.contract.module == DOMAIN and t.contract.go_handler == "queryInfluxDB":
            return t.name
    raise AssertionError("queryInfluxDB")


class Ctx:
    def __init__(self, version="InfluxQL", response=None) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1

        def responder(req):
            if "/api/datasources/uid/" in req.url and "/ds/query" not in req.url:
                return HttpResponse(200, {}, json.dumps({
                    "type": "influxdb",
                    "jsonData": {"version": version},
                }).encode(), req.url)
            return HttpResponse(200, {}, json.dumps(response or {}).encode(), req.url)

        self.mt = MockTransport(self.cfg, responder)
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c

    @property
    def requests(self):
        return self.mt.requests


def frames() -> dict:
    return {"results": {"A": {"frames": [{
        "schema": {"fields": [{"name": "time", "type": "time"},
                              {"name": "value", "type": "number"}]},
        "data": {"values": [["2026-12-10T00:00:00Z"], [1.5]]},
    }]}}}


def call(args: dict, version="InfluxQL", response=None):
    ctx = Ctx(version, response)
    result = default_registry().call(tool_name(), args, ctx)
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"]), ctx


class InfluxDBTests(unittest.TestCase):
    def test_query_infers_influxql(self):
        out, ctx = call({"datasourceUid": "influx", "query": "SELECT 1"}, response=frames())
        self.assertEqual(out["dialect"], "influxql")
        self.assertEqual(out["rowCount"], 1)
        q = json.loads(ctx.requests[-1].body.decode())["queries"][0]
        self.assertEqual(q["queryType"], "influxql")
        self.assertTrue(q["rawQuery"])

    def test_query_infers_flux(self):
        out, ctx = call({"datasourceUid": "influx", "query": "from(bucket: \"b\")"},
                        version="Flux", response=frames())
        self.assertEqual(out["dialect"], "flux")

    def test_explicit_dialect_and_invalid(self):
        out, _ = call({"datasourceUid": "influx", "query": "SELECT 1",
                       "dialect": "flux"}, response=frames())
        self.assertEqual(out["dialect"], "flux")
        with self.assertRaises(McpgError):
            call({"datasourceUid": "influx", "query": "x", "dialect": "sql"}, {})

    def test_empty_hints(self):
        out, _ = call({"datasourceUid": "influx", "query": "SELECT 1"},
                      response={"results": {"A": {"frames": []}}})
        self.assertEqual(out["rows"], [])
        self.assertIn("hints", out)


if __name__ == "__main__":
    unittest.main()
