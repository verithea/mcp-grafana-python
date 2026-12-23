"""0.2/#49: публичный query_datasource — общий путь с render_grafana_app."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from mcpg.core.config import Config
from mcpg.core.context import ToolContext
from mcpg.tools import _util
from mcpg.tools import new_datasource_values as qd


def _body(result):
    return json.loads(result["content"][0]["text"])


class QueryDatasourcePublicTests(unittest.TestCase):
    def setUp(self):
        self.ctx = ToolContext(cfg=Config(url="http://grafana.test:3000", api_key="k", org_id=1))

    def test_query_posts_to_ds_query_and_returns_results(self):
        calls = []

        def fake(ctx, method, path, **kw):
            calls.append((method, path, kw))
            return _Resp({"results": {"A": {"frames": [{"data": {"values": [[1, 2]]}}]}}})

        with mock.patch.object(_util, "grafana_request", side_effect=fake):
            out = _body(qd.query_datasource_handler(
                {"datasourceUid": "ds1", "queries": [{"expr": "up"}],
                 "from": "now-15m", "to": "now"}, self.ctx))
        self.assertEqual(calls[0][0], "POST")
        self.assertEqual(calls[0][1], "/api/ds/query")
        payload = calls[0][2]["json_payload"]
        self.assertEqual(payload["queries"][0]["refId"], "A")
        self.assertEqual(payload["queries"][0]["datasource"], {"uid": "ds1"})
        self.assertEqual(out["datasourceUid"], "ds1")
        self.assertIn("A", out["results"])

    def test_validation_errors(self):
        with self.assertRaises(_util.ToolError):
            qd.query_datasource_handler({"queries": [{}]}, self.ctx)
        with self.assertRaises(_util.ToolError):
            qd.query_datasource_handler({"datasourceUid": "ds1", "queries": []}, self.ctx)
        with self.assertRaises(_util.ToolError):
            qd.query_datasource_handler({"datasourceUid": "ds1", "queries": ["x"]}, self.ctx)


class _Resp:
    def __init__(self, data):
        self.body = json.dumps(data).encode("utf-8")
