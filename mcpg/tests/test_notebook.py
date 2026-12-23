"""Тесты домена notebook (issue #11): list/get, офлайн на моках HTTP."""
from __future__ import annotations

import base64
import json
import unittest

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry

DOMAIN = "notebook"


def tool_name(handler: str) -> str:
    for t in default_registry().all():
        if t.contract.module == DOMAIN and t.contract.go_handler == handler:
            return t.name
    raise AssertionError(handler)


class Ctx:
    def __init__(self, payload) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1
        self.mt = MockTransport(self.cfg, lambda req: HttpResponse(200, {}, json.dumps(
            {"namespace": "default", "appUrl": "http://grafana.test:3000"}
        ).encode(), req.url))
        self._c = GrafanaClient(self.cfg, self.mt.transport)
        self.payload = payload

    def grafana(self):
        return self._c

    @property
    def requests(self):
        return self.mt.requests


def _call(handler: str, args: dict, payload):
    reg = default_registry()
    ctx = Ctx(payload)
    # responder отдаёт settings, а данные — отдельно
    def responder(req):
        if "/api/frontend/settings" in req.url:
            return HttpResponse(200, {}, json.dumps(
                {"namespace": "default", "appUrl": "http://grafana.test:3000"}).encode(), req.url)
        return HttpResponse(200, {}, json.dumps(payload).encode(), req.url)
    ctx.mt.opener._responder = responder
    result = reg.call(tool_name(handler), args, ctx)
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"]), ctx


