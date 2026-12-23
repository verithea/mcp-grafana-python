"""Тесты домена loki (В1-6): офлайн, на моках HTTP (критерий D-4).

Эталоны/фикстуры 04_Моки_и_тесты в репозитории отсутствуют — тела inline.
"""
from __future__ import annotations

import json
import unittest
from urllib.parse import parse_qs, urlsplit

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.loki import LokiClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry

DOMAIN = "loki"
LOKI_ARGS = {"datasourceUid": "loki", "logql": "{}"}
LOKI_LABEL_ARGS = {"datasourceUid": "loki"}
STREAMS_BODY = {
    "status": "success",
    "data": {"resultType": "streams", "result": [{
        "stream": {"job": "varlogs"},
        "values": [[1000000000, "line0"], [2000000000, "line1"]],
    }], "stats": {}},
}
STATS_BODY = {"streams": 1, "chunks": 2, "entries": 2, "bytes": 512}
PATTERNS_BODY = {
    "status": "success",
    "data": [
        {"pattern": "level=<_> msg=<_> status=<_>",
         "samples": [[1, 3], [2, 4]]},
        {"pattern": "other", "samples": [[1, 1], [2, 0]]},
    ],
}


def tool_name(handler: str) -> str:
    for t in default_registry().all():
        if t.contract.module == DOMAIN and t.contract.go_handler == handler:
            return t.name
    raise AssertionError(handler)


class Ctx:
    def __init__(self, reply) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1

        def with_datasource(req):
            if "/api/datasources/uid/" in req.url and "/proxy/" not in req.url \
                    and "/resources" not in req.url:
                return HttpResponse(200, {}, json.dumps({"type": "loki"}).encode(), req.url)
            return reply(req)

        self.mt = MockTransport(self.cfg, with_datasource)
        self._c = LokiClient(self.cfg, self.mt.transport)
        self._g = GrafanaClient(self.cfg, self.mt.transport)

    def loki(self):
        return self._c

    def grafana(self):
        return self._g

    @property
    def requests(self):
        return [r for r in self.mt.requests
                if not ("/datasources/uid/" in r.url and "/proxy/" not in r.url
                        and "/resources" not in r.url)]


def reply_ok(body):
    return lambda req: HttpResponse(200, {}, json.dumps(body).encode(), req.url)


