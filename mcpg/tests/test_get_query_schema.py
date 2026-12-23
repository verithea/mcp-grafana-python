"""0.2/#49: get_query_schema — заметки, декларативная спецификация, примеры."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from mcpg.core.config import Config
from mcpg.core.context import ToolContext
from mcpg.tools import _util
from mcpg.tools import get_query_schema as gqs


class _Resp:
    def __init__(self, data, status=200):
        self.status = status
        self.body = json.dumps(data).encode("utf-8")


def _text(res):
    return res["content"][0]["text"]


class GetQuerySchemaTests(unittest.TestCase):
    def setUp(self):
        self.ctx = ToolContext(cfg=Config(url="http://grafana.test:3000", api_key="k"))

    def test_prometheus_notes_and_no_examples(self):
        with mock.patch.object(_util, "datasource", return_value={"uid": "p1", "type": "prometheus", "name": "Prom"}), \
             mock.patch.object(_util, "grafana_request", return_value=_Resp([])):
            text = _text(gqs.get_query_schema_handler({"datasourceUid": "p1"}, self.ctx))
        self.assertIn("Prom (prometheus): query object fields", text)
        self.assertIn("expr: the PromQL expression", text)
        self.assertIn("No dashboard queries for this data source type were found.", text)

    def test_notes_reject_named_type(self):
        with mock.patch.object(_util, "datasource", return_value={"uid": "p1", "type": "loki", "name": "Loki"}):
            with self.assertRaises(_util.ToolError):
                gqs.get_query_schema_handler({"datasourceUid": "p1", "type": "x"}, self.ctx)

    def test_declarative_list_and_named_query(self):
        spec = {"services": ["s1"], "$defs": {
            "services": {"s1": {"type": "x", "name": "Service", "queries": ["q1"]}},
            "queries": {"q1": {"name": "Q1", "description": "One query",
                               "params": [{"key": "p", "type": "string", "required": True,
                                           "description": "Параметр"}]}}}}

        def fake(ctx, method, path, **kw):
            if path.endswith("/resources/spec/query"):
                return _Resp(spec)
            if path.endswith("/resources/spec/query/q1"):
                return _Resp(spec["$defs"]["queries"]["q1"])
            if path.startswith("/api/search"):
                return _Resp([])
            raise AssertionError(path)

        with mock.patch.object(_util, "datasource", return_value={"uid": "d1", "type": "decl", "name": "Decl"}), \
             mock.patch.object(_util, "grafana_request", side_effect=fake):
            text = _text(gqs.get_query_schema_handler({"datasourceUid": "d1"}, self.ctx))
            self.assertIn("query definitions from the plugin's backend", text)
            self.assertIn('"serviceId":"<service>"', text)
            self.assertIn("  q1: One query", text)
            text2 = _text(gqs.get_query_schema_handler({"datasourceUid": "d1", "type": "q1"}, self.ctx))
            self.assertIn('"serviceId":"s1","queryType":"q1"', text2)
            self.assertIn("p (string, required): Параметр", text2)

    def test_plugin_settings_fallback_version(self):
        def fake(ctx, method, path, **kw):
            if "/resources/spec/query" in path:
                return _Resp({"error": "not found"}, status=404)
            if path.endswith("/api/plugins/custom/settings"):
                return _Resp({"module": "module.js", "info": {"version": "1.2.3"}})
            if path.startswith("/api/search"):
                return _Resp([])
            raise AssertionError(path)

        with mock.patch.object(_util, "datasource", return_value={"uid": "c1", "type": "custom", "name": "Custom"}), \
             mock.patch.object(_util, "grafana_request", side_effect=fake):
            text = _text(gqs.get_query_schema_handler({"datasourceUid": "c1"}, self.ctx))
        self.assertIn("Custom (custom 1.2.3): no query model found", text)
        self.assertIn("not read by this Python port", text)

    def test_examples_from_dashboard(self):
        def fake(ctx, method, path, **kw):
            if path.endswith("/resources/spec/query"):
                return _Resp({"error": "not found"}, status=404)
            if path.endswith("/api/plugins/prometheus/settings"):
                return _Resp({"module": "module.js", "info": {"version": "2.0"}})
            if path.startswith("/api/search"):
                return _Resp([{"uid": "dash1"}])
            if path.endswith("/api/dashboards/uid/dash1"):
                return _Resp({"dashboard": {"panels": [{"targets": [
                    {"refId": "A", "expr": "up", "datasource": {"uid": "p1", "type": "prometheus"}},
                    {"refId": "B", "expr": "up", "datasource": {"uid": "p1", "type": "prometheus"}},
                    {"refId": "C", "expr": "up", "hide": True, "datasource": {"uid": "p1", "type": "prometheus"}}]}]}})
            raise AssertionError(path)

        with mock.patch.object(_util, "datasource", return_value={"uid": "p1", "type": "loki", "name": "Loki"}), \
             mock.patch.object(_util, "grafana_request", side_effect=fake):
            text = _text(gqs.get_query_schema_handler({"datasourceUid": "p1"}, self.ctx))
        self.assertIn("Queries from dashboards on this Grafana", text)
        self.assertIn('"refId": "A"', text)
        self.assertNotIn("hide", text)


if __name__ == "__main__":
    unittest.main()