class NotebookTests(unittest.TestCase):
    def test_list_summaries_and_pagination(self):
        payload = {
            "items": [{
                "metadata": {"name": "uid1", "creationTimestamp": "2026-12-10T00:00:00Z"},
                "spec": {"title": "Ops", "tags": ["a"],
                         "layout": {"spec": {"cells": [{}, {}]}}},
            }],
            "metadata": {"continue": "token"},
        }
        out, ctx = _call("listNotebooks", {"limit": 5}, payload)
        self.assertEqual(out["notebooks"][0]["uid"], "uid1")
        self.assertEqual(out["notebooks"][0]["title"], "Ops")
        self.assertEqual(out["notebooks"][0]["cellCount"], 2)
        self.assertTrue(out["truncated"])
        req = [r for r in ctx.requests if "/apis/dashboard.grafana.app" in r.url][-1]
        self.assertIn("/namespaces/default/notebooks", req.url)
        self.assertIn("limit=5", req.url)

    def test_get_returns_full_resource(self):
        payload = {"apiVersion": "dashboard.grafana.app/v2beta1", "kind": "Notebook",
                   "metadata": {"name": "uid1"}, "spec": {"title": "Ops"}}
        out, ctx = _call("getNotebookByUID", {"uid": "uid1"}, payload)
        self.assertEqual(out["spec"]["title"], "Ops")
        self.assertIn("/notebooks/uid1", ctx.requests[-1].url)

    def test_search_posts_search_query(self):
        payload = {"items": [{
            "resource": {"name": "uid2"},
            "fields": {"title": "Match", "tags": ["x"]},
        }]}
        out, ctx = _call("searchNotebooks", {"query": "Match", "limit": 3}, payload)
        self.assertEqual(out[0]["uid"], "uid2")
        self.assertEqual(out[0]["title"], "Match")
        self.assertEqual(out[0]["tags"], ["x"])
        req = [r for r in ctx.requests if "/notebooks/search" in r.url][-1]
        self.assertEqual(req.method, "POST")
        body = json.loads(req.body.decode())
        self.assertEqual(body["kind"], "SearchQuery")
        self.assertEqual(body["where"]["text"]["value"], "Match")

    def test_search_requires_query(self):
        reg = default_registry()
        ctx = Ctx({})
        with self.assertRaises(McpgError) as exc:
            reg.call(tool_name("searchNotebooks"), {}, ctx)
        self.assertIn("query is required", str(exc.exception))

    def test_create_builds_spec(self):
        out, ctx = _call("createNotebook", {
            "title": "Ops", "tags": ["a"],
            "cells": [{"kind": "markdown", "text": "# hi"},
                      {"kind": "code", "code": "up"}],
        }, {"metadata": {"name": "new"}})
        self.assertEqual(out["metadata"]["name"], "new")
        req = [r for r in ctx.requests if r.method == "POST"][-1]
        body = json.loads(req.body.decode())
        self.assertEqual(body["kind"], "Notebook")
        self.assertEqual(body["metadata"]["generateName"], "notebook-")
        spec = body["spec"]
        self.assertEqual(spec["layout"]["kind"], "NotebookLayout")
        self.assertEqual(len(spec["layout"]["spec"]["cells"]), 2)
        code = spec["elements"]["code-1"]["spec"]["content"]
        self.assertEqual(code["spec"]["language"], "promql")

    def test_create_requires_title(self):
        reg = default_registry()
        with self.assertRaises(McpgError) as exc:
            reg.call(tool_name("createNotebook"), {}, Ctx({}))
        self.assertIn("title is required", str(exc.exception))

    def test_update_reads_metadata_then_puts(self):
        payload = {"metadata": {"name": "uid1", "resourceVersion": "5"},
                   "spec": {"title": "new"}}
        spec = {"title": "new", "layout": {"kind": "NotebookLayout"}}
        out, ctx = _call("updateNotebook",
                         {"uid": "uid1", "spec": spec}, payload)
        self.assertEqual(out["spec"]["title"], "new")
        methods = [r.method for r in ctx.requests
                   if "/apis/dashboard.grafana.app" in r.url]
        self.assertEqual(methods, ["GET", "PUT"])
        put = [r for r in ctx.requests if r.method == "PUT"][-1]
        body = json.loads(put.body.decode())
        self.assertEqual(body["metadata"]["resourceVersion"], "5")

    def test_update_rejects_stale_resource_version(self):
        reg = default_registry()
        ctx = Ctx({"metadata": {"resourceVersion": "6"}})
        with self.assertRaises(McpgError) as exc:
            reg.call(tool_name("updateNotebook"), {
                "uid": "uid1", "expectedResourceVersion": "5",
                "spec": {"layout": {"kind": "NotebookLayout"}}}, ctx)
        self.assertIn("changed since it was read", str(exc.exception))

    def test_update_rejects_bad_layout(self):
        reg = default_registry()
        with self.assertRaises(McpgError) as exc:
            reg.call(tool_name("updateNotebook"), {
                "uid": "uid1", "spec": {"layout": {"kind": "Other"}}}, Ctx({}))
        self.assertIn("NotebookLayout", str(exc.exception))

    def test_delete_message(self):
        out, ctx = _call("deleteNotebook", {"uid": "uid1"}, {})
        self.assertEqual(out["uid"], "uid1")
        req = [r for r in ctx.requests if "/apis/dashboard.grafana.app" in r.url][-1]
        self.assertEqual(req.method, "DELETE")
        self.assertIn("/notebooks/uid1", req.url)

    def test_render_pdf_embedded_resource(self):
        reg = default_registry()
        ctx = Ctx({})
        def responder(req):
            if "/api/frontend/settings" in req.url:
                return HttpResponse(200, {}, json.dumps(
                    {"namespace": "default", "appUrl": "http://grafana.test:3000"}).encode(), req.url)
            if "/render/notebooks/" in req.url:
                return HttpResponse(200, {"Content-Type": "application/pdf"},
                                    b"%PDF-1.4 test", req.url)
            return HttpResponse(200, {}, json.dumps(
                {"spec": {"title": "Ops", "timeSettings": {"from": "now-6h", "to": "now"}}}).encode(),
                req.url)
        ctx.mt.opener._responder = responder
        result = reg.call(tool_name("renderNotebookPDF"), {"uid": "uid1"}, ctx)
        self.assertFalse(result["isError"])
        self.assertEqual(result["content"][0]["type"], "text")
        self.assertIn("PDF", result["content"][0]["text"])
        blob = result["content"][1]["resource"]
        self.assertEqual(blob["mimeType"], "application/pdf")
        self.assertEqual(base64.b64decode(blob["blob"]), b"%PDF-1.4 test")

    def test_render_rejects_theme_and_html(self):
        reg = default_registry()
        ctx = Ctx({})
        with self.assertRaises(McpgError) as exc:
            reg.call(tool_name("renderNotebookPDF"), {"uid": "uid1", "theme": "blue"}, ctx)
        self.assertIn("theme must be light or dark", str(exc.exception))
        ctx2 = Ctx({})
        def responder(req):
            if "/api/frontend/settings" in req.url:
                return HttpResponse(200, {}, b'{"namespace":"default"}', req.url)
            if "/render/notebooks/" in req.url:
                return HttpResponse(200, {"Content-Type": "text/html"},
                                    b"<html>login</html>", req.url)
            return HttpResponse(200, {}, b'{"spec":{"title":"Ops"}}', req.url)
        ctx2.mt.opener._responder = responder
        with self.assertRaises(McpgError) as exc2:
            reg.call(tool_name("renderNotebookPDF"), {"uid": "uid1"}, ctx2)
        self.assertIn("expected a PDF", str(exc2.exception))

    def test_get_requires_uid(self):
        reg = default_registry()
        ctx = Ctx({})
        with self.assertRaises(McpgError) as exc:
            reg.call(tool_name("getNotebookByUID"), {}, ctx)
        self.assertIn("uid is required", str(exc.exception))


if __name__ == "__main__":
    unittest.main()
