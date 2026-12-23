"""Тесты save_chart (issue #37, PR-2): core panel + dashboard create/update."""
from __future__ import annotations

import json
import unittest

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry

DASH = {"dashboard": {"title": "D", "schemaVersion": 39,
                      "panels": [{"id": 1, "gridPos": {"x": 0, "y": 0, "w": 12, "h": 8}}]},
        "meta": {"folderUid": "f1"}}


def tool_name() -> str:
    for t in default_registry().all():
        if t.contract.go_handler == "saveChart":
            return t.name
    raise AssertionError("saveChart")


class Ctx:
    def __init__(self, version="12.3.0", post_status=200, post_body=None) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1

        notebook = {"apiVersion": "dashboard.grafana.app/v2beta1", "kind": "Notebook",
                    "metadata": {"name": "nb1", "resourceVersion": "1"},
                    "spec": {"title": "NB", "layout": {"kind": "NotebookLayout",
                                                       "spec": {"cells": []}},
                             "elements": {"panel-1": {"kind": "Panel",
                                                      "spec": {"id": 1}}}}}

        def responder(req):
            if "/api/frontend/settings" in req.url:
                return HttpResponse(200, {}, b'{"namespace":"default"}', req.url)
            if "/api/datasources/uid/" in req.url:
                return HttpResponse(200, {}, b'{"type":"prometheus"}', req.url)
            if "/notebooks" in req.url:
                if req.method == "GET":
                    return HttpResponse(200, {}, json.dumps(notebook).encode(), req.url)
                if req.method == "POST":
                    return HttpResponse(200, {}, json.dumps(notebook).encode(), req.url)
                return HttpResponse(200, {}, json.dumps(notebook).encode(), req.url)
            if "/api/health" in req.url:
                return HttpResponse(200, {}, json.dumps({"version": version}).encode(), req.url)
            if req.method == "GET" and "/api/dashboards/uid/" in req.url:
                return HttpResponse(200, {}, json.dumps(DASH).encode(), req.url)
            if req.method == "POST" and "/api/dashboards/db" in req.url:
                body = post_body or {"uid": "d1", "url": "/d/d1", "status": "success"}
                return HttpResponse(post_status, {}, json.dumps(body).encode(), req.url)
            return HttpResponse(404, {}, b"{}", req.url)

        self.mt = MockTransport(self.cfg, responder)
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c

    @property
    def requests(self):
        return self.mt.requests


def chart(**extra):
    value = {"type": "barchart", "datasourceUid": "prom",
             "queries": [{"expr": "up"}], "title": "Chart"}
    value.update(extra)
    return value


def call(args: dict, ctx=None):
    ctx = ctx or Ctx()
    result = default_registry().call(tool_name(), args, ctx)
    return result, ctx


class SaveChartTests(unittest.TestCase):
    def test_create_dashboard(self):
        result, ctx = call({"title": "New", "folderUid": "f1", "chart": chart()})
        self.assertFalse(result["isError"], result)
        out = json.loads(result["content"][0]["text"])
        self.assertEqual(out["dashboard"]["uid"], "d1")
        post = next(r for r in ctx.requests if r.method == "POST")
        body = json.loads(post.body.decode())
        self.assertEqual(body["folderUid"], "f1")
        panel = body["dashboard"]["panels"][0]
        self.assertEqual(panel["type"], "barchart")
        self.assertEqual(panel["id"], 1)
        self.assertEqual(panel["targets"][0]["expr"], "up")
        self.assertEqual(panel["datasource"], {"uid": "prom"})

    def test_create_notebook(self):
        result, ctx = call({"notebookTitle": "NB", "chart": chart()})
        out = json.loads(result["content"][0]["text"])
        self.assertEqual(out["notebook"]["uid"], "nb1")
        post = next(r for r in ctx.requests if r.method == "POST" and "/notebooks" in r.url)
        spec = json.loads(post.body.decode())["spec"]
        self.assertIn("panel-1", spec["elements"])
        self.assertEqual(spec["elements"]["panel-1"]["spec"]["vizConfig"]["group"], "barchart")

    def test_update_notebook_appends_panel(self):
        result, ctx = call({"notebookUid": "nb1", "chart": chart()})
        out = json.loads(result["content"][0]["text"])
        self.assertEqual(out["panel"]["id"], 2)
        put = next(r for r in ctx.requests if r.method == "PUT" and "/notebooks" in r.url)
        spec = json.loads(put.body.decode())["spec"]
        self.assertEqual(len(spec["layout"]["spec"]["cells"]), 1)
        self.assertIn("panel-2", spec["elements"])

    def test_update_dashboard_appends_panel(self):
        result, ctx = call({"dashboardUid": "d1", "chart": chart()})
        out = json.loads(result["content"][0]["text"])
        self.assertEqual(out["panel"]["id"], 2)
        post = next(r for r in ctx.requests if r.method == "POST")
        panel = json.loads(post.body.decode())["dashboard"]["panels"][-1]
        self.assertEqual(panel["id"], 2)
        self.assertEqual(panel["gridPos"]["y"], 8)

    def test_target_validation(self):
        for args in ({"chart": chart()},
                     {"title": "x", "dashboardUid": "d", "chart": chart()},
                     {"folderUid": "f", "chart": chart()}):
            with self.assertRaises(McpgError):
                call(args)

    def test_version_too_old(self):
        with self.assertRaises(McpgError) as exc:
            call({"title": "x", "chart": chart()}, Ctx(version="11.0.0"))
        self.assertIn("needs Grafana", str(exc.exception))

    def test_conflict_and_forbidden(self):
        with self.assertRaises(McpgError) as exc:
            call({"title": "x", "chart": chart()}, Ctx(post_status=412))
        self.assertIn("save-conflict", str(exc.exception))
        with self.assertRaises(McpgError) as exc:
            call({"title": "x", "chart": chart()}, Ctx(post_status=403))
        self.assertIn("save-forbidden", str(exc.exception))

    def test_no_core_panel(self):
        with self.assertRaises(McpgError):
            call({"title": "x", "chart": {"type": "boxplot"}})


if __name__ == "__main__":
    unittest.main()
