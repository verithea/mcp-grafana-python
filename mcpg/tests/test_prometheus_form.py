"""Тесты Prometheus GET (D-1) и пути label names (D-2): офлайн, на моках HTTP.

Запуск: python3 -m unittest discover -s mcpg/tests \
    -p "test_prometheus_form.py" -t .
"""
import json
import unittest
from urllib.parse import parse_qs, urlsplit

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry


def tool_name(handler):
    for t in default_registry().all():
        if t.contract.module == "prometheus" and t.contract.go_handler == handler:
            return t.name
    raise AssertionError("no tool for handler %r" % (handler,))


class Ctx:
    def __init__(self, payload, datasource=None):
        cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.cfg = cfg
        self.org_id = 1
        if datasource is None:
            datasource = {"type": "prometheus", "jsonData": {}}

        def responder(req):
            if "/resources" not in req.url and "/api/datasources/uid/" in req.url:
                return HttpResponse(200, {}, json.dumps(datasource).encode(), req.url)
            return HttpResponse(200, {}, json.dumps(payload).encode(), req.url)

        self.mt = MockTransport(cfg, responder)
        self._c = GrafanaClient(cfg, self.mt.transport)

    def grafana(self):
        return self._c

    @property
    def requests(self):
        return self.mt.requests


def call(handler, args, payload, datasource=None):
    ctx = Ctx(payload, datasource)
    result = default_registry().call(tool_name(handler), args, ctx)
    assert result["isError"] is False
    return json.loads(result["content"][0]["text"]), ctx


def find(ctx, part):
    for req in ctx.requests:
        if part in req.url:
            return req
    raise AssertionError("no request with %r" % part)


class PrometheusGetTests(unittest.TestCase):
    def assert_resources_are_get(self, ctx):
        for req in ctx.requests:
            if "/resources" in req.url:
                self.assertEqual(req.method, "GET")

    def test_query_prometheus_uses_get(self):
        payload = {"status": "success", "data": {"resultType": "vector", "result": []}}
        args = {"datasourceUid": "prometheus", "expr": "up", "endTime": "now",
                "queryType": "instant"}
        _d, ctx = call("queryPrometheusForApp", args, payload)
        req = find(ctx, "/resources/api/v1/query")
        self.assertNotIn("query_range", req.url)
        self.assertEqual(req.method, "GET")
        self.assertEqual(parse_qs(urlsplit(req.url).query)["query"], ["up"])
        self.assertIsNone(req.body)
        self.assert_resources_are_get(ctx)

    def test_label_values_uses_get_with_matches(self):
        payload = {"status": "success", "data": ["gitea"]}
        args = {"datasourceUid": "prometheus", "labelName": "job",
                "matches": [{"filters": [{"name": "job", "type": "=", "value": "gitea"}]}]}
        _d, ctx = call("listPrometheusLabelValues", args, payload)
        req = find(ctx, "/api/v1/label/job/values")
        self.assertEqual(req.method, "GET")
        self.assertEqual(parse_qs(urlsplit(req.url).query)["match[]"], ["{job='gitea'}"])
        self.assertIsNone(req.body)
        self.assert_resources_are_get(ctx)

    def test_metric_names_uses_get(self):
        payload = {"status": "success", "data": ["up", "up_total"]}
        args = {"datasourceUid": "prometheus"}
        _d, ctx = call("listPrometheusMetricNames", args, payload)
        req = find(ctx, "/api/v1/label/__name__/values")
        self.assertEqual(req.method, "GET")
        self.assertEqual(parse_qs(urlsplit(req.url).query)["limit"], ["10"])
        self.assertIsNone(req.body)
        self.assert_resources_are_get(ctx)

    def test_label_names_uses_get_labels_endpoint(self):
        payload = {"status": "success", "data": ["__name__", "job"]}
        args = {"datasourceUid": "prometheus", "startRfc3339": "2026-12-10T00:00:00Z",
                "endRfc3339": "2026-12-10T01:00:00Z",
                "matches": [{"filters": [{"name": "job", "type": "=", "value": "gitea"}]}]}
        _d, ctx = call("listPrometheusLabelNames", args, payload)
        req = find(ctx, "/resources/api/v1/labels")
        self.assertEqual(req.method, "GET")
        url = urlsplit(req.url)
        self.assertTrue(url.path.endswith("/api/v1/labels"))
        self.assertNotIn("/label//values", req.url)
        params = parse_qs(url.query)
        self.assertEqual(params["match[]"], ["{job='gitea'}"])
        self.assertIn("start", params)
        self.assertIsNone(req.body)
        self.assert_resources_are_get(ctx)


if __name__ == "__main__":
    unittest.main()
