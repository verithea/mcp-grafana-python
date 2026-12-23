"""Тесты query_tempo_exceptions (issue #11): агрегация span search на моках."""
from __future__ import annotations

import json
import unittest

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.core.errors import McpgError
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry

DOMAIN = "tempo"


def tool_name(handler: str) -> str:
    for t in default_registry().all():
        if t.contract.module == DOMAIN and t.contract.go_handler == handler:
            return t.name
    raise AssertionError(handler)


class Ctx:
    def __init__(self, payload) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1

        def responder(req):
            if "/api/datasources/uid/tempo" in req.url and "/proxy/" not in req.url:
                return HttpResponse(200, {}, json.dumps({"type": "tempo"}).encode(), req.url)
            return HttpResponse(200, {}, json.dumps(payload).encode(), req.url)

        self.mt = MockTransport(self.cfg, responder)
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c

    @property
    def requests(self):
        return self.mt.requests


def _attr(key: str, value: str) -> dict:
    return {"key": key, "value": {"stringValue": value}}


def _search_payload() -> dict:
    def span(message: str, typ: str = "RuntimeError") -> dict:
        return {"startTimeUnixNano": "1765400000000000000",
                "attributes": [_attr("event.exception.message", message),
                               _attr("event.exception.type", typ),
                               _attr("resource.service.name", "checkout")]}
    return {"traces": [{"spanSets": [{
        "matched": 3,
        "spans": [span("timeout after 10 seconds"), span("timeout after 20 seconds")],
    }]}]}


class TempoExceptionsTests(unittest.TestCase):
    def test_groups_and_normalizes(self):
        reg = default_registry()
        ctx = Ctx(_search_payload())
        result = reg.call(tool_name("queryTempoExceptions"),
                          {"datasourceUid": "tempo"}, ctx)
        self.assertFalse(result["isError"])
        text = result["content"][0]["text"]
        self.assertIn("checkout", text)
        self.assertIn("RuntimeError", text)
        self.assertIn("<num>", text)
        self.assertEqual(text.count("<num>"), 1)  # обе строки в одной группе
        self.assertIn("OCCURRENCES", text)
        req = [r for r in ctx.requests if "/proxy/uid/tempo/api/search" in r.url][-1]
        self.assertIn("status+%3D+error", req.url)
        self.assertIn("spss=10", req.url)

    def test_pipeline_rejected(self):
        reg = default_registry()
        with self.assertRaises(McpgError) as exc:
            reg.call(tool_name("queryTempoExceptions"),
                     {"datasourceUid": "tempo", "query": "{ } | count_over_time()"},
                     Ctx({}))
        self.assertIn("one TraceQL spanset", str(exc.exception))

    def test_limit_validation(self):
        reg = default_registry()
        for limit in (-1, 301):
            with self.assertRaises(McpgError) as exc:
                reg.call(tool_name("queryTempoExceptions"),
                         {"datasourceUid": "tempo", "limit": limit}, Ctx({}))
            self.assertIn("limit must be from 1 to 300", str(exc.exception))


if __name__ == "__main__":
    unittest.main()
