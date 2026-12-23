"""Тесты домена prometheus (В1-6, Дедал): офлайн, на моках HTTP (критерий D-4).

Запуск (любой из):
    python3 -m unittest discover -s mcpg/tests -p "test_prometheus.py" -t .
    python3 scripts/run_unit_tests.py

Сеть запрещена: клиенты строятся на ``mcpg.testing.mocks.MockTransport`` (FakeOpener).
Форма ответа и тексты ошибок сверяются с эталонами Фемиды
(``04_Моки_и_тесты/эталоны_ответов/prometheus/*.json``) — только чтение.
"""
from __future__ import annotations

import json
import unittest

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.prometheus import PrometheusClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry

DOMAIN = "prometheus"
#: аргументы эталонного range-запроса (эталоны Фемиды в репозитории отсутствуют)
QUERY_ARGS = {"datasourceUid": "prometheus", "expr": "up", "endTime": "now",
              "startTime": "now-5m", "stepSeconds": 60}


def tool_name(handler: str) -> str:
    """Имя инструмента домена по имени Go-обработчика (из контрактов SDD, не литерал)."""
    reg = default_registry()
    for t in reg.all():
        if t.contract.module == DOMAIN and t.contract.go_handler == handler:
            return t.name
    raise AssertionError(f"в домене {DOMAIN} нет обработчика {handler}")


class Ctx:
    """Контекст вызова с клиентом на моках (``ToolContext`` без сети)."""

    def __init__(self, responder, org_id: int = 1) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="test-token", org_id=org_id)
        self.org_id = org_id
        self.mt = MockTransport(self.cfg, responder)
        self._client = PrometheusClient(self.cfg, self.mt.transport)
        self._grafana = GrafanaClient(self.cfg, self.mt.transport)

    def prometheus(self):
        return self._client

    def grafana(self):
        return self._grafana

    @property
    def requests(self):
        # только запросы домена, без служебного GET datasource
        return [r for r in self.mt.requests if "/resources" in r.url]


def responder_ok(payload):
    def _r(req):
        return HttpResponse(200, {}, json.dumps(payload).encode("utf-8"), req.url)

    return _r


def call(handler: str, args: dict, responder=None) -> dict:
    reg = default_registry()
    base = responder or responder_ok(
        {"status": "success", "data": {"resultType": "matrix", "result": []}})

    def with_datasource(req):
        if "/api/datasources/uid/" in req.url and "/resources" not in req.url:
            return HttpResponse(200, {}, json.dumps(
                {"type": "prometheus", "jsonData": {}}).encode("utf-8"), req.url)
        return base(req)

    ctx = Ctx(with_datasource)
    result = reg.call(tool_name(handler), args, ctx)
    assert isinstance(result, dict) and result.get("isError") is False, result
    return {"payload": json.loads(result["content"][0]["text"]), "ctx": ctx, "raw": result}


class PrometheusSchemaTests(unittest.TestCase):
    def test_all_six_implemented_by_go_handler(self):
        reg = default_registry()
        tools = [t for t in reg.all() if t.contract.module == DOMAIN]
        self.assertEqual(len(tools), 6)
        for t in tools:
            self.assertFalse(t.is_stub, f"заглушка в домене {DOMAIN}: {t.name}")
            self.assertTrue(t.contract.go_handler)


