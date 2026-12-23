"""Тесты домена dbo11y (issue #11): 6 read-инструментов на моках HTTP."""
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

DOMAIN = "dbo11y"


def tool_name(handler: str) -> str:
    for t in default_registry().all():
        if t.contract.module == DOMAIN and t.contract.go_handler == handler:
            return t.name
    raise AssertionError(handler)


class Ctx:
    def __init__(self, payload) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1
        self.mt = MockTransport(self.cfg, lambda req: HttpResponse(
            200, {}, json.dumps({"status": "success", "data": payload}).encode(), req.url))
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c

    @property
    def requests(self):
        return self.mt.requests


def call(handler: str, args: dict, payload) -> tuple[dict, Ctx]:
    ctx = Ctx(payload)
    result = default_registry().call(tool_name(handler), args, ctx)
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"]), ctx


class Dbo11yTests(unittest.TestCase):
    def test_list_instances_limit_and_filters(self):
        rows = [{"server_id": f"s{i}"} for i in range(3)]
        out, ctx = call("listDbo11yInstances",
                        {"limit": 2, "engine": "postgres",
                         "labels": {"team": "db"}}, rows)
        self.assertEqual(out["total"], 3)
        self.assertEqual(out["returned"], 2)
        self.assertTrue(out["truncated"])
        params = parse_qs(urlsplit(ctx.requests[-1].url).query)
        self.assertEqual(params["engine"], ["postgres"])
        self.assertEqual(params["team"], ["db"])
        self.assertIn("/api/plugins/grafana-dbo11y-app/resources/api/v1/instances",
                      ctx.requests[-1].url)

    def test_list_rejects_bad_label(self):
        with self.assertRaises(McpgError):
            call("listDbo11yInstances", {"labels": {"from": "x"}}, [])

    def test_get_instance_and_details(self):
        out, ctx = call("getDbo11yInstance", {"server_id": "s1"}, {"server_id": "s1"})
        self.assertEqual(out["server_id"], "s1")
        self.assertIn("/instances/s1", ctx.requests[-1].url)
        with self.assertRaises(McpgError):
            call("getDbo11yInstance", {}, {})
        out, ctx = call("getDbo11yInstanceDetail",
                        {"operation": "wait_events", "server_id": "s1", "limit": 5}, {})
        self.assertIn("/instances/s1/wait-events", ctx.requests[-1].url)
        self.assertIn("limit=5", ctx.requests[-1].url)

    def test_query_detail_routes(self):
        out, ctx = call("getDbo11yQueryDetail",
                        {"operation": "samples", "server_id": "s1",
                         "query_id": "q1", "limit": 3}, {})
        self.assertIn("/instances/s1/queries/q1/samples", ctx.requests[-1].url)
        self.assertIn("limit=3", ctx.requests[-1].url)
        out, ctx = call("getDbo11yQueryDetail",
                        {"operation": "timeline", "server_id": "s1",
                         "query_id": "q1", "step": "5m"}, {})
        self.assertIn("/instances/s1/queries/q1/timeline", ctx.requests[-1].url)
        self.assertIn("step=5m", ctx.requests[-1].url)

    def test_top_queries_and_recommendations(self):
        out, ctx = call("listDbo11yTopQueries", {"server_id": "s1"}, {"queries": []})
        self.assertIn("/instances/s1/queries", ctx.requests[-1].url)
        out, ctx = call("listDbo11yRecommendations",
                        {"status": ["firing"], "include": ["next_steps"]},
                        {"recommendations": []})
        params = parse_qs(urlsplit(ctx.requests[-1].url).query)
        self.assertEqual(params["status"], ["firing"])
        self.assertEqual(params["include"], ["requests"])
        with self.assertRaises(McpgError) as exc:
            call("listDbo11yRecommendations",
                 {"include": ["content"], "limit": 50}, {})
        self.assertIn("at most 10", str(exc.exception))

    def test_time_conversion(self):
        out, ctx = call("listDbo11yTopQueries",
                        {"server_id": "s1", "from": "2026-12-10T00:00:00Z",
                         "to": "2026-12-10T01:00:00Z"}, {})
        params = parse_qs(urlsplit(ctx.requests[-1].url).query)
        self.assertEqual(params["from"], ["1796860800000"])
        self.assertEqual(params["to"], ["1796864400000"])


if __name__ == "__main__":
    unittest.main()
