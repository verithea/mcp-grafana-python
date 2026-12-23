"""Тесты analyze_loki_labels (issue #11): статический и live-режимы."""
from __future__ import annotations

import json
import unittest

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry


def tool_name() -> str:
    for t in default_registry().all():
        if t.contract.go_handler == "analyzeLokiLabels":
            return t.name
    raise AssertionError("analyzeLokiLabels")


class Ctx:
    def __init__(self) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1

        def responder(req):
            if "/api/datasources/uid/" in req.url and "/proxy/" not in req.url \
                    and "/resources/" not in req.url:
                return HttpResponse(200, {}, b'{"type":"loki"}', req.url)
            if "/labels" in req.url and "/label/" not in req.url:
                return HttpResponse(200, {}, b'{"data":["app","pod"]}', req.url)
            if "/label/app/values" in req.url:
                return HttpResponse(200, {}, b'{"data":["shop","api"]}', req.url)
            if "/label/pod/values" in req.url:
                return HttpResponse(200, {}, b'{"data":[]}', req.url)
            return HttpResponse(200, {}, b"{}", req.url)

        self.mt = MockTransport(self.cfg, responder)
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c


def call(args: dict) -> dict:
    ctx = Ctx()
    result = default_registry().call(tool_name(), args, ctx)
    assert result["isError"] is False, result
    return json.loads(result["content"][0]["text"])


class LokiLabelAnalyzerTests(unittest.TestCase):
    def test_static_verdicts_and_missing(self):
        out = call({"labels": [
            {"name": "app", "uniqueValues": 3},
            {"name": "pod", "uniqueValues": 50},
            {"name": "user_id", "unbounded": True},
            {"name": "custom", "uniqueValues": 5000},
        ], "expectedBaseLabels": ["app", "env"]})
        audit = out["audit"]
        verdicts = {a["label"]: a["verdict"] for a in audit["labels"]}
        self.assertEqual(verdicts["app"], "keep")
        self.assertEqual(verdicts["pod"], "move_to_metadata")
        self.assertEqual(verdicts["user_id"], "remove")
        self.assertEqual(verdicts["custom"], "remove")
        self.assertIn("env", audit["missingBaseLabels"])

    def test_live_cardinality(self):
        out = call({"datasourceUid": "loki", "maxLabels": 5})
        verdicts = {a["label"]: a for a in out["audit"]["labels"]}
        self.assertEqual(verdicts["app"]["uniqueValues"], 2)
        self.assertEqual(verdicts["pod"]["verdict"], "move_to_metadata")

    def test_perf_metrics(self):
        out = call({"labels": [{"name": "app"}],
                    "perfMetrics": {"executionTimeSec": 12, "totalLines": 100}})
        self.assertEqual(out["queryPerformance"]["verdict"], "slow")

    def test_requires_input(self):
        with self.assertRaises(McpgError):
            call({})


if __name__ == "__main__":
    unittest.main()
