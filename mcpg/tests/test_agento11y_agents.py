"""Тест manageAgento11yAgents (issue #11): привязка и валидация операций."""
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
        if t.contract.go_handler == "manageAgento11yAgents":
            return t.name
    raise AssertionError("manageAgento11yAgents")


class Ctx:
    def __init__(self) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1
        self.mt = MockTransport(self.cfg, lambda req: HttpResponse(
            200, {}, json.dumps({"agents": [{"name": "a"}]}).encode(), req.url))
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c


class Agento11yAgentsTests(unittest.TestCase):
    def test_list_agents(self):
        ctx = Ctx()
        result = default_registry().call(tool_name(), {"operation": "list"}, ctx)
        self.assertFalse(result["isError"], result)
        self.assertIn("agents", json.loads(result["content"][0]["text"]))
        self.assertIn("/query/agents", ctx.mt.requests[-1].url)

    def test_get_requires_name(self):
        ctx = Ctx()
        with self.assertRaises(McpgError) as exc:
            default_registry().call(tool_name(), {"operation": "get"}, ctx)
        self.assertIn("agent_name is required", str(exc.exception))


if __name__ == "__main__":
    unittest.main()
