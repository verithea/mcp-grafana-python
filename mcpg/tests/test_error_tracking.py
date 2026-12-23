"""Тесты error_tracking_projects_read (issue #11): операции чтения на моках."""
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

DOMAIN = "error_tracking"


def tool_name(handler: str = "errorTrackingProjectsRead") -> str:
    for t in default_registry().all():
        if t.contract.module == DOMAIN and t.contract.go_handler == handler:
            return t.name
    raise AssertionError(handler)


class Ctx:
    def __init__(self, payload) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1

        def responder(req):
            if "/api/frontend/settings" in req.url:
                return HttpResponse(200, {}, b'{"namespace":"default"}', req.url)
            return HttpResponse(200, {}, json.dumps(payload).encode(), req.url)

        self.mt = MockTransport(self.cfg, responder)
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c

    @property
    def requests(self):
        return [r for r in self.mt.requests if "/api/frontend/settings" not in r.url]


def call(args: dict, payload, handler: str = "errorTrackingProjectsRead") -> tuple[dict, Ctx]:
    ctx = Ctx(payload)
    result = default_registry().call(tool_name(handler), args, ctx)
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"]), ctx


class ErrorTrackingTests(unittest.TestCase):
    def test_list_drops_dsn_and_truncates(self):
        out, ctx = call({"operation": "list"}, {"projects": [
            {"id": 7, "name": "shop", "dsn": "secret"},
        ]})
        self.assertEqual(out["projects"][0]["name"], "shop")
        self.assertNotIn("dsn", out["projects"][0])
        self.assertFalse(out["truncated"])
        self.assertIn("/apis/error-tracking.ext.grafana.app/v0alpha1/namespaces/default/projects",
                      ctx.requests[-1].url)

    def test_get_resolves_name_to_id(self):
        ctx = Ctx({})

        def responder(req):
            if "/api/frontend/settings" in req.url:
                return HttpResponse(200, {}, b'{"namespace":"default"}', req.url)
            if "name=shop" in req.url:
                return HttpResponse(200, {}, b'{"projects":[{"id":7}]}', req.url)
            return HttpResponse(200, {}, b'{"id":7,"name":"shop"}', req.url)

        ctx.mt.opener._responder = responder
        result = default_registry().call(tool_name(), {"operation": "get", "project": "shop"}, ctx)
        self.assertFalse(result["isError"], result)
        self.assertIn("/projects/7", ctx.requests[-1].url)

    def test_timeline_has_window_and_bucket(self):
        out, ctx = call({"operation": "timeline", "project": "7",
                         "start": "2026-12-10T00:00:00Z",
                         "end": "2026-12-10T01:00:00Z", "bucket": "5m"},
                        {"data": []})
        self.assertIn("data", out)
        url = urlsplit(ctx.requests[-1].url)
        self.assertTrue(url.path.endswith("/projects/7/timeline"))
        params = parse_qs(url.query)
        self.assertEqual(params["bucket"], ["5m"])
        self.assertIn("from", params)
        self.assertIn("to", params)

    def test_field_values_requires_key(self):
        with self.assertRaises(McpgError) as exc:
            call({"operation": "list_field_values", "project": "7"}, {})
        self.assertIn("key is required", str(exc.exception))

    def test_create_project(self):
        out, ctx = call({"operation": "create", "name": "shop"},
                        {"id": 7, "name": "shop"}, "errorTrackingProjectsWrite")
        self.assertEqual(out["name"], "shop")
        req = ctx.requests[-1]
        self.assertEqual(req.method, "POST")
        body = json.loads(req.body.decode())
        self.assertEqual(body["name"], "shop")

    def test_create_requires_name(self):
        with self.assertRaises(McpgError) as exc:
            call({"operation": "create"}, {}, "errorTrackingProjectsWrite")
        self.assertIn("name is required", str(exc.exception))

    def test_update_requires_field(self):
        with self.assertRaises(McpgError) as exc:
            call({"operation": "update", "project": "7"}, {},
                 "errorTrackingProjectsWrite")
        self.assertIn("update needs", str(exc.exception))

    def test_sourcemaps_list_and_status(self):
        out, ctx = call({"operation": "list", "project": "7"},
                        {"sourcemaps": [{"file": "a.js"}],
                         "nextCursor": "c1"}, "errorTrackingSourcemapsRead")
        self.assertEqual(out["sourcemaps"][0]["file"], "a.js")
        self.assertTrue(out["truncated"])
        self.assertEqual(out["next_cursor"], "c1")
        self.assertIn("/projects/7/sourcemaps", ctx.requests[-1].url)
        with self.assertRaises(McpgError) as exc:
            call({"operation": "status", "project": "7"}, {},
                 "errorTrackingSourcemapsRead")
        self.assertIn("release is required", str(exc.exception))

    def test_sourcemaps_delete(self):
        out, ctx = call({"operation": "delete", "project": "7",
                         "release": "v1", "file": "a.js"}, {"deleted": 1},
                        "errorTrackingSourcemapsWrite")
        self.assertEqual(out["deleted"], 1)
        req = ctx.requests[-1]
        self.assertEqual(req.method, "DELETE")
        self.assertIn("release=v1", req.url)
        self.assertIn("file=a.js", req.url)

    def test_heatmaps_list_and_data(self):
        out, ctx = call({"operation": "list"}, {"heatmaps": [{"id": 5, "name": "h"}]},
                        "errorTrackingHeatmapsRead")
        self.assertEqual(out["heatmaps"][0]["name"], "h")
        self.assertTrue(ctx.requests[-1].url.endswith("/heatmaps"))
        out, ctx = call({"operation": "data", "heatmap": "5",
                         "day": "2026-12-10T00:00:00Z"}, {"data": []},
                        "errorTrackingHeatmapsRead")
        self.assertIn("data", out)
        self.assertIn("/heatmaps/5/data", ctx.requests[-1].url)
        self.assertIn("day=2026-12-10T00%3A00%3A00Z", ctx.requests[-1].url)

    def test_heatmaps_breakdown_requires_window(self):
        with self.assertRaises(McpgError) as exc:
            call({"operation": "breakdown", "heatmap": "5"}, {},
                 "errorTrackingHeatmapsRead")
        self.assertIn("start and end are required", str(exc.exception))

    def test_heatmaps_create_resolves_projects(self):
        out, ctx = call({"operation": "create", "name": "h",
                         "custom_field_key": "env", "window_days": 7,
                         "projects": ["7"]}, {"id": 5, "name": "h"},
                        "errorTrackingHeatmapsWrite")
        self.assertEqual(out["id"], 5)
        body = json.loads(ctx.requests[-1].body.decode())
        self.assertEqual(body["customFieldKey"], "env")
        self.assertEqual(body["projectIds"], [7])

    def test_errors_list_project_and_inbox(self):
        out, ctx = call({"operation": "list", "project": "7", "limit": 5},
                        {"errors": [], "total": 0}, "errorTrackingErrorsRead")
        self.assertEqual(out["total"], 0)
        self.assertIn("/projects/7/errors", ctx.requests[-1].url)
        self.assertIn("limit=5", ctx.requests[-1].url)
        out, ctx = call({"operation": "list"}, {"errors": []},
                        "errorTrackingErrorsRead")
        self.assertIn("/inbox", ctx.requests[-1].url)

    def test_errors_summary_and_get(self):
        out, ctx = call({"operation": "summary", "project": "7"},
                        {"newCount": 1}, "errorTrackingErrorsRead")
        self.assertEqual(out["newCount"], 1)
        self.assertIn("/inbox/summary", ctx.requests[-1].url)
        with self.assertRaises(McpgError) as exc:
            call({"operation": "get", "project": "7"}, {},
                 "errorTrackingErrorsRead")
        self.assertIn("error_id is required", str(exc.exception))

    def test_errors_timeline_events_users(self):
        out, ctx = call({"operation": "timeline", "project": "7", "error_id": 3,
                         "bucket": "1h"}, {"cells": []},
                        "errorTrackingErrorsRead")
        self.assertIn("/projects/7/errors/3/timeline", ctx.requests[-1].url)
        self.assertIn("bucket=1h", ctx.requests[-1].url)
        out, ctx = call({"operation": "list_events", "project": "7"},
                        {"events": []}, "errorTrackingErrorsRead")
        self.assertIn("/projects/7/rawEvents", ctx.requests[-1].url)
        out, ctx = call({"operation": "list_users", "project": "7"},
                        {"users": []}, "errorTrackingErrorsRead")
        self.assertIn("/projects/7/users", ctx.requests[-1].url)

    def test_errors_write_update_and_validation(self):
        ctx = Ctx({})

        def responder(req):
            if "/api/frontend/settings" in req.url:
                return HttpResponse(200, {}, b'{"namespace":"default"}', req.url)
            status = "resolved" if req.method == "PATCH" else "open"
            return HttpResponse(200, {}, json.dumps(
                {"id": 3, "status": status}).encode(), req.url)

        ctx.mt.opener._responder = responder
        result = default_registry().call(
            tool_name("errorTrackingErrorsWrite"),
            {"operation": "update", "project": "7",
             "error_ids": [3], "status": "resolved"}, ctx)
        self.assertFalse(result["isError"], result)
        out = json.loads(result["content"][0]["text"])
        self.assertEqual(out["changed"], 1)
        methods = [r.method for r in ctx.requests
                   if "/projects/7/errors/3" in r.url]
        self.assertEqual(methods, ["GET", "PATCH"])
        with self.assertRaises(McpgError) as exc:
            call({"operation": "update", "project": "7", "error_ids": []},
                 {}, "errorTrackingErrorsWrite")
        self.assertIn("1 to 100 error_ids", str(exc.exception))
        with self.assertRaises(McpgError) as exc:
            call({"operation": "update", "project": "7", "error_ids": [3],
                  "reviewed": False}, {}, "errorTrackingErrorsWrite")
        self.assertIn("cannot be undone", str(exc.exception))

    def test_errors_write_assignee_me(self):
        payload = {"projects": [{"id": 7}]}

        def responder(req):
            if "/api/frontend/settings" in req.url:
                return HttpResponse(200, {}, b'{"namespace":"default"}', req.url)
            if "/api/user" in req.url:
                return HttpResponse(200, {}, b'{"uid":"u-1"}', req.url)
            if "name=shop" in req.url:
                return HttpResponse(200, {}, b'{"projects":[{"id":7}]}', req.url)
            return HttpResponse(200, {}, b'{"ok":true}', req.url)

        ctx = Ctx({})
        ctx.mt.opener._responder = responder
        result = default_registry().call(
            tool_name("errorTrackingErrorsWrite"),
            {"operation": "add_assignee", "project": "shop", "error_id": 3,
             "user_uid": "me"}, ctx)
        self.assertFalse(result["isError"], result)
        self.assertIn("/projects/7/errors/3/assignees/u-1", ctx.requests[-1].url)
        self.assertEqual(ctx.requests[-1].method, "PUT")

    def test_unknown_operation(self):
        with self.assertRaises(McpgError) as exc:
            call({"operation": "nope"}, {})
        self.assertIn("unknown operation", str(exc.exception))


if __name__ == "__main__":
    unittest.main()
