"""Тесты ask_assistant (issue #11): SSE-агрегация ответа."""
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
        if t.contract.go_handler == "askAssistant":
            return t.name
    raise AssertionError("askAssistant")


def sse(*events: dict) -> bytes:
    return b"\n".join(b"data: " + json.dumps(e).encode() for e in events) + b"\n"


class Ctx:
    def __init__(self, body: bytes) -> None:
        self.cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1)
        self.org_id = 1
        self.mt = MockTransport(self.cfg, lambda req: HttpResponse(
            200, {"Content-Type": "text/event-stream"}, body, req.url))
        self._c = GrafanaClient(self.cfg, self.mt.transport)

    def grafana(self):
        return self._c


def call(args: dict, body: bytes):
    ctx = Ctx(body)
    return default_registry().call(tool_name(), args, ctx), ctx


class AssistantTests(unittest.TestCase):
    def test_completed_reply_and_context(self):
        body = sse(
            {"result": {"kind": "artifact-update", "contextId": "c1",
                        "artifact": {"name": "step.message",
                                     "parts": [{"kind": "text", "text": "hello"}]}}},
            {"result": {"kind": "status-update", "contextId": "c1",
                        "status": {"state": "completed"}}})
        result, ctx = call({"prompt": "status?"}, body)
        self.assertFalse(result["isError"], result)
        data = json.loads(result["content"][0]["text"])
        self.assertEqual(data["response"], "hello")
        self.assertEqual(data["contextId"], "c1")
        req = ctx.mt.requests[-1]
        self.assertIn("/a2a/agents/grafana_assistant_api", req.url)
        payload = json.loads(req.body.decode())
        self.assertEqual(payload["method"], "message/stream")
        self.assertIn("<context>", payload["params"]["message"]["parts"][0]["text"])

    def test_incomplete_stream_is_error(self):
        body = sse({"result": {"kind": "artifact-update",
                               "artifact": {"name": "step.message",
                                            "parts": [{"kind": "text", "text": "part"}]}}})
        with self.assertRaises(McpgError) as exc:
            call({"prompt": "x"}, body)
        self.assertIn("before the task completed", str(exc.exception))

    def test_empty_prompt(self):
        with self.assertRaises(McpgError):
            call({"prompt": "  "}, b"")


if __name__ == "__main__":
    unittest.main()
