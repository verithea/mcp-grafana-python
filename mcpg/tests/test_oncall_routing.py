"""#49: 3 OnCall-списка (oncall_routing) — публичный путь, нормализация, пагинация."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from mcpg.core.config import Config
from mcpg.core.context import ToolContext
from mcpg.tools import _util
from mcpg.tools import on_call_routing as ocr


class _Resp:
    def __init__(self, data):
        self.body = json.dumps(data).encode("utf-8")




def _body(result):
    return json.loads(result["content"][0]["text"])


class OncallRoutingTests(unittest.TestCase):
    def setUp(self):
        self.ctx = ToolContext(cfg=Config(url="http://grafana.test:3000", api_key="k", org_id=1))

    def test_list_chains_maps_and_filters(self):
        calls = []

        def fake(ctx, args, method, path, **kw):
            calls.append((method, path, kw.get("params")))
            return _Resp({"results": [{"id": "c1", "name": "A", "team_id": "t1"}], "next": None})

        with mock.patch.object(ocr, "oncall_request", side_effect=fake):
            out = _body(ocr.list_oncall_escalation_chains_handler({"name": "A", "page": 2}, self.ctx))
        self.assertEqual(out, [{"id": "c1", "name": "A", "teamId": "t1"}])
        self.assertEqual(calls[0], ("GET", "/escalation_chains/",
                                    {"page": 2, "name": "A"}))

    def test_chain_detail_with_policies_paginated(self):
        pages = [
            {"results": [{"id": "p1", "position": 0, "type": "notify_person",
                          "escalation_chain_id": "c1", "user_ids": ["u1"], "important": True}],
             "next": "http://x?page=2"},
            {"results": [{"id": "p2", "position": 1, "type": "wait",
                          "escalation_chain_id": "c1", "duration_seconds": 60}], "next": None},
        ]

        def fake(ctx, args, method, path, **kw):
            if path == "/escalation_chains/c1/":
                return _Resp({"id": "c1", "name": "A", "team_id": "t1"})
            return _Resp(pages.pop(0))

        with mock.patch.object(ocr, "oncall_request", side_effect=fake):
            out = _body(ocr.list_oncall_escalation_chains_handler({"chainId": "c1"}, self.ctx))
        self.assertEqual(out[0]["id"], "c1")
        self.assertEqual([p["id"] for p in out[0]["policies"]], ["p1", "p2"])
        self.assertEqual(out[0]["policies"][0]["userIds"], ["u1"])
        self.assertTrue(out[0]["policies"][0]["important"])
        self.assertEqual(out[0]["policies"][1]["durationSeconds"], 60)

    def test_integrations_list_default_route(self):
        def fake(ctx, args, method, path, **kw):
            return _Resp({"results": [{"id": "i1", "name": "I", "type": "webhook",
                                       "team_id": "t1",
                                       "default_route": {"escalation_chain_id": "c1"}}], "next": None})

        with mock.patch.object(ocr, "oncall_request", side_effect=fake):
            out = _body(ocr.list_oncall_integrations_handler({}, self.ctx))
        self.assertEqual(out, [{"id": "i1", "name": "I", "type": "webhook",
                                "teamId": "t1", "defaultRouteEscalationChainId": "c1"}])

    def test_integration_detail_routes_sorted_names_and_skip_errors(self):
        routes_pages = [
            {"results": [
                {"id": "r2", "position": 2, "is_default": True, "escalation_chain_id": "c2"},
                {"id": "r1", "position": 1, "filtering_term": "a: b", "filtering_term_type": "labels",
                 "filtering_labels": ["a:b"], "escalation_chain_id": "c1"},
            ], "next": None},
        ]

        def fake(ctx, args, method, path, **kw):
            if path == "/integrations/i1/":
                return _Resp({"id": "i1", "name": "I", "type": "webhook", "team_id": "t1"})
            if path == "/routes/":
                return _Resp(routes_pages.pop(0))
            if path == "/escalation_chains/c1/":
                return _Resp({"id": "c1", "name": "Chain One"})
            raise _util.ToolError("boom c2")

        with mock.patch.object(ocr, "oncall_request", side_effect=fake):
            out = _body(ocr.list_oncall_integrations_handler({"integrationId": "i1"}, self.ctx))
        routes = out[0]["routes"]
        self.assertEqual([r["id"] for r in routes], ["r1", "r2"])
        self.assertEqual(routes[0]["position"], 0)
        self.assertEqual(routes[0]["escalationChainName"], "Chain One")
        self.assertEqual(routes[1]["position"], 1)
        self.assertTrue(routes[1]["isDefault"])
        self.assertNotIn("escalationChainName", routes[1])

    def test_outgoing_webhooks_and_page_params(self):
        calls = []

        def fake(ctx, args, method, path, **kw):
            calls.append((path, kw.get("params")))
            return _Resp({"results": [{"id": "w1", "name": "W", "team_id": "t1",
                                       "trigger_type": "alert_firing", "enabled": True,
                                       "integration_ids": ["i1"]}], "next": None})

        with mock.patch.object(ocr, "oncall_request", side_effect=fake):
            out = _body(ocr.list_oncall_outgoing_webhooks_handler({"name": "W", "page": 3}, self.ctx))
        self.assertEqual(out, [{"id": "w1", "name": "W", "triggerType": "alert_firing",
                                "enabled": True, "teamId": "t1", "integrationIds": ["i1"]}])
        self.assertEqual(calls[0], ("/outgoing_webhooks/", {"page": 3, "name": "W"}))

    def test_page_invalid(self):
        with self.assertRaises(_util.ToolError):
            ocr.list_oncall_outgoing_webhooks_handler({"page": "x"}, self.ctx)
