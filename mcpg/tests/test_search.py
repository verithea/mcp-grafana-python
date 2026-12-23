"""Тесты домена search (В1-6, Дедал): офлайн, на моках HTTP (критерий D-4)."""
from __future__ import annotations

import json
import os
import unittest
from urllib.parse import parse_qs, urlsplit

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry

DOMAIN = "search"
DASHBOARDS_BODY = [{"uid": "fe9gm6guyzi0wd", "title": "Demo", "url": "/d/demo",
                    "type": "dash-db"}]
FOLDERS_BODY = [{"uid": "f1", "title": "Demo", "url": "/dashboards/f/f1",
                 "type": "dash-folder"}]


def tool_name(handler: str) -> str:
    for t in default_registry().all():
        if t.contract.module == DOMAIN and t.contract.go_handler == handler:
            return t.name
    raise AssertionError(handler)


class Ctx:
    def __init__(self, payload) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1
        self.mt = MockTransport(
            self.cfg, lambda req: HttpResponse(200, {}, json.dumps(payload).encode(), req.url)
        )
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c

    @property
    def requests(self):
        return self.mt.requests


class SearchTests(unittest.TestCase):
    def _call(self, handler, args, payload):
        reg = default_registry()
        ctx = Ctx(payload)
        res = reg.call(tool_name(handler), args, ctx)
        self.assertFalse(res["isError"])
        return json.loads(res["content"][0]["text"]), ctx

    def test_search_dashboards_shape_and_params(self):
        body = DASHBOARDS_BODY
        out, ctx = self._call("searchDashboards", {"query": "demo", "limit": 10, "page": 1}, body)
        self.assertEqual(out["total"], 1)
        self.assertFalse(out["hasMore"])
        hit = out["dashboards"][0]
        self.assertEqual(hit["uid"], "fe9gm6guyzi0wd")
        for field in ("title", "url"):
            self.assertIn(field, hit)
        params = parse_qs(urlsplit(ctx.requests[0].url).query)
        self.assertEqual(params["limit"], ["10"])
        self.assertEqual(params["page"], ["1"])
        self.assertEqual(params["query"], ["demo"])

    def test_limit_defaults_and_cap(self):
        body = [{"uid": f"u{i}", "title": f"t{i}", "url": "/d/u"} for i in range(3)]
        _, ctx = self._call("searchDashboards", {}, body)
        self.assertEqual(parse_qs(urlsplit(ctx.requests[0].url).query)["limit"], ["50"])
        _, ctx = self._call("searchDashboards", {"limit": 500}, body)
        self.assertEqual(parse_qs(urlsplit(ctx.requests[0].url).query)["limit"], ["100"])
        _, ctx = self._call("searchDashboards", {"limit": -1, "page": 0}, body)
        params = parse_qs(urlsplit(ctx.requests[0].url).query)
        self.assertEqual(params["limit"], ["50"])
        self.assertEqual(params["page"], ["1"])

    def test_has_more_is_heuristic(self):
        body = [{"uid": f"u{i}", "title": f"t{i}", "url": "/d/u"} for i in range(2)]
        out, _ = self._call("searchDashboards", {"limit": 2}, body)
        self.assertTrue(out["hasMore"], "len == limit => hasMore (эвристика Go)")

    def test_search_folders_type_filter(self):
        body = FOLDERS_BODY
        out, ctx = self._call("searchFolders", {"query": "demo"}, body)
        self.assertEqual(out["dashboards"][0]["type"], "dash-folder")
        self.assertNotIn("hasMore", out)
        params = parse_qs(urlsplit(ctx.requests[0].url).query)
        self.assertEqual(params["type"], ["dash-folder"])

    def test_client_error_text_passthrough(self):
        """Go не оборачивает ошибку клиента: текст HTTP-ошибки — как есть (SDD §6)."""
        cfg = Config(url="http://grafana.test:3000")
        mt = MockTransport(cfg, lambda req: HttpResponse(403, {}, b'{"message":"no"}', req.url))
        ctx = Ctx([])
        ctx._c = GrafanaClient(cfg, mt.transport)
        with self.assertRaises(McpgError) as exc:
            default_registry().call(tool_name("searchDashboards"), {"query": "demo"}, ctx)
        self.assertIn("403", str(exc.exception))


if __name__ == "__main__":
    unittest.main()