class LokiTests(unittest.TestCase):
    def _call(self, handler, args, reply):
        ctx = Ctx(reply)
        res = default_registry().call(tool_name(handler), args, ctx)
        self.assertFalse(res["isError"], res)
        return json.loads(res["content"][0]["text"]), ctx

    def test_label_names_matches_etalon(self):
        out, ctx = self._call("listLokiLabelNames", LOKI_LABEL_ARGS,
                              reply_ok({"status": "success", "data": ["job"]}))
        self.assertEqual(out["data"], ["job"])
        self.assertIn("/api/datasources/proxy/uid/loki/loki/api/v1/labels",
                      ctx.requests[0].url)

    def test_label_values_matches_etalon(self):
        out, ctx = self._call("listLokiLabelValues",
                              {"datasourceUid": "loki", "labelName": "container"},
                              reply_ok({"status": "success", "data": ["app"]}))
        self.assertEqual(out["data"], ["app"])
        self.assertIn("/label/container/values", ctx.requests[0].url)

    def test_proxy_path_falls_back_to_resources_on_404(self):
        body = {"status": "success", "data": ["job"]}

        def reply(req):
            if "/datasources/proxy/" in req.url:
                return HttpResponse(404, {}, b"not found", req.url)
            return HttpResponse(200, {}, json.dumps(body).encode(), req.url)

        out, ctx = self._call("listLokiLabelNames", {"datasourceUid": "loki"}, reply)
        self.assertEqual(out["data"], ["job"])
        self.assertEqual(len(ctx.requests), 2)
        self.assertIn("/resources/loki/api/v1/labels", ctx.requests[1].url)

    def test_query_logs_streams_shape(self):
        out, ctx = self._call("queryLokiLogs", dict(LOKI_ARGS, limit=10),
                              reply_ok(STREAMS_BODY))
        self.assertIsInstance(out["data"], list)
        self.assertEqual(len(out["data"]), 2)
        entry = out["data"][0]
        for field in ("labels", "timestamp", "line"):
            self.assertIn(field, entry)
        self.assertEqual(entry["labels"]["job"], "varlogs")
        meta = out["metadata"]
        for field in ("linesReturned", "maxLinesAllowed", "resultsTruncated",
                      "totalLinesScanned"):
            self.assertIn(field, meta)
        self.assertFalse(meta["resultsTruncated"])
        params = parse_qs(urlsplit(ctx.requests[0].url).query)
        self.assertEqual(params["limit"], ["11"])
        self.assertEqual(params["direction"], ["backward"])

    def test_query_logs_truncation_marks_metadata(self):
        streams = [{"stream": {"job": "varlogs"},
                    "values": [[1_000_000_000 * i, f"line{i}"] for i in range(12)]}]
        body = {"status": "success", "data": {"resultType": "streams",
                                              "result": streams, "stats": {}}}
        out, _ = self._call("queryLokiLogs", dict(LOKI_ARGS, limit=10), reply_ok(body))
        self.assertEqual(len(out["data"]), 10)
        self.assertTrue(out["metadata"]["resultsTruncated"])
        self.assertEqual(out["metadata"]["maxLinesAllowed"], 10)

    def test_query_logs_compact_returns_streams_and_empty_data(self):
        out, _ = self._call("queryLokiLogs", dict(LOKI_ARGS, limit=10, format="compact"),
                            reply_ok(STREAMS_BODY))
        self.assertEqual(out["data"], [])
        self.assertIn("streams", out)
        self.assertIn("lines", out["streams"][0])
        self.assertEqual(len(out["streams"][0]["lines"]), 2)

    def test_query_logs_default_time_window_adds_hints(self):
        body = {"status": "success", "data": {"resultType": "streams",
                                              "result": [], "stats": {}}}
        out, ctx = self._call("queryLokiLogs", LOKI_ARGS, reply_ok(body))
        params = parse_qs(urlsplit(ctx.requests[0].url).query)
        self.assertIn("start", params)
        self.assertIn("end", params)
        self.assertIn("hints", out)

    def test_query_logs_errors(self):
        cases = [
            ({"datasourceUid": "loki", "logql": "  "}, "logql is required"),
            (dict(LOKI_ARGS, format="wide"), "invalid format"),
            (dict(LOKI_ARGS, startRfc3339="bad"), "invalid start time: "),
        ]
        for args, sentinel in cases:
            with self.subTest(sentinel=sentinel):
                with self.assertRaises(McpgError) as ctx:
                    self._call("queryLokiLogs", args, reply_ok({}))
                self.assertIn(sentinel, str(ctx.exception))

    def test_query_logs_unsupported_result_type(self):
        body = {"status": "success", "data": {"resultType": "scalar", "result": [1, "2"]}}
        with self.assertRaises(McpgError) as ctx:
            self._call("queryLokiLogs", LOKI_ARGS, reply_ok(body))
        self.assertIn("unsupported result type: scalar", str(ctx.exception))

    def test_query_stats_matches_etalon(self):
        out, ctx = self._call("queryLokiStats", LOKI_ARGS, reply_ok(STATS_BODY))
        self.assertEqual(out, STATS_BODY)
        self.assertIn("/loki/api/v1/index/stats", ctx.requests[0].url)

    def test_query_patterns_totals_from_samples(self):
        out, ctx = self._call("queryLokiPatterns", LOKI_ARGS, reply_ok(PATTERNS_BODY))
        self.assertEqual(out["data"][0]["pattern"], "level=<_> msg=<_> status=<_>")
        self.assertEqual(out["data"][0]["totalCount"], 7)
        self.assertEqual(out["data"][1]["totalCount"], 1)
        self.assertIn("/loki/api/v1/patterns", ctx.requests[0].url)

    def test_status_500_propagates(self):
        def reply(req):
            return HttpResponse(500, {}, b'{"error":"boom"}', req.url)

        with self.assertRaises(McpgError) as ctx:
            self._call("queryLokiStats", LOKI_ARGS, reply)
        self.assertIn("500", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