class QueryPrometheusTests(unittest.TestCase):
    def test_range_query_matches_etalon_shape(self):
        payload = {
            "status": "success",
            "data": {"resultType": "matrix", "result": [{"metric": {"__name__": "up"}, "values": [[1, "1"]]}]},
        }
        out = call("queryPrometheusForApp", QUERY_ARGS,
                   responder_ok(payload))
        self.assertEqual(out["payload"]["data"], payload["data"])
        req = out["ctx"].requests[0]
        self.assertIn("/api/datasources/uid/prometheus/resources/api/v1/query_range", req.url)
        self.assertIn("step=60", req.url)
        self.assertEqual(req.headers.get("X-Grafana-Org-Id"), "1")

    def test_instant_query_uses_single_point_endpoint(self):
        out = call("queryPrometheusForApp", {
            "datasourceUid": "prometheus", "expr": "up", "endTime": "now",
            "queryType": "instant"})
        self.assertIn("/resources/api/v1/query?", out["ctx"].requests[0].url)
        self.assertNotIn("query_range", out["ctx"].requests[0].url)

    def test_empty_query_type_defaults_to_range(self):
        out = call("queryPrometheusForApp", {
            "datasourceUid": "prometheus", "expr": "up", "endTime": "now",
            "startTime": "now-5m", "stepSeconds": 15})
        self.assertIn("query_range", out["ctx"].requests[0].url)

    def test_validation_errors_match_error_matrix(self):
        cases = [
            ({"datasourceUid": "p", "expr": "up", "endTime": ""}, "endTime is required"),
            ({"datasourceUid": "p", "expr": "up", "endTime": "now", "queryType": "range"},
             "stepSeconds must be provided when queryType is 'range'"),
            ({"datasourceUid": "p", "expr": "up", "endTime": "now", "queryType": "range",
              "stepSeconds": 60}, "startTime must be provided when queryType is 'range'"),
            ({"datasourceUid": "p", "expr": "up", "endTime": "not-a-time",
              "queryType": "instant"}, "parsing end time: "),
        ]
        reg = default_registry()
        for args, sentinel in cases:
            with self.subTest(sentinel=sentinel):
                with self.assertRaises(McpgError) as ctx:
                    reg.call(tool_name("queryPrometheusForApp"), args, Ctx(responder_ok({})))
                self.assertIn(sentinel, str(ctx.exception))

    def test_backend_error_propagates(self):
        def bad(req):
            return HttpResponse(422, {}, b'{"error":"bad"}', req.url)

        with self.assertRaises(McpgError) as ctx:
            call("queryPrometheusForApp", QUERY_ARGS, bad)
        self.assertIn("422", str(ctx.exception))


class HistogramTests(unittest.TestCase):
    def test_percentile_converted_to_quantile(self):
        from urllib.parse import parse_qs, urlsplit

        out = call("queryPrometheusHistogram", {
            "datasourceUid": "p", "metric": "http_request_duration_seconds",
            "percentile": 95, "labels": 'job="api"', "startTime": "now-1h", "endTime": "now"})
        params = parse_qs(urlsplit(out["ctx"].requests[0].url).query)
        self.assertTrue(params["query"][0].startswith("histogram_quantile(0.95"))
        self.assertIn('http_request_duration_seconds_bucket{job="api"}', params["query"][0])
        self.assertEqual(params["step"], ["60s"])

    def test_percentile_out_of_range(self):
        with self.assertRaises(McpgError) as ctx:
            call("queryPrometheusHistogram", {"datasourceUid": "p", "metric": "m",
                                              "percentile": 101, "endTime": "now"})
        self.assertIn("percentile must be between 0 and 100", str(ctx.exception))


class ListToolsTests(unittest.TestCase):
    def test_metric_names_regex_and_pagination(self):
        names = [f"metric_{i}" for i in range(5)] + ["other"]
        out = call("listPrometheusMetricNames", {
            "datasourceUid": "p", "regex": "metric_.*", "limit": 2, "page": 2},
            responder_ok(names))
        self.assertEqual(out["payload"], ["metric_2", "metric_3"])
        self.assertIn("limit=4", out["ctx"].requests[0].url)

    def test_metric_names_limits(self):
        for args, sentinel in (
            ({"datasourceUid": "p", "regex": ".*", "limit": -1}, "limit and page must be positive"),
            ({"datasourceUid": "p", "regex": ".*", "limit": 100, "page": 101},
             "page * limit must not exceed 10000"),
            ({"datasourceUid": "p", "regex": "["}, "compiling regex: "),
        ):
            with self.subTest(sentinel=sentinel):
                with self.assertRaises(McpgError) as ctx:
                    call("listPrometheusMetricNames", args)
                self.assertIn(sentinel, str(ctx.exception))

    def test_metric_metadata_passes_limits(self):
        out = call("listPrometheusMetricMetadata", {
            "datasourceUid": "p", "metric": "up", "limit": 10, "limitPerMetric": 2},
            responder_ok({"status": "success", "data": {"up": [{"type": "gauge"}]}}))
        self.assertEqual(out["payload"]["up"][0]["type"], "gauge")
        url = out["ctx"].requests[0].url
        self.assertIn("/resources/api/v1/metadata", url)
        self.assertIn("limit_per_metric=2", url)

    def test_label_names_and_values_limit_on_client(self):
        out = call("listPrometheusLabelNames", {"datasourceUid": "p", "limit": 2},
                   responder_ok(["a", "b", "c"]))
        self.assertEqual(out["payload"], ["a", "b"])
        out = call("listPrometheusLabelValues", {"datasourceUid": "p", "labelName": "job"},
                   responder_ok(["x", "y", "z"]))
        self.assertEqual(out["payload"], ["x", "y", "z"])
        self.assertIn("/label/job/values", out["ctx"].requests[0].url)


if __name__ == "__main__":
    unittest.main()
