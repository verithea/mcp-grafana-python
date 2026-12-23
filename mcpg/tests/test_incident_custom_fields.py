"""Тест list_incident_custom_fields (issue #11): маппинг/фильтр архивных."""
from __future__ import annotations

import json
import unittest

from mcpg.clients.grafana import GrafanaClient
from mcpg.clients.transport import HttpResponse
from mcpg.core.config import Config
from mcpg.testing.mocks import MockTransport
from mcpg.tools.registry import default_registry

FIELDS = {"fields": [
    {"uuid": "u1", "name": "Team", "type": "single-select", "required": True,
     "selectoptions": [{"uuid": "o1", "label": "DB", "value": "db"}]},
    {"uuid": "u2", "name": "Old", "type": "text", "archived": True},
]}


class Ctx:
    def __init__(self) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1
        self.mt = MockTransport(self.cfg, lambda req: HttpResponse(
            200, {}, json.dumps(FIELDS).encode(), req.url))
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c


def tool_name() -> str:
    for t in default_registry().all():
        if t.contract.go_handler == "listIncidentCustomFields":
            return t.name
    raise AssertionError("listIncidentCustomFields")


class IncidentCustomFieldsTests(unittest.TestCase):
    def test_fields_and_archived_filter(self):
        ctx = Ctx()
        result = default_registry().call(tool_name(), {}, ctx)
        self.assertFalse(result["isError"], result)
        data = json.loads(result["content"][0]["text"])
        self.assertEqual(len(data["fields"]), 1)
        field = data["fields"][0]
        self.assertEqual(field["name"], "Team")
        self.assertEqual(field["options"][0]["label"], "DB")

    def test_include_archived_and_body(self):
        ctx = Ctx()
        result = default_registry().call(tool_name(), {"includeArchived": True}, ctx)
        data = json.loads(result["content"][0]["text"])
        self.assertEqual(len(data["fields"]), 2)
        req = ctx.mt.requests[-1]
        self.assertIn("/FieldsService.GetFields", req.url)
        self.assertEqual(json.loads(req.body.decode()), {"domainName": "incident"})


if __name__ == "__main__":
    unittest.main()
